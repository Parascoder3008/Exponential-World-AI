"""T20 win predictor app:  streamlit run app.py  (or double-click "IPL Predictor.bat")"""
from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from iplquant import data
from iplquant import odds as O
from iplquant.ingest import LEAGUES
from iplquant.live import LiveSession, MatchState
from iplquant.models import Bundle, train_bundle
from iplquant.trader import TraderConfig, advise

ROOT = Path(__file__).parent
st.set_page_config(page_title="T20 win predictor", page_icon="🏏", layout="wide")


@st.cache_resource(show_spinner="Loading model (first run trains it, about 15 seconds)...")
def load_bundle() -> Bundle:
    try:
        return Bundle.load()
    except FileNotFoundError:
        b = train_bundle()
        b.save()
        return b


@st.cache_resource(show_spinner="Loading match history...")
def history():
    return data.load()


@st.cache_data
def league_lists(league: str) -> tuple[list, list]:
    """Teams in the league's latest season, and grounds used in its last three."""
    m = history()[0]
    m = m[m["league"] == league]
    last = m["season"].max()
    now = m[m["season"] == last]
    teams = sorted(set(now["team1"]) | set(now["team2"]))
    venues = m[m["season"] >= last - 2]["venue"].value_counts().index.tolist()
    return teams, venues


def pct(p: float) -> str:
    return f"{p * 100:.1f}%"


def fair(p: float) -> str:
    return f"{O.fair_odds(min(max(p, 1e-4), 1 - 1e-4)):.2f}"


bundle = load_bundle()

with st.sidebar:
    codes = [c for c in LEAGUES if c in bundle.inplay.leagues]
    league = st.selectbox("League", codes, format_func=LEAGUES.get, key="league")
    st.caption(f"Model trained on {len(codes)} leagues through {bundle.trained_through}. "
               "Run `ipl refresh` for newer results.")
    with st.expander("Trading settings"):
        bankroll = st.number_input("Bankroll", min_value=100.0, value=100_000.0, step=1000.0)
        commission = st.slider("Exchange commission", 0.0, 0.10, 0.05, 0.005)
        entry_edge = st.slider("Open a trade at this edge (probability points)", 1, 15, 4) / 100
        exit_edge = st.slider("Hedge when edge falls below", 0, 5, 1) / 100
        stop_loss = st.slider("Stop loss (share of money at risk)", 0.1, 1.0, 0.5, 0.05)
        kelly = st.slider("Kelly fraction", 0.05, 1.0, 0.25, 0.05)
        max_risk = st.slider("Max risk per trade (% of bankroll)", 0.5, 10.0, 2.0, 0.5) / 100
    cfg = TraderConfig(commission=commission, entry_edge=entry_edge, exit_edge=exit_edge,
                       stop_loss=stop_loss, kelly_fraction=kelly, max_risk_frac=max_risk)

teams, venues = league_lists(league)
st.title(f"{LEAGUES[league]} win predictor")
st.caption("Probabilities are model estimates, not guarantees. Nothing here places a bet.")

live, worm, pre, calc, rep = st.tabs(["Live match", "Replay a match", "Before the match",
                                      "Hedge and arbitrage", "How good is it?"])

