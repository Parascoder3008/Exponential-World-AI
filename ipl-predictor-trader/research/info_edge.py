"""What is knowing the players, the toss and the ground worth, if the market ignored it?

The user's idea: use the history, the two playing XIs, the toss and the pitch (here:
the ground's par score and chase record) to pick the matches where the picture is
clear, skip the rest, and trade only those.

That can only pay if the market prices those things worse than we do. There are no
historical odds to check it against, so this builds the most generous world possible
for the idea: a market that knows the score line but nothing about the teams, the XIs,
the toss or the ground (its prior is 50/50 and its par is the league average), against
our model that knows all of it. Every number is walk-forward (2021-2026, 11 leagues).
A real exchange prices the XIs and the toss within seconds of their announcement, so
real results sit between this and zero.

Run:  python research/info_edge.py      Out: research/INFO_EDGE.md
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from iplquant import backtest, models  # noqa: E402
from iplquant.swings import _first, back_then_lay  # noqa: E402
from iplquant.trader import TraderConfig  # noqa: E402

HERE = Path(__file__).parent
CACHE = HERE / "_cache"
SEASONS = list(range(2021, 2027))


def load() -> pd.DataFrame:
    f = CACHE / "info_states.parquet"
    if f.exists():
        return pd.read_parquet(f)
    CACHE.mkdir(exist_ok=True)
    _, _, F, _, pm, s = models.prepare()
    out = []
    for season in SEASONS:
        train, test = s[s["season"] < season], s[s["season"] == season].copy()
        m = models.fit_inplay(train)
        test["p_model"] = m.predict(test)
        # The blind market: same score line, but no idea who is playing or where.
        lg_par = train[train["season"] == train["season"].max()].groupby("league")["par"].mean()
        blind = test.copy()
        blind["par"] = blind["league"].map(lg_par).fillna(train["par"].mean())
        blind["pm_logit"] = 0.0
        test["p_blind"] = m.predict(models.engineer(blind))
        out.append(test)
    d = pd.concat(out, ignore_index=True)
    d = backtest.to_team1(d)                         # p_a = our model, team1's side
    bat1 = (d["batting_team"] == d["team1"]).to_numpy()
    d["p_blind_a"] = np.where(bat1, d["p_blind"], 1 - d["p_blind"])
    d = d.merge(pm[["match_id", "p_toss"]].rename(columns={"p_toss": "prior_a"}), on="match_id", how="left")
    keep = ["match_id", "season", "league", "date", "seq", "innings", "balls_left", "p_a", "p_blind_a",
            "prior_a", "a_won", "batting_team", "team1", "won", "p_model", "p_blind"]
    d = d.sort_values(["date", "match_id", "seq"], kind="stable")[keep].reset_index(drop=True)
    d.to_parquet(f)
    return d


def ll(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def per_match(trades: pd.DataFrame, n_matches: int) -> dict:
    if trades.empty:
        return {"matches traded": 0}
    g = trades.groupby("match_id").agg(pnl=("pnl", "sum"), risk=("risk", "sum"))
    r = (g["pnl"] / g["risk"] * 100).to_numpy()            # result per match, % of money at risk
    rng = np.random.default_rng(5)
    season = rng.choice(g["pnl"].to_numpy(), size=(5000, 60)).sum(1)
    i = rng.integers(0, len(g), size=(2000, len(g)))
    boot = 100 * g["pnl"].to_numpy()[i].sum(1) / g["risk"].to_numpy()[i].sum(1)
    return {"matches traded": len(g), "of all matches %": 100 * len(g) / n_matches,
            "won %": 100 * (r > 0).mean(), "lost %": 100 * (r < 0).mean(),
            "avg win %": r[r > 0].mean() if (r > 0).any() else 0.0,
            "avg loss %": r[r < 0].mean() if (r < 0).any() else 0.0,
            "worst %": r.min(), "EV % of risk": 100 * g["pnl"].sum() / g["risk"].sum(),
            "EV 90% interval": f"{np.percentile(boot, 5):+.1f} to {np.percentile(boot, 95):+.1f}",
            "season in profit %": 100 * (season > 0).mean()}


def edge_rule(d, market, clear, costs):
    """The project's trading rule (enter at 4 points of edge, hedge out when it is gone)
    with our model against ``market``, only in matches whose pre-match prior is at
    least ``clear`` away from 50/50."""
    spread, commission = costs
    x = d[(d["prior_a"] - 0.5).abs() >= clear].copy()
    x["p_mkt"] = market[x.index]
    x = backtest.add_prices(x, spread)
    t = backtest.run(x, TraderConfig(commission=commission))
    return per_match(t, d["match_id"].nunique())


def informed_swing(d, market, clear, costs):
    """Back the side our model rated the better one before the match when the market
    has it at 30% or less; lay it back at 50%, cut at 15%."""
    spread, commission = costs
    rows = []
    for mid, g in d.groupby("match_id", sort=False):
        prior = g["prior_a"].iloc[0]
        if abs(prior - 0.5) < clear:
            continue
        p = market[g.index]
        fav_a = prior >= 0.5
        px = p if fav_a else 1 - p                 # our favourite's price
        won = bool(g["a_won"].iloc[0]) == fav_a
        i = _first(px <= 0.30)
        if i is None:
            continue
        j, k = _first(px >= 0.50, i), _first(px <= 0.15, i)
        e = min([z for z in (j, k) if z is not None], default=None)
        rows.append({"match_id": mid, "pnl": back_then_lay(px, spread / 2, won, i, e, commission),
                     "risk": 100.0})
    return per_match(pd.DataFrame(rows), d["match_id"].nunique())


def fmt(df):
    def cell(v):
        return f"{v:.1f}" if isinstance(v, float) else str(v)
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


if __name__ == "__main__":
    d = load()
    y = d["won"].to_numpy()
    info = {"model (knows teams, XIs, toss, ground)": ll(y, d["p_model"]),
            "blind market (score line only)": ll(y, d["p_blind"])}
    first = d.groupby("match_id").first()
    acc = float(((first["prior_a"] >= 0.5) == (first["a_won"] == 1)).mean() * 100)
    markets = {"blind market (knows less than us)": d["p_blind_a"].to_numpy(),
               "market knows what we know": d["p_a"].to_numpy()}
    rows = []
    for costs, cname in (((0.0, 0.0), "no costs"), ((0.01, 0.05), "1-pt spread, 5% commission")):
        for mname, mk in markets.items():
            for clear in (0.0, 0.05, 0.10, 0.15):
                for rule, fn in (("model edge", edge_rule), ("back our favourite when it drifts", informed_swing)):
                    rows.append({"costs": cname, "market": mname, "trade only if prior is": f">= {50 + 100 * clear:.0f}%",
                                 "rule": rule} | fn(d, mk, clear, costs))
    res = pd.DataFrame(rows)
    pd.to_pickle({"info": info, "acc": acc, "res": res}, CACHE / "info_results.pkl")
    parts = ["# What knowing the teams, XIs, toss and ground is worth",
             "Generated by research/info_edge.py; read README.md, \"Can swing trading win every match?\".",
             "In-play log loss on the same balls (lower is better): "
             + "; ".join(f"{k} {v:.4f}" for k, v in info.items())
             + f". Pre-match pick right: {acc:.1f}% of matches.",
             "Results per match as % of the money at risk in it.", fmt(res)]
    (HERE / "INFO_EDGE.md").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    print("done")
