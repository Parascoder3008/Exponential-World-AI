"""Forward test: score what the bot logged on live matches against what happened.

Reads the signals file the bot writes on every poll (``signals.jsonl``). Nothing here
is fitted after the fact: the model was frozen before each match and the prices are
the ones that were on the page. Three questions are answered:

1. Who forecast better, the model or the market? (log loss on the same match states)
2. When the two disagreed by enough to trade, which way was the market wrong?
3. What did the paper trades make, and does that meet the bar in PLAN.md?
4. Does the real market overreact, the one kind of market in which trading the swings
   (back the drifting side, lay it back when it shortens) can make money? And what
   would the swing rules in ``swings.SWING_RULES`` have made on these exact prices?
   (research/strategy_lab.py: against a fair market they lose the spread and
   commission; they win only against a market whose moves overshoot.)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import prematch, swings

EPS = 1e-6
SWING_COMMISSION = 0.05
CLEAR = prematch.CLEAR   # "clear" match: the model's own pre-match rating has one side at 60%+
BAR_TRADES = 300   # PLAN.md: at least 300 trades with a 90% interval on profit above zero


def _ll(y, p):
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def load(path: str | Path) -> list[dict]:
    """Split the signals file into bot runs, one per match. A run begins at a "start"
    row and ends at "finished" (result known) or "stopped" (result unknown)."""
    runs, current = [], {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        m = r.get("match")
        if r.get("event") == "start" or m not in current:
            current[m] = {"match": m, "league": r.get("league"), "rows": [],
                          "a_won": None, "pnl": 0.0, "end": None}
            runs.append(current[m])
        run = current[m]
        run["rows"].append(r)
        if r.get("event") in ("finished", "stopped"):
            run["end"], run["pnl"], run["a_won"] = r["event"], float(r.get("pnl", 0.0)), r.get("a_won")
    return runs


def backfill(run: dict, results: pd.DataFrame) -> None:
    """Take the result from the match data (Cricsheet) when it has the match. It is the
    authority, and it covers a bot that was stopped, or lost the page, before the end.
    ``results`` needs date, team1, team2, winner."""
    from .data import normalize_team
    first = run["rows"][0]
    a, b = normalize_team(first.get("team_a")), normalize_team(first.get("team_b"))
    near = (results["date"] - pd.Timestamp(first["t"], unit="s")).abs() <= pd.Timedelta(days=1.5)
    m = results[near & results["team1"].isin([a, b]) & results["team2"].isin([a, b])
                & results["winner"].notna()]
    if len(m) == 1:
        run["a_won"] = bool(m.iloc[0]["winner"] == a)


def run_tags(run: dict) -> list[str]:
    """The pre-match card's labels for a recorded match (``prematch.tags``). The market's
    pre-match rating is the first price the bot saw, if it was started by the first over."""
    rows = [r for r in run["rows"] if r.get("prior_model") is not None]
    if not rows:
        return []
    first = next((r for r in rows if r.get("p_market") is not None), None)
    late = first is None or first.get("innings") != 1 or (first.get("balls") or 0) > prematch.LATE_BALLS
    return (prematch.tags(rows[0]["prior_model"], None if late else first["p_market"],
                         rows[0].get("par"), rows[0].get("par_venue")) + (["joined late"] if late else [])
            + list(rows[0].get("ai_tags") or []))


def by_tag(done: list[dict], d: pd.DataFrame | None) -> dict:
    """Per label: matches, paper trades and result, and both forecasters' log loss."""
    out: dict = {}
    for i, run in enumerate(done):
        g = d[d["run"] == i] if d is not None else None
        for t in run_tags(run):
            o = out.setdefault(t, {"matches": 0, "trades": 0, "pnl": 0.0, "n": 0, "l_mkt": 0.0, "l_mod": 0.0})
            o["matches"] += 1
            o["trades"] += sum(1 for r in run["rows"] if r.get("action") == "enter")
            o["pnl"] += run["pnl"]
            if g is not None and len(g):
                o["n"] += len(g); o["l_mkt"] += float(g["l_mkt"].sum()); o["l_mod"] += float(g["l_mod"].sum())
    for o in out.values():
        n, lm, lo = o.pop("n"), o.pop("l_mkt"), o.pop("l_mod")
        o["logloss_market"], o["logloss_model"] = (lm / n, lo / n) if n else (None, None)
    return dict(sorted(out.items()))