# ---- live ------------------------------------------------------------------
with live:
    c1, c2, c3 = st.columns(3)
    first = c1.selectbox("Batting first", teams, key="first")
    second = c2.selectbox("Bowling first", [t for t in teams if t != first], key="second")
    venue = c3.selectbox("Ground", venues, key="venue")

    with st.expander("Before the first ball: toss, par score and the market's opinion", expanded=True):
        c1, c2, c3 = st.columns(3)
        sent_in = c1.radio(f"{first} are batting first because they", ("chose to", "were sent in"),
                           horizontal=True, key="sent_in") == "were sent in"
        par_in = c2.number_input("Par score today (0 = from the ground's history)", 0.0, 300.0, 0.0, 0.5,
                                 key="par", help="Best figure: the market's first-innings runs line at the "
                                 "toss, because it already knows today's pitch.")
        prior_src = c3.radio("Pre-match strength from", ("bookmaker odds", "model ratings"),
                             horizontal=True, key="prior_src",
                             help="The model's own team ratings are weak before a ball is bowled (about "
                                  "56% right). Pre-match odds already contain the toss, the XIs and the "
                                  "pitch, so use them when you have them.")
        sess = LiveSession(bundle, first, second, venue, sent_in=sent_in, par=par_in or None)
        sess.league = league
        if prior_src == "bookmaker odds":
            c1, c2, _ = st.columns(3)
            oa = c1.number_input(f"Pre-match odds, {first}", 1.01, 100.0, round(1 / sess.pm_a, 2), 0.01)
            ob = c2.number_input(f"Pre-match odds, {second}", 1.01, 100.0, round(1 / (1 - sess.pm_a), 2), 0.01)
            sess.anchor_prior(O.devig(oa, ob)[0])
        src = "the odds, margin removed" if prior_src == "bookmaker odds" else "the model's team ratings"
        st.caption(f"Before the first ball: {first} {pct(sess.prob_a())}, from {src}. Par {sess.par:.0f}.")

    c1, c2, c3, c4, c5 = st.columns(5)
    innings = c1.radio("Innings", (1, 2), horizontal=True, key="innings")
    score = c2.number_input("Score", 0, 400, 86, key="score")
    wickets = c3.number_input("Wickets down", 0, 9, 2, key="wickets")
    over = c4.number_input("Overs completed", 0, 19, 10, key="over")
    ball = c5.number_input("Balls into this over", 0, 5, 0, key="ball")
    balls = int(over) * 6 + int(ball)
    target = line = None
    if innings == 2:
        target = st.number_input(f"Target for {second}", 1, 400, int(round(sess.par)) + 1, key="target")
    else:
        line = st.number_input("Innings-runs line to price (optional, 0 = skip)", 0.0, 400.0, 0.0, 0.5,
                               key="line") or None
    sess.state = MatchState(innings, int(score), int(wickets), balls, target)
    p_a = sess.prob_a()          # P(batting first wins)
    batting = first if innings == 1 else second

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(f"{first} win", pct(p_a), help=f"Fair odds {fair(p_a)}")
    m2.metric(f"{second} win", pct(1 - p_a), help=f"Fair odds {fair(1 - p_a)}")
    m1.progress(float(p_a))
    if innings == 1:
        tot = bundle.innings_total(score, wickets, balls, sess.pm_a, sess.par, line)
        m3.metric("Projected total", f"{tot['expected_total']:.0f}",
                  help=f"Typical miss: plus or minus {tot['sd']:.0f} runs")
        m4.metric("Par", f"{sess.par:.0f}")
        if line:
            st.write(f"Chance the innings finishes **over {line}**: {pct(tot['p_over'])} "
                     f"(fair odds over {fair(tot['p_over'])}, under {fair(1 - tot['p_over'])})")
    elif score >= target:
        m3.metric("Result", f"{second} won")
    else:
        m3.metric("Needs", f"{target - score} off {120 - balls}")
        m4.metric("Required rate", f"{(target - score) * 6 / (120 - balls):.2f}")

    st.subheader(f"Trade on {first}")
    c1, c2, c3 = st.columns(3)
    pc = min(max(p_a, 1e-4), 1 - 1e-4)
    back = c1.number_input(f"Price to back {first}", 1.01, 1000.0, round(max(O.fair_odds(pc), 1.02), 2), 0.01)
    lay = c2.number_input(f"Price to lay {first}", 1.01, 1000.0, round(max(O.fair_odds(pc) * 1.01, 1.03), 2), 0.01)
    pos_text = c3.text_input(f"Your open bets on {first}", "", placeholder="back@2.50x1000, lay@2.10x400")
    try:
        pos = O.Position()
        for part in [x for x in pos_text.split(",") if x.strip()]:
            side, rest = part.strip().split("@")
            price, stake = rest.split("x")
            pos.add(O.Bet(side.strip(), float(price), float(stake)))
        risk = pos.bets[0].liability if pos.bets else 0.0
        if lay < back:
            st.warning("The lay price is normally at or above the back price. Check the two prices.")
        a = advise(pc, back, lay, bankroll, cfg, pos, risk)
        if a["action"] == "enter":
            st.success(f"**Open: {a['side'].upper()} {first} at {a['odds']:.2f}, stake {a['stake']:,.0f}** "
                       f"(money at risk {a['liability']:,.0f}). Model {pct(pc)} vs market "
                       f"{pct(a['market_prob_a_mid'])}, edge {a['edge']*100:.1f} points.")
        elif a["action"] == "exit":
            locked = a["locked_if_hedged_now"]
            (st.success if locked > 0 else st.error)(
                f"**Hedge now: {a['side'].upper()} {first} at {a['odds']:.2f}, stake {a['stake']:,.0f}** "
                f"({a['reason']}). Result either way after commission: {locked:+,.0f} "
                f"({'green on both outcomes' if locked > 0 else 'red on both outcomes - this locks in a loss'}).")
        elif pos.bets:
            st.info(f"**Hold.** Edge of {a['edge']*100:.1f} points remains. Hedging now would lock "
                    f"{a['locked_if_hedged_now']:+,.0f} either way.")
        else:
            st.info(f"**No trade.** Model {pct(pc)} vs market {pct(a['market_prob_a_mid'])}: "
                    f"the gap is below your {entry_edge*100:.0f}-point entry bar.")
    except (ValueError, IndexError):
        st.error("Could not read the open bets. Use the form back@2.50x1000, lay@2.10x400")


