"""Strategy lab: can trading the price swings make money in (almost) every match?

The idea under test (from the user): odds in a T20 match often swing a long way - an
outsider at 30% becomes a 95% favourite, or the other way. Back the side while it is
long, lay it back when it shortens, and the book is green whoever wins. Do the same on
session markets (runs in 6, 10, 15 or 20 overs). Aim: profit in most matches, small
losses at worst, never a big one.

There are no historical in-play odds here, so prices are built from the in-play model's
walk-forward probabilities (2021-2026, every league, each season predicted by a model
trained only on earlier seasons). Those are well calibrated, which makes them a stand-in
for a fair market. The strategies below look only at prices, never at the model, so what
matters is how prices move, and four markets are tried:

  fair        price = calibrated probability (no mistakes)
  noisy       fair plus slow random mispricing that fades away
  overreacts  every move overshoots and then partly reverts (a market that panics)
  slow        every move arrives late and partly (a market that lags the ball)

Costs: back/lay spread (1 point of probability, about one tick near evens) and 5%
commission on a market's net winnings. Session lines: NO a / YES a+1 at even money, so
both bets lose when the runs land exactly on a.

Run:  python research/strategy_lab.py      (first run ~5 min, then cached)
Out:  research/STRATEGY_LAB.md
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from iplquant import backtest, models  # noqa: E402
from iplquant.swings import _first, reversion, scalp, underdog_swing  # noqa: E402

HERE = Path(__file__).parent
CACHE = HERE / "_cache"
SEASONS = list(range(2021, 2027))
SPREAD, COMMISSION, STAKE = 0.01, 0.05, 100.0
SESSIONS = [(1, 6), (1, 10), (1, 15), (1, 20), (2, 6), (2, 10)]   # (innings, overs)


# ----------------------------------------------------------------------------------
# Data: walk-forward win probabilities and session lines
# ----------------------------------------------------------------------------------
def load():
    CACHE.mkdir(exist_ok=True)
    f = CACHE / "lab_states.parquet"
    if f.exists():
        return pd.read_parquet(f)
    t = time.time()
    _, balls, _, _, _, states = models.prepare()
    oos = models.walk_forward_inplay(states, SEASONS, with_baseline=False)
    d = backtest.to_team1(oos).sort_values(["date", "match_id", "seq"], kind="stable")
    d = add_session_lines(states, d)
    keep = ["match_id", "season", "league", "date", "seq", "innings", "balls_bowled", "balls_left",
            "wickets_left", "score", "p_a", "a_won", "batting_team", "team1"] + \
           [c for c in d if c.startswith(("line_", "sess_"))]
    d = d[keep].reset_index(drop=True)
    d.to_parquet(f)
    print(f"[lab] data built in {time.time() - t:.0f}s")
    return d


def session_result(states: pd.DataFrame, inn: int, overs: int) -> pd.Series:
    """Runs the batting side had after ``overs`` overs of innings ``inn`` (or when the
    innings ended, if sooner), per match."""
    s = states[states["innings"] == inn]
    end = s[s["balls_bowled"] >= overs * 6].groupby("match_id")["score"].first()
    last = s.groupby("match_id").agg(score=("score", "last"), r=("runs_total", "last"))
    final = last["score"] + last["r"]
    return end.reindex(final.index).fillna(final)


def add_session_lines(states: pd.DataFrame, d: pd.DataFrame) -> pd.DataFrame:
    """Fair session line (median runs at the end of the window) for every ball state,
    walk-forward like the win model: a median regression per innings, trained on
    seasons before the one it prices, with the overs of the window as a feature."""
    s = states.copy()
    res = {(i, o): session_result(states, i, o) for i, o in SESSIONS}
    feats = ["to_end", "wickets_left", "balls_bowled", "par", "rel_rate", "score", "overs"]
    rows = []
    for (inn, ov), r in res.items():
        w = s[(s["innings"] == inn) & (s["balls_bowled"] < ov * 6)].copy()
        w["overs"] = ov
        w["to_end"] = ov * 6 - w["balls_bowled"]
        w["result"] = w["match_id"].map(r)
        rows.append(w[["match_id", "seq", "season", "innings", "result"] + feats])
    w = pd.concat(rows, ignore_index=True)
    w["y"] = w["result"] - w["score"]
    out = []
    for season in SEASONS:
        for inn in (1, 2):
            tr = w[(w["season"] < season) & (w["innings"] == inn)]
            te = w[(w["season"] == season) & (w["innings"] == inn)].copy()
            m = lgb.LGBMRegressor(objective="quantile", alpha=0.5, n_estimators=300, learning_rate=0.05,
                                  num_leaves=15, min_child_samples=2000, subsample=0.7, subsample_freq=1,
                                  verbose=-1, n_jobs=8, random_state=5)
            m.fit(tr[feats], tr["y"])
            te["line"] = te["score"] + np.maximum(m.predict(te[feats]), 0)
            out.append(te)
    w = pd.concat(out, ignore_index=True)
    for (inn, ov) in SESSIONS:
        x = w[(w["innings"] == inn) & (w["overs"] == ov)][["match_id", "seq", "line", "result"]]
        x = x.rename(columns={"line": f"line_{inn}_{ov}", "result": f"sess_{inn}_{ov}"})
        d = d.merge(x, on=["match_id", "seq"], how="left")
    return d


# ----------------------------------------------------------------------------------
# Markets
# ----------------------------------------------------------------------------------
def react(x: np.ndarray, start: np.ndarray, k: float, rho: float = 0.8) -> np.ndarray:
    """Distort a fair series: each move is shown (1 + k) times as big at first and the
    extra fades by ``rho`` a ball. k > 0 overreacts then reverts; k < 0 lags."""
    dx = np.where(start, 0.0, np.diff(x, prepend=x[0]))
    e, out = 0.0, np.empty(len(x))
    for i in range(len(x)):
        e = 0.0 if start[i] else rho * e + dx[i]
        out[i] = x[i] + k * e
    return out


def starts(d):
    return d["match_id"].ne(d["match_id"].shift()).to_numpy()


def markets(d: pd.DataFrame) -> dict:
    """Price for team A on every ball under each market type.

    The model's own path lags the play a little (slope +0.08 where a fair market's is
    exactly 0), which would make every swing rule look a few points worse than it is.
    So "fair" is that path with each move scaled up just enough to bring the slope to
    zero, and the other markets are built on top of it."""
    L, st, sl = models.logit(d["p_a"].to_numpy()), starts(d), by_match(d)
    def slope(k):
        q = models.sigmoid(react(L, st, k))
        return reversion([q[s] for s in sl])

    lo, hi = 0.0, 0.5                                     # slope falls as k rises
    for _ in range(10):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if slope(k) > 0 else (lo, k)
    Lf = react(L, st, (lo + hi) / 2)
    fair = models.sigmoid(Lf)
    noisy = backtest.simulate_market(d.assign(p_a=fair), backtest.MarketConfig(info=0.0, noise_sd=0.10))
    return {"fair": fair,
            "noisy": noisy["p_mkt"].to_numpy(),
            "overreacts": models.sigmoid(react(Lf, st, +0.5)),   # overshoots by half, fades over ~5 balls
            "slow": models.sigmoid(react(Lf, st, -0.5))}         # shows half the move at first


# ----------------------------------------------------------------------------------
# Session strategies: NO a wins if runs < a, YES a+1 wins if runs >= a+1, even money
# ----------------------------------------------------------------------------------
def session_trade(line, runs, up, down, gap=1):
    """Take YES at the first ball of the window. If the line climbs ``up`` runs, take NO
    at the new line: both win when the runs land between (a middle), otherwise one wins
    and one loses (zero). If it falls ``down`` runs, take NO to cap the loss: both lose
    when the runs land between, otherwise zero. Neither: YES rides to the result."""
    # gap=0 (no cost): half-run lines, NO a+1 wins when runs <= a, so one of the pair always wins
    a = (np.round(line) if gap else np.floor(line)).astype(int)
    yes = a[0] + 1
    j = _first(a >= a[0] + up, 0) if up else None       # line up `up` runs: both win on [a0+1, a0+up-1]
    k = _first(a <= a[0] - down, 0) if down else None   # line down `down`: both lose on [a0-down, a0]
    e = min([x for x in (j, k) if x is not None], default=None)
    res = STAKE if runs >= yes else -STAKE
    if e is None:
        return res
    no = a[e] + 1 - gap
    return res + (STAKE if runs < no else -STAKE)


# ----------------------------------------------------------------------------------
# Run and summarise
# ----------------------------------------------------------------------------------
def by_match(d):
    cut = np.flatnonzero(d["match_id"].ne(d["match_id"].shift()).to_numpy())
    return [slice(a, b) for a, b in zip(cut, list(cut[1:]) + [len(d)])]


def summary(pnl, n_matches, risk=STAKE, seed=7):
    pnl = np.asarray([x for x in pnl if x is not None], dtype=float)
    if not pnl.size:
        return {}
    full = np.concatenate([pnl, np.zeros(n_matches - len(pnl))])
    rng = np.random.default_rng(seed)
    boot = rng.choice(full, size=(2000, len(full))).mean(1)
    # one season of ~60 traded matches: how often does it end in profit?
    season = rng.choice(pnl, size=(5000, 60)).sum(1)
    return {"traded": len(pnl), "win %": 100 * (pnl > 0.5).mean(), "zero %": 100 * (np.abs(pnl) <= 0.5).mean(),
            "loss %": 100 * (pnl < -0.5).mean(),
            "avg win": pnl[pnl > 0.5].mean() if (pnl > 0.5).any() else 0.0,
            "avg loss": pnl[pnl < -0.5].mean() if (pnl < -0.5).any() else 0.0,
            "worst": pnl.min(), "EV % of risk": 100 * pnl.mean() / risk,
            "EV 90% CI": (100 * np.percentile(boot, 5) * n_matches / len(pnl) / risk,
                          100 * np.percentile(boot, 95) * n_matches / len(pnl) / risk),
            "season in profit %": 100 * (season > 0).mean()}


ODDS_GRID = (
    [("underdog swing", f"back at {e:.0%}, lay at {t:.0%}, stop {'none' if s is None else f'{s:.0%}'}",
      lambda p, w, h, c, e=e, t=t, s=s: underdog_swing(p, h, w, e, t, s, c))
     for e in (0.30, 0.25, 0.20) for t in (0.50, 0.70, 0.90) for s in (None, e / 2)]
    + [("scalp", f"favourite, +{u:.0%} / -{dn:.0%}{', repeat' if r else ''}",
        lambda p, w, h, c, u=u, dn=dn, r=r: scalp(p, h, w, u, dn, r, c))
       for u, dn in ((0.05, 0.05), (0.10, 0.05), (0.05, 0.10), (0.20, 0.10)) for r in (False, True)]
)
SESSION_GRID = [(u, dn) for u, dn in ((3, None), (5, None), (3, 3), (5, 5), (3, 10), (None, None))]


def run_odds(d, mk, costs):
    sl = by_match(d)
    won = d["a_won"].to_numpy().astype(bool)
    rows = []
    for name, label, fn in ODDS_GRID:
        for mname, p in mk.items():
            h, c = costs
            pnl = [fn(p[s], won[s][0], h / 2, c) for s in sl]
            rows.append({"strategy": name, "rule": label, "market": mname} | summary(pnl, len(sl)))
    return pd.DataFrame(rows)


def run_sessions(d, gap=1):
    rows = []
    for inn, ov in SESSIONS:
        col, res = f"line_{inn}_{ov}", f"sess_{inn}_{ov}"
        w = d[d[col].notna()].reset_index(drop=True)
        sl, st = by_match(w), starts(w)
        fair, runs = w[col].to_numpy(), w[res].to_numpy()
        for mname, line in (("fair", fair), ("overreacts", react(fair, st, 0.5)), ("slow", react(fair, st, -0.5))):
            for up, dn in SESSION_GRID:
                pnl = [session_trade(line[s], runs[s][0], up, dn, gap) for s in sl]
                label = (f"middle at +{up}" if up else "hold YES") + (f", cut at -{dn}" if dn else "")
                rows.append({"session": f"inn {inn}, {ov} overs", "rule": label, "market": mname}
                            | summary(pnl, len(sl), risk=2 * STAKE))
    return pd.DataFrame(rows)


def calibration(d):
    out = []
    for inn, ov in SESSIONS:
        w = d[d[f"line_{inn}_{ov}"].notna()]
        a = np.round(w[f"line_{inn}_{ov}"]).to_numpy()
        r = w[f"sess_{inn}_{ov}"].to_numpy()
        out.append({"session": f"inn {inn}, {ov} overs", "balls": len(w),
                    "YES a+1 wins %": 100 * (r >= a + 1).mean(), "NO a wins %": 100 * (r < a).mean(),
                    "lands on a %": 100 * (r == a).mean(),
                    "avg line move per ball": float(np.abs(np.diff(w[f"line_{inn}_{ov}"].to_numpy()))[
                        w["match_id"].to_numpy()[1:] == w["match_id"].to_numpy()[:-1]].mean())})
    return pd.DataFrame(out)


def calibrate_lines(d):
    """Centre the stand-in session lines on the results, per season and per over still to
    come in the window. The median regression is trained on earlier seasons, so it trails
    the rising scores (YES won 50-54%, NO 43-44%), which would show up as fake profit for
    whoever always takes YES. A real market's lines would not trail like that; a fair
    stand-in must not either. Strategies never see this step, only the prices."""
    d = d.copy()
    for inn, ov in SESSIONS:
        col, res = f"line_{inn}_{ov}", f"sess_{inn}_{ov}"
        k = d[col].notna()
        bucket = (ov * 6 - d.loc[k, "balls_bowled"]) // 6
        resid = d.loc[k, res] - d.loc[k, col]
        d.loc[k, col] += resid.groupby([d.loc[k, "season"], bucket]).transform("median")
    return d


def swing_facts(d):
    sl = by_match(d)
    p = d["p_a"].to_numpy()
    lo = np.array([p[s].min() for s in sl]); hi = np.array([p[s].max() for s in sl])
    return {"matches": len(sl),
            "one side at 30% or less and the other at 30% or less at another point": 100 * np.mean((lo <= .3) & (hi >= .7)),
            "one side at 20% or less, and that same side later 80% or more": 100 * np.mean([
                (_first(p[s] <= .2) is not None and _first(p[s] >= .8, _first(p[s] <= .2)) is not None) or
                (_first(p[s] >= .8) is not None and _first(p[s] <= .2, _first(p[s] >= .8)) is not None) for s in sl])}


def fmt(df):
    def cell(v):
        if isinstance(v, tuple):
            return f"{v[0]:+.1f} to {v[1]:+.1f}"
        return f"{v:.1f}" if isinstance(v, float) else str(v)
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def pivot(df, key, shape_cols, market="fair"):
    df = df.copy()
    df["rule"] = df[key] if isinstance(key, str) else df[key[0]] + " | " + df[key[1]]
    ev = df.pivot_table(index="rule", columns="market", values="EV % of risk", sort=False)
    ev.columns = [f"EV % ({c})" for c in ev.columns]
    shape = df[df["market"] == market].set_index("rule")[shape_cols]
    return ev.join(shape).reset_index()


if __name__ == "__main__":
    t = time.time()
    d = calibrate_lines(load())
    print(f"[lab] {d['match_id'].nunique()} matches, {len(d):,} ball states")
    mk = markets(d)
    odds0 = run_odds(d, mk, (0.0, 0.0))
    odds1 = run_odds(d, mk, (SPREAD, COMMISSION))
    sess = run_sessions(d)
    sess0 = run_sessions(d, gap=0)
    cal = calibration(d)
    facts = swing_facts(d)
    sl = by_match(d)
    rev = {m: reversion([p[s] for s in sl]) for m, p in mk.items()}
    pd.to_pickle({"odds0": odds0, "odds1": odds1, "sess": sess, "cal": cal, "facts": facts, "rev": rev,
                  "sess0": sess0},
                 CACHE / "lab_results.pkl")
    shape = ["win %", "loss %", "avg win", "avg loss", "worst", "season in profit %"]
    sess_shape = ["win %", "zero %", "loss %", "avg win", "avg loss", "worst"]
    parts = [
        "# Strategy lab results",
        "Generated by research/strategy_lab.py; how to read it is in README.md, \"Can swing trading "
        f"win every match?\". Results per match on a {STAKE:.0f} stake (sessions: two {STAKE:.0f} bets, "
        f"so 200 at risk). {facts['matches']} matches, 2021-2026, all 11 leagues.",
        "## How often prices swing",
        "\n".join(f"- {k}: {v:.1f}%" for k, v in facts.items() if k != "matches"),
        "## How each stand-in market moves",
        "Slope of the next 5 balls' move on this ball's move (probability). `ipl forward` reports the "
        "same number for the real market.",
        "\n".join(f"- {m}: {v:+.3f}" for m, v in rev.items()),
        "## Match odds, after a 1-point spread and 5% commission",
        "EV per market type; the other columns are for the fair market.",
        fmt(pivot(odds1, ["strategy", "rule"], shape)),
        "## Match odds, no costs at all",
        fmt(pivot(odds0, ["strategy", "rule"], shape)),
        "## Session lines: calibration of the stand-in",
        fmt(cal),
        "## Sessions (NO a / YES a+1 at even money)",
        "EV as % of the 200 at risk; the other columns are for fair lines.",
        fmt(pivot(sess, ["session", "rule"], sess_shape)),
        "## Sessions with no cost (half-run lines: one of YES / NO always wins)",
        fmt(pivot(sess0, ["session", "rule"], sess_shape)),
    ]
    (HERE / "STRATEGY_LAB.md").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    print(f"[lab] done in {time.time() - t:.0f}s -> research/STRATEGY_LAB.md")