def states(run: dict, bundle=None) -> pd.DataFrame:
    """One row per ball of the match (the last poll at each ball count) that has both a
    model probability and a market price. With ``bundle``, also ``p_own``: the same
    model on its own pre-match rating instead of the prior used live."""
    rows = [r for r in run["rows"] if r.get("p_model") is not None and r.get("p_market") is not None]
    if not rows:
        return pd.DataFrame()
    d = pd.DataFrame(rows).drop_duplicates(["innings", "balls"], keep="last").reset_index(drop=True)
    if bundle is not None and "prior_model" in d:
        own = []
        for r in d.itertuples(index=False):
            pm = r.prior_model if r.innings == 1 else 1 - r.prior_model
            try:
                p = bundle.inplay_prob(int(r.innings), r.runs, int(r.wickets), int(r.balls), pm, r.par,
                                       None if pd.isna(r.target) else r.target, run["league"])
                own.append(p if r.innings == 1 else 1 - p)
            except ValueError:                       # innings over, or no target yet
                own.append(np.nan)
        d["p_own"] = own
    return d


def report(path: str | Path, bundle=None, entry_edge: float = 0.04, n_boot: int = 2000,
           seed: int = 7, results: pd.DataFrame | None = None) -> dict:
    runs = load(path)
    if results is not None:
        for r in runs:
            backfill(r, results)
    done = [r for r in runs if r["a_won"] is not None]
    frames = [d.assign(run=i, y=float(r["a_won"]))
              for i, r in enumerate(done) if len(d := states(r, bundle))]
    rng = np.random.default_rng(seed)
    out = {"matches_started": len(runs), "matches_with_result": len(done)}

    if frames:
        d = pd.concat(frames, ignore_index=True)
        y = d["y"].to_numpy()
        d["l_mkt"], d["l_mod"] = _ll(y, d["p_market"]), _ll(y, d["p_model"])
        out |= {"ball_states": len(d), "logloss_market": float(d["l_mkt"].mean()),
                "logloss_model": float(d["l_mod"].mean())}
        if "p_own" in d and d["p_own"].notna().any():
            k = d["p_own"].notna()
            out["logloss_model_own_prior"] = float(_ll(y[k], d.loc[k, "p_own"]).mean())
            # The matches the model calls clearly before the start: does its own rating
            # (teams, last-known XIs, toss, ground) beat the market there?
            k = k & ((d["prior_model"] - 0.5).abs() >= CLEAR)
            if k.any():
                out |= {"clear_matches": int(d.loc[k, "run"].nunique()),
                        "clear_logloss_market": float(d.loc[k, "l_mkt"].mean()),
                        "clear_logloss_model_own_prior": float(_ll(y[k], d.loc[k, "p_own"]).mean())}
        # Balls of one match share one result, so resample whole matches.
        g = d.groupby("run")[["l_mkt", "l_mod"]].sum()
        diff = (g["l_mod"] - g["l_mkt"]).to_numpy()
        idx = rng.integers(0, len(diff), size=(n_boot, len(diff)))
        out["prob_model_beats_market"] = float((diff[idx].sum(1) < 0).mean())
        edge = d["p_model"] - d["p_market"]
        big = edge.abs() >= entry_edge
        out["disagreements"] = int(big.sum())
        if big.any():
            # Positive: the result went the model's way more than the price implied.
            out["market_error_toward_model_pts"] = float(
                ((y[big] - d.loc[big, "p_market"]) * np.sign(edge[big])).mean() * 100)

        out |= swing_check(d, np.random.default_rng(seed + 1), n_boot)
    out["by_tag"] = by_tag(done, d if frames else None)

    entries = [r for run in runs for r in run["rows"] if r.get("action") == "enter"]
    risk = sum(r["stake"] if r["side"] == "back" else r["stake"] * (r["odds"] - 1) for r in entries)
    pnl = np.array([r["pnl"] for r in runs if r["end"]])
    out |= {"trades": len(entries), "pnl": float(pnl.sum()),
            "roi_on_risk_pct": float(pnl.sum() / risk * 100) if risk else 0.0}
    if len(pnl):
        boots = rng.choice(pnl, size=(n_boot, len(pnl)), replace=True).sum(axis=1)
        out["pnl_ci90"] = [float(np.percentile(boots, 5)), float(np.percentile(boots, 95))]
        out["bar_met"] = bool(len(entries) >= BAR_TRADES and out["pnl_ci90"][0] > 0)
    return out