# ---- replay ------------------------------------------------------------------
@st.cache_data(show_spinner="Running the match through the model...")
def match_worm(match_id: str) -> tuple[dict, pd.DataFrame]:
    """The model's probability before every ball of a past match, as the live app would show it."""
    matches, all_balls = history()
    m = matches.loc[matches["match_id"] == match_id].iloc[0]
    b = all_balls[all_balls["match_id"] == match_id]
    a = b.loc[b["innings"] == 1, "batting_team"].iloc[0]
    other = m["team2"] if a == m["team1"] else m["team1"]
    s = LiveSession(bundle, a, other, m["venue"])
    s.league = m["league"]
    rows = []
    for inn in (1, 2):
        if inn == 2:
            s.state.start_second_innings(int(m["target_runs"]))
        for r in b[b["innings"] == inn].itertuples(index=False):
            st_ = s.state
            if st_.is_over:
                break
            rows.append({"ball": len(rows) + 1, "innings": inn,
                         "over": f"{st_.balls_bowled // 6}.{st_.balls_bowled % 6}",
                         "score": f"{st_.score}/{st_.wickets}", "p": s.prob_a() * 100})
            st_.ball(r.runs_total, r.wicket, bool(r.legal))
    info = {"first": a, "second": other, "winner": m["winner"], "venue": m["venue"],
            "date": str(m["date"].date()), "first_total": int(m["target_runs"]) - 1}
    return info, pd.DataFrame(rows)


with worm:
    matches = history()[0]
    recent = matches[(matches["league"] == league) & matches["standard"]].tail(80).iloc[::-1]
    label = {r.match_id: f"{r.date.date()}  {r.team1} v {r.team2}  ({r.venue})"
             for r in recent.itertuples(index=False)}
    mid = st.selectbox("Match", list(label), format_func=label.get, key="replay")
    if mid:
        info, w = match_worm(mid)
        st.markdown(f"**{info['first']}** made {info['first_total']}; **{info['winner']}** won.")
        base = alt.Chart(w).encode(
            x=alt.X("ball:Q", title="Ball of the match", axis=alt.Axis(grid=False)),
            y=alt.Y("p:Q", title=f"{info['first']} win %", scale=alt.Scale(domain=[0, 100])))
        tip = [alt.Tooltip("innings:O", title="Innings"), alt.Tooltip("over:N", title="Overs"),
               alt.Tooltip("score:N", title="Score"), alt.Tooltip("p:Q", title="Win %", format=".1f")]
        brk = w.loc[w["innings"] == 2, "ball"].min()
        layers = [alt.Chart(pd.DataFrame({"y": [50]})).mark_rule(strokeDash=[4, 4], opacity=0.4)
                  .encode(y="y:Q"),
                  base.mark_line(strokeWidth=2),
                  base.mark_circle(size=120, opacity=0).encode(tooltip=tip)]
        if pd.notna(brk):
            layers.insert(1, alt.Chart(pd.DataFrame({"x": [brk]})).mark_rule(opacity=0.3).encode(x="x:Q"))
        st.altair_chart(alt.layer(*layers), width="stretch")
        st.caption("Uses today's model and team ratings, and the model has seen this match: a picture "
                   "of how it reads the scoreboard, not a forecast made on the day. Vertical line: "
                   "innings break.")
        with st.expander("Ball by ball"):
            st.dataframe(w.rename(columns={"p": f"{info['first']} win %"}).round(1),
                         hide_index=True, width="stretch")

# ---- pre-match ---------------------------------------------------------------
with pre:
    st.warning("Measured on 2021-2026 the pre-match model gets about 56% of winners right "
               "(48% in the IPL). Treat these numbers as a prior, not as something to bet on.")
    c1, c2, c3 = st.columns(3)
    t1 = c1.selectbox("Team 1", teams, index=0, key="t1")
    t2 = c2.selectbox("Team 2", [t for t in teams if t != t1], key="t2")
    v = c3.selectbox("Ground", venues, key="v")
    c1, c2 = st.columns(2)
    tw = c1.selectbox("Toss winner", ["Not known yet", t1, t2])
    td = c2.selectbox("Toss decision", ["bat", "field"])
    r = bundle.prematch_prob(t1, t2, v, None if tw == "Not known yet" else tw, td, league=league)
    c1, c2, c3 = st.columns(3)
    c1.metric(t1, pct(r["p_team1"]), help=f"Fair odds {fair(r['p_team1'])}")
    c2.metric(t2, pct(r["p_team2"]), help=f"Fair odds {fair(r['p_team2'])}")
    c3.metric("Par first-innings score", f"{r['par']:.0f}")
    st.caption("Squads are taken from each side's most recent playing XI in the data.")

# ---- calculators -------------------------------------------------------------
with calc:
    left, right = st.columns(2)
    with left:
        st.subheader("Hedge an open bet")
        side = st.radio("You", ("backed", "laid"), horizontal=True)
        o1 = st.number_input("at price", 1.01, 1000.0, 2.50, 0.01)
        s1 = st.number_input("with stake", 1.0, 1e9, 1000.0, 100.0)
        b2 = st.number_input("Current price to back", 1.01, 1000.0, 1.98, 0.01)
        l2 = st.number_input("Current price to lay", 1.01, 1000.0, 2.00, 0.01)
        p0 = O.Position().add(O.Bet("back" if side == "backed" else "lay", o1, s1))
        h = p0.hedge(b2, l2)
        net = p0.locked(b2, l2, commission)
        st.write(f"Place: **{h.side.upper()} at {h.odds:.2f}, stake {h.stake:,.2f}** "
                 f"(liability {h.liability:,.2f})")
        (st.success if net > 0 else st.error)(
            f"Result either way after {commission*100:.1f}% commission: **{net:+,.2f}** - "
            f"{'green on both outcomes' if net > 0 else 'red on both outcomes'}")
    with right:
        st.subheader("Arbitrage between two bookmakers")
        oa = st.number_input("Best price on team A", 1.01, 1000.0, 2.10, 0.01)
        ob = st.number_input("Best price on team B (at a different bookmaker)", 1.01, 1000.0, 2.06, 0.01)
        tot_stake = st.number_input("Total to stake", 1.0, 1e9, 1000.0, 100.0)
        arb = O.arbitrage(oa, ob, tot_stake)
        if arb["is_arb"]:
            st.success(f"Arbitrage: stake **{arb['stake_a']:,.2f} on A** and **{arb['stake_b']:,.2f} on B**. "
                       f"Returns {arb['payout']:,.2f} whoever wins: profit **{arb['profit']:+,.2f}** "
                       f"({arb['roi']*100:.2f}%).")
        else:
            st.info(f"No arbitrage: the two prices imply {arb['book_sum']*100:.1f}% (needs to be under 100%). "
                    f"Splitting {tot_stake:,.0f} to equalise would lose {-arb['profit']:,.2f} either way.")
        st.caption("Bookmakers limit or close accounts that do this, and can void a bet after "
                   "the other side is already placed.")

# ---- report ------------------------------------------------------------------
with rep:
    path = ROOT / "reports" / "metrics.json"
    if not path.exists():
        st.info("Run `ipl evaluate` to generate the evaluation report.")
    else:
        m = json.loads(path.read_text())
        st.caption(f"Walk-forward on seasons {m['test_seasons'][0]}-{m['test_seasons'][-1]}: every season "
                   "is predicted by models trained only on earlier seasons.")
        a, b, c = st.columns(3)
        a.metric("Pre-match accuracy (after toss)", pct(m["prematch"]["model_after_toss"]["accuracy"]))
        a.caption("A coin flip scores 50%.")
        b.metric("In-play log loss (lower is better)", f"{m['inplay']['model']['log_loss']:.3f}")
        b.caption(f"Reference-repo approach: {m['inplay']['reference_repo_style_baseline']['log_loss']:.3f}. "
                  "Ignoring the scoreboard: 0.693.")
        c.metric("Innings total error", f"{m['totals']['mae']:.1f} runs")
        c.caption("Average miss when projecting the first-innings total.")
        lg = m["inplay"].get("by_league", {}).get(league)
        if lg:
            st.write(f"{LEAGUES[league]}: in-play log loss **{lg['model']:.3f}** over {lg['matches']} "
                     f"matches (reference-repo approach {lg['baseline']:.3f}).")
        st.subheader("Is a 70% call right 70% of the time?")
        cal = pd.DataFrame(m["inplay"]["calibration"])
        cal["Model said"] = (cal["predicted"] * 100).round(1)
        cal["Actually won"] = (cal["observed"] * 100).round(1)
        st.line_chart(cal.assign(Perfect=cal["Model said"]).set_index("Model said")[["Actually won", "Perfect"]],
                      x_label="Model said (%)", y_label="Batting side won (%)")
        st.subheader("Trading rule against simulated markets")
        st.warning("Simulated prices, not real odds. This shows how the outcome depends on how "
                   "sharp the market is. It is not evidence of profit.")
        g = pd.DataFrame(m["trading"]["simulated_market_grid"])
        show = g[["scenario", "market_logloss", "model_logloss", "trades", "roi_on_risk_pct",
                  "green_both_sides_pct", "red_both_sides_pct", "prob_profit_pct"]].round(3)
        show.columns = ["Simulated market", "Market log loss", "Model log loss", "Trades",
                        "ROI on risk %", "Green both sides %", "Red both sides %", "Chance of profit %"]
        st.dataframe(show, hide_index=True, width="stretch")