def swing_check(d: pd.DataFrame, rng, n_boot: int = 2000) -> dict:
    """Price-move slope of the real market, and the swing rules replayed on its prices
    (each ball's own back/lay spread, 5% commission). ``d``: one row per ball with
    run, y (1 if team A won), p_market, back, lay."""
    runs = [g for _, g in d.groupby("run", sort=False)]
    paths = [g["p_market"].to_numpy(dtype=float) for g in runs]
    out = {"price_slope": swings.reversion(paths)}
    if len(paths) >= 2:
        boot = [swings.reversion([paths[i] for i in rng.integers(0, len(paths), len(paths))])
                for _ in range(min(n_boot, 500))]
        out["price_slope_ci90"] = [float(np.nanpercentile(boot, 5)), float(np.nanpercentile(boot, 95))]
    res = {}
    for name, (entry, target, stop) in swings.SWING_RULES.items():
        pnl = []
        for g in runs:
            back, lay = g.get("back"), g.get("lay")
            h = 0.005 if back is None else np.nan_to_num(
                ((1 / back.astype(float)) - (1 / lay.astype(float))).to_numpy() / 2, nan=0.005).clip(0, 0.1)
            x = swings.underdog_swing(g["p_market"].to_numpy(dtype=float), h, bool(g["y"].iloc[0]),
                                      entry, target, stop, SWING_COMMISSION)
            if x is not None:
                pnl.append(x)
        pnl = np.array(pnl)
        res[name] = {"traded": len(pnl), "won": int((pnl > 0).sum()), "lost": int((pnl < 0).sum()),
                     "pnl": float(pnl.sum()), "ev_pct": float(pnl.mean()) if len(pnl) else 0.0,
                     "worst": float(pnl.min()) if len(pnl) else 0.0}
    out["swing_rules"] = res
    return out


def to_markdown(r: dict) -> str:
    lines = ["# Forward test", "",
             f"{r['matches_started']} matches started, {r['matches_with_result']} ran to a result."]
    if "ball_states" in r:
        lines += ["", "| Forecaster | Log loss (lower is better) |", "|---|---|",
                  f"| Market price | {r['logloss_market']:.4f} |",
                  f"| Model as run live | {r['logloss_model']:.4f} |"]
        if "logloss_model_own_prior" in r:
            lines.append(f"| Model on its own pre-match rating | {r['logloss_model_own_prior']:.4f} |")
        lines += ["", f"{r['ball_states']:,} ball states. Chance the model is the better forecaster "
                      f"(resampling matches): {r['prob_model_beats_market'] * 100:.0f}%."]
        if "clear_matches" in r:
            lines.append(f"Clear matches (the model's own rating had one side at {50 + CLEAR * 100:.0f}%+ "
                         f"before the start): {r['clear_matches']}. Log loss there: market "
                         f"{r['clear_logloss_market']:.4f}, model on its own rating "
                         f"{r['clear_logloss_model_own_prior']:.4f}. Only if the model is lower here, over "
                         f"many matches, is `--min-clear` with `--prior model` worth trading.")
        if "market_error_toward_model_pts" in r:
            lines.append(f"Model and market differed by a tradeable margin on {r['disagreements']:,} "
                         f"states; there the result went the model's way by "
                         f"{r['market_error_toward_model_pts']:+.1f} points more than the price implied "
                         f"(negative: the market was right).")
    if "price_slope" in r:
        ci = r.get("price_slope_ci90")
        lines += ["", "## Swing trading on these prices", "",
                  f"Price-move slope (next 5 balls on this ball's move): {r['price_slope']:+.3f}"
                  + (f", 90% interval {ci[0]:+.3f} to {ci[1]:+.3f}" if ci else "") + ". "
                  "A fair market is 0. Below 0, moves overshoot and fall back: the only kind of market in "
                  "which the swing rules can win (strategy lab: -0.20 for a market that overshoots by half). "
                  "Above 0, the price lags the play and the swing rules lose. Read nothing into it before "
                  "about 30 matches.", "",
                  "| Swing rule (100 staked per match) | Matches traded | Won | Lost | Result | Per match | Worst |",
                  "|---|---|---|---|---|---|---|"]
        for name, s in r["swing_rules"].items():
            lines.append(f"| {name} | {s['traded']} | {s['won']} | {s['lost']} | {s['pnl']:+,.0f} | "
                         f"{s['ev_pct']:+.1f} | {s['worst']:+.0f} |")
    if r.get("by_tag"):
        lines += ["", "## By pre-match label", "",
                  "A match carries several labels. A label is worth trading, or skipping, only once it has "
                  "about 30 matches and its result and log loss point the same way.", "",
                  "| Label | Matches | Paper trades | Result | Log loss: market | model |", "|---|---|---|---|---|---|"]
        for t, o in r["by_tag"].items():
            ll = lambda v: "-" if v is None else f"{v:.4f}"     # noqa: E731
            lines.append(f"| {t} | {o['matches']} | {o['trades']} | {o['pnl']:+,.2f} | "
                         f"{ll(o['logloss_market'])} | {ll(o['logloss_model'])} |")
    lines += ["", f"Paper trades: {r['trades']}, result {r['pnl']:+,.2f}, "
                  f"{r['roi_on_risk_pct']:+.1f}% on money risked."]
    if "pnl_ci90" in r:
        lo, hi = r["pnl_ci90"]
        lines.append(f"90% interval on the result: {lo:+,.2f} to {hi:+,.2f}. Bar (at least {BAR_TRADES} "
                     f"trades and the interval above zero): {'MET' if r['bar_met'] else 'not met'}.")
    return "\n".join(lines) + "\n"
