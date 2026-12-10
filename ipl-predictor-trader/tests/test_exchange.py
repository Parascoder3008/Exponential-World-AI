import json
import os
import time
from pathlib import Path

import pytest

from iplquant import odds as O
from iplquant.exchange import mock, scoreparse
from iplquant.exchange.bot import RiskLimits, TradingBot, match_runner, summary
from iplquant.exchange.browser import BrowserExchange, PlaceResult, Snapshot, fill_price, parse_price
from iplquant.exchange.config import SiteConfig
from iplquant.trader import TraderConfig

S = scoreparse.Score


# ---- pure helpers -------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("MI 96/3 (12.0)", S(1, 96, 3, 72)),
    ("MI 96-3 (12.2 ov)", S(1, 96, 3, 74)),
    ("Mumbai Indians 0/0 (0.0)", S(1, 0, 0, 0)),
    ("CSK 180/6 (20) | MI 96/3 (12)", S(2, 96, 3, 72, 181)),
    ("MI 96/3 (12.0) Target 181", S(2, 96, 3, 72, 181)),
    ("CSK 150 all out | MI 20/1 (3.1)", S(2, 20, 1, 19, 151)),
    ("96/3 in 12.4 overs, need 85 from 44 balls", S(2, 96, 3, 76, 181)),
])
def test_score_parser(text, want):
    assert scoreparse.parse(text) == want


@pytest.mark.parametrize("text,want", [
    # as read from a live page (first innings), with the scheduled overs set to 20
    ("Australia\nYet to bat\n:\nEngland\n7.61 \nCRR\n118/2\nINN 1 | 15.3/20 OV", S(1, 118, 2, 93)),
    ("Australia Yet to bat : England 7.64 CRR 112/2 DRI 14.4/20 OV", S(1, 112, 2, 88)),   # drinks
    # seen live 2026-12-02: a finished over is written 13.6 until the next ball
    ("Abu Dhabi Knight Riders Yet to bat : Desert Vipers 6.79 CRR 95/3 INN 1 | 13.6/20 OV", S(1, 95, 3, 84)),
    ("A Yet to bat : B 8.00 CRR 160/5 INN 1 | 19.6/20 OV", S(1, 160, 5, 120)),
    ("A Yet to bat : B 8.00 CRR 160/5 INN 1 | 20.6/20 OV", None),
    ("Australia Yet to bat : England 7.61 CRR 118/2 INN 1 | 15.3/50 OV", None),           # a one-day match
    ("Australia Yet to bat : England 7.61 CRR 118/2 INN 1 | 9.3/15 OV", None),            # cut by rain
    # second innings: layout inferred, the run rate says whose score is the chase
    ("Australia 165/7 : England 7.50 CRR 75/2 INN 2 | 10.0/20 OV", S(2, 75, 2, 60, 166)),
    ("Australia 7.50 CRR 75/2 : England 165/7 INN 2 | 10.0/20 OV", S(2, 75, 2, 60, 166)),
    ("Australia 165/7 : England 3.00 CRR 75/2 INN 2 | 10.0/20 OV", None),                 # does not add up
])
def test_score_parser_reads_the_match_tracker_scoreboard(text, want):
    assert scoreparse.parse(text) == want


@pytest.mark.parametrize("text", [None, "", "Match starts at 19:30", "MI 96/3 (12.7)", "MI 96/13 (12.0)"])
def test_score_parser_refuses_what_it_cannot_read(text):
    assert scoreparse.parse(text) is None


def test_price_readers():
    assert parse_price("2.04\n£1,203") == 2.04
    assert parse_price("-") is None and parse_price("") is None and parse_price("0.5") is None
    assert fill_price("Matched: BACK X @ 3.50  stake 100.00") == 3.5
    assert fill_price("stake 100") is None


def test_price_ladder():
    assert O.to_tick(2.037, "down") == 2.02 and O.to_tick(2.037, "up") == 2.04
    assert O.to_tick(3.33, "up") == 3.35 and O.to_tick(7.31, "down") == 7.2
    assert O.to_tick(0.5) == 1.01 and O.to_tick(5000) == 1000.0


def test_runner_matching():
    names = ["Royal Challengers Bengaluru", "Gujarat Titans"]
    assert match_runner(names, "Gujarat Titans") == 1
    assert match_runner(["RCB", "GT"], "Gujarat Titans") == 1
    assert match_runner(["Bengaluru", "Gujarat"], "Royal Challengers Bengaluru") == 0
    assert match_runner(["MI", "CSK"], "Chennai Super Kings", {"CSK": "Chennai Super Kings"}) == 1
    assert match_runner(["Team X", "Team Y"], "Perth Scorchers") is None


def test_site_config_round_trip(tmp_path):
    cfg = mock.practice_site()
    assert cfg.missing(execute=True) == []
    again = SiteConfig.load(cfg.save(tmp_path / "s.json"))
    assert again == cfg
    assert "stake_input" in SiteConfig(url="x", runner_name=["a", "b"], back_price=["a", "b"],
                                       lay_price=["a", "b"]).missing(execute=True)
    (tmp_path / "bad.json").write_text(json.dumps({"url": "x", "password": "no"}))
    with pytest.raises(ValueError):
        SiteConfig.load(tmp_path / "bad.json")


# ---- bot logic with a scripted exchange ---------------------------------------
class FakeExchange:
    """Plays back a list of (score_text, back_a, lay_a) with team A as runner 2."""
    def __init__(self, frames, fill_better=0.0):
        self.frames, self.i, self.orders, self.fill_better = frames, 0, [], fill_better

    def read(self):
        score, back, lay = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return Snapshot(time.time(), ["Chennai Super Kings", "Mumbai Indians"],
                        [2.0, back], [2.02, lay], score)

    def place(self, runner, side, odds, stake):
        self.orders.append((runner, side, odds, stake))
        better = odds + self.fill_better if side == "back" else odds - self.fill_better
        return PlaceResult(True, "matched", True, round(better, 2))


def frames(prices, start_runs=60):
    return [(f"MI {start_runs + i}/0 ({5 + i // 6}.{i % 6})", 1 / (p + 0.005), 1 / (p - 0.005))
            for i, p in enumerate(prices)]


def make_bot(bundle, ex, mode="execute", tmp=None, prior="model", signals=False, min_clear=0.0, **lim):
    clock = iter(range(10_000)).__next__
    return TradingBot(ex, bundle, mode, "Mumbai Indians", "Chennai Super Kings", "Wankhede Stadium",
                      cfg=TraderConfig(commission=0.02), bankroll=10_000,
                      limits=RiskLimits(**({"stop_file": str(tmp / "STOP")} | lim)),
                      ledger_path=tmp / "ledger.jsonl", notify=lambda *_: None, clock=lambda: float(clock()),
                      prior=prior, signals_path=tmp / "signals.jsonl" if signals else None,
                      min_clear=min_clear)


def test_bot_opens_and_greens_with_fill_prices_recorded(bundle, tmp_path):
    # Fast start: the model likes MI well above a 45% market; then the market catches up.
    ex = FakeExchange(frames([0.45] * 3 + [0.55, 0.65, 0.75, 0.80, 0.85]), fill_better=0.02)
    bot = make_bot(bundle, ex, tmp=tmp_path)
    for _ in range(8):
        bot.step()
    assert [o[0] for o in ex.orders] == [1] * len(ex.orders)          # always MI's row
    assert ex.orders[0][1] == "back"
    t = bot.session.trader.trades
    assert len(t) == 1 and t[0]["pnl"] > 0
    assert t[0]["entry_odds"] == round(ex.orders[0][2] + 0.02, 2)    # filled better than asked
    assert t[0]["risk"] <= 100.0 + 1e-9


def test_recorder_saves_every_reading(bundle, tmp_path):
    import csv
    ex = FakeExchange(frames([0.45, 0.5]) + [("Live", 2.0, 2.04)])
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path)
    bot.record_path = tmp_path / "ticks.csv"
    for _ in range(3):
        bot.step()
    rows = list(csv.DictReader(open(tmp_path / "ticks.csv")))
    assert len(rows) == 3 and rows[0]["runs"] == "60" and rows[0]["team_a"] == "Mumbai Indians"
    assert rows[2]["innings"] == "" and float(rows[2]["back_a"]) == 2.0


def test_paper_and_advise_never_click(bundle, tmp_path):
    for mode in ("paper", "advise"):
        ex = FakeExchange(frames([0.45] * 3 + [0.6, 0.8]))
        bot = make_bot(bundle, ex, mode=mode, tmp=tmp_path)
        for _ in range(5):
            bot.step()
        assert ex.orders == [] and bot.session.trader.n_trades == 1


def test_stop_file_hedges_and_stops(bundle, tmp_path):
    ex = FakeExchange(frames([0.45] * 6))
    bot = make_bot(bundle, ex, tmp=tmp_path)
    for _ in range(3):
        bot.step()
    assert bot.session.trader.open_trade is not None
    (tmp_path / "STOP").write_text("")
    out = bot.step()
    assert out["event"] == "stopped" and out["flat"]
    assert bot.session.trader.open_trade is None and len(ex.orders) == 2


def test_daily_loss_limit_blocks_new_positions(bundle, tmp_path):
    ex = FakeExchange(frames([0.45] * 4))
    bot = make_bot(bundle, ex, tmp=tmp_path, daily_loss_limit=0.0)
    for _ in range(4):
        out = bot.step()
    assert ex.orders == [] and out["reason"] == "daily loss limit reached"


def test_unreadable_score_means_no_trading(bundle, tmp_path):
    ex = FakeExchange([("Live", 1 / 0.455, 1 / 0.445)] * 4)
    bot = make_bot(bundle, ex, tmp=tmp_path)
    for _ in range(4):
        out = bot.step()
    assert ex.orders == [] and out["reason"] == "no score yet" and bot.unreadable == 4


def test_market_prior_starts_level_with_the_price(bundle, tmp_path):
    # Same frames that make the model-prior bot back MI at once: anchored to the market
    # it agrees with the 45% price, so it waits.
    ex = FakeExchange(frames([0.45] * 3 + [0.30] * 3))
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path, prior="market")
    outs = [bot.step() for _ in range(3)]
    assert all(o["action"] == "hold" for o in outs)
    assert abs(outs[0]["p_model"] - outs[0]["p_market"]) < 0.005
    assert bot.session.pm_a < bot.session.pm_model      # the market rated MI lower than the model
    assert ex.orders == [] and bot.session.trader.n_trades == 0


def test_a_loose_price_does_not_set_the_prior(bundle, tmp_path):
    ex = FakeExchange([("MI 60/0 (5.0)", 1.6, 2.6)] * 2)
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path, prior="market")
    assert bot.step()["reason"] == "waiting for a tight price to set the prior"
    assert not bot.session.anchored and bot.session.trader.n_trades == 0


@pytest.mark.parametrize("second,why", [
    ("MI 110/3 (14.0) | CSK 4/0 (0.3)", "shortened"),          # rain cut the first innings
    ("CSK 4/0 (0.3) Target 111", "shortened"),                  # same, page shows no first innings
    ("MI 120/3 (20.0) | CSK 4/0 (0.3) Target 96", "revised"),   # full innings, DLS target
])
def test_rain_affected_matches_stop_the_bot(bundle, tmp_path, second, why):
    first = "MI 110/3 (13.0)" if why == "shortened" else "MI 120/3 (20.0)"
    ex = FakeExchange([(first, 2.0, 2.02), (second, 2.0, 2.02)])
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path)
    bot.step()
    out = bot.step()
    assert out["event"] == "stopped" and why in out["why"]


def test_forward_report_scores_model_against_market(bundle, tmp_path):
    from iplquant import forward, swings
    # MI bat first and lose a chase of 151.
    fs = frames([0.50, 0.52, 0.54]) + [
        ("MI 150/6 (20.0) | CSK 100/2 (12.0)", 1 / 0.305, 1 / 0.295),
        ("MI 150/6 (20.0) | CSK 151/2 (18.0)", 1 / 0.305, 1 / 0.295)]
    bot = make_bot(bundle, FakeExchange(fs), mode="paper", tmp=tmp_path, prior="market", signals=True)
    while bot.finished is None:
        bot.step()
    assert bot.finished["a_won"] is False
    r = forward.report(tmp_path / "signals.jsonl", bundle)
    assert r["matches_with_result"] == 1 and r["ball_states"] == 4
    assert 0 < r["logloss_market"] < 1 and 0 < r["logloss_model"] < 1 and "logloss_model_own_prior" in r
    assert r["bar_met"] is False                         # one match is nowhere near 300 trades
    assert "Forward test" in forward.to_markdown(r)
    # MI went from 54% to 30% and lost: the swing rules backed them at 30% and held or cut.
    assert set(r["swing_rules"]) == set(swings.SWING_RULES) and "price_slope" in r
    assert all(s["traded"] <= 1 and s["pnl"] <= 0 for s in r["swing_rules"].values())
    assert "Swing trading on these prices" in forward.to_markdown(r)
    # the match is filed under its pre-match labels; this bot started in the sixth over, so
    # its first price is not a pre-match price and it is not compared with the model's rating
    assert "joined late" in r["by_tag"] and not any("market" in t for t in r["by_tag"])
    on_time = {"rows": [{"prior_model": 0.62, "par": 185, "par_venue": 170},
                        {"prior_model": 0.62, "p_market": 0.55, "innings": 1, "balls": 0}]}
    assert forward.run_tags(on_time) == ["clear", "model disagrees with market", "high-scoring pitch"]
    assert all(o["matches"] == 1 and o["logloss_market"] == r["logloss_market"] for o in r["by_tag"].values())
    assert "By pre-match label" in forward.to_markdown(r)


def test_unclear_matches_are_skipped(bundle, tmp_path):
    # Same prices that open a trade in the test above, but no pre-match rating is 99% clear.
    ex = FakeExchange(frames([0.45] * 3 + [0.55, 0.65]))
    bot = make_bot(bundle, ex, tmp=tmp_path, min_clear=0.49)
    reasons = [bot.step().get("reason", "") for _ in range(5)]
    assert ex.orders == [] and bot.session.trader.n_trades == 0
    assert any(r.startswith("unclear match") for r in reasons)


def test_paper_fills_wait_out_the_bet_delay(bundle, tmp_path):
    # Price holds through the delay: filled, at the price on offer after it.
    ex = FakeExchange(frames([0.45] * 4))
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path)
    bot.fill_delay, bot.sleep = 5.0, lambda s: None
    assert bot.step()["action"] == "enter" and bot.session.trader.n_trades == 1
    # Price shortens during the delay (MI 45% -> 55%): the back bet is not matched.
    ex = FakeExchange(frames([0.45, 0.55, 0.55]))
    bot = make_bot(bundle, ex, mode="paper", tmp=tmp_path)
    bot.fill_delay, bot.sleep = 5.0, lambda s: None
    assert bot.step()["reason"] == "order not filled" and bot.session.trader.n_trades == 0
    assert ex.orders == []                              # paper never clicks, delay or not


def test_forward_report_takes_a_missing_result_from_the_match_data(bundle, tmp_path):
    import pandas as pd
    from iplquant import forward
    bot = make_bot(bundle, FakeExchange(frames([0.50, 0.52, 0.54])), mode="paper", tmp=tmp_path,
                   prior="market", signals=True)
    for _ in range(3):
        bot.step()
    bot.stop("stopped by you")                          # the bot never saw the result
    bot._signal(bot.finished)
    assert forward.report(tmp_path / "signals.jsonl")["matches_with_result"] == 0
    res = pd.DataFrame({"date": [pd.Timestamp("1970-01-01")], "team1": ["Chennai Super Kings"],
                        "team2": ["Mumbai Indians"], "winner": ["Mumbai Indians"]})
    r = forward.report(tmp_path / "signals.jsonl", results=res)
    assert r["matches_with_result"] == 1 and r["ball_states"] == 3


def test_unknown_runners_stop_the_bot(bundle, tmp_path):
    ex = FakeExchange(frames([0.5]))
    bot = TradingBot(ex, bundle, "paper", "Perth Scorchers", "Sydney Sixers", "Perth Stadium",
                     ledger_path=tmp_path / "l.jsonl", notify=lambda *_: None)
    with pytest.raises(RuntimeError):
        bot.step()


# ---- real browser against the practice exchange --------------------------------
def _chrome():
    if os.environ.get("IPLQUANT_CHROME"):
        return os.environ["IPLQUANT_CHROME"]
    p = Path("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome")
    return str(p) if p.exists() else None


@pytest.fixture(scope="module")
def practice(bundle, prepared, tmp_path_factory):
    pytest.importorskip("playwright")
    matches, balls, *_ = prepared
    d = mock.build_ticks(bundle, matches, balls, "ipl-1535465")
    site = mock.write_site(d, tmp_path_factory.mktemp("practice"), ms=60)
    srv = mock.serve(site, 8791)
    yield d, mock.practice_site(8791)
    srv.shutdown()


@pytest.fixture
def browser_ex(practice, tmp_path):
    d, cfg = practice
    try:
        ex = BrowserExchange(cfg, profile_dir=tmp_path / "profile", headless=True,
                             executable_path=_chrome()).start()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no browser: {e}")
    ex.page.wait_for_selector("#market .back")
    yield ex
    ex.close()


def test_practice_data_is_a_real_match(practice):
    d, _ = practice
    assert d["runners"] == [d["bowling_first"], d["batting_first"]]   # A is deliberately 2nd
    assert all(scoreparse.parse(t["score"]) for t in d["ticks"])
    assert d["ticks"][-1]["status"].startswith("Closed")


def test_calibration_picker_records_a_working_selector(browser_ex):
    from iplquant.exchange import calibrate
    pg = browser_ex.page
    calibrate.install(pg)
    pg.evaluate("() => { window.__iqPick = null; window.__iqArmed = true; }")
    pg.click("#market tr:nth-of-type(2) .lay")
    sel = pg.evaluate("() => window.__iqPick")
    assert pg.evaluate("(s) => document.querySelector(s) === document.querySelector('#market tr:nth-of-type(2) .lay')", sel)
    assert pg.is_hidden("#slip")                    # the captured click did not reach the page
    back = calibrate.readback(browser_ex)
    assert "runner 2" in back and "innings" in back and "NOT READABLE" not in back


def _market(title, rows, suspended=False):
    """A market block built like probet247's: three back prices worst to best, then
    three lay prices best to worst, each with the amount on offer under the price."""
    def cell(price, amount):
        return f'<div class="flex-1"><span>{price}<span>{amount}</span></span></div>'

    def row(name, backs, lays):
        group = lambda ps: '<div class="hidden md:flex">' + "".join(cell(p, "50K") for p in ps) + "</div>"  # noqa: E731
        return (f'<div class="grid grid-cols-6"><div class="truncate w-full capitalize">{name}</div>'
                f'<div>{group(backs)}<div class="md:hidden">{cell(backs[-1], "50K")}</div>{group(lays)}</div></div>')
    return (f"<section><span>{title}</span>" + ("<div>SUSPENDED</div>" if suspended else "")
            + "<div>" + "".join(row(*r) for r in rows) + "</div></section>")


def test_reader_takes_the_named_market_and_skips_a_suspended_one(browser_ex):
    cfg = SiteConfig.load(Path(__file__).parents[1] / "probet247.json")
    assert cfg.missing() == []
    browser_ex.cfg = cfg
    score = '<div class="sr-lmt-plus-21-scb__wrapper">A Yet to bat : B 7.61 CRR 118/2 INN 1 | 15.3/20 OV</div>'
    book = _market("Bookmaker", [("B", [50, 52, 54], [56, 58, 60]), ("A", [1, 2, 3], [4, 5, 6])])
    odds = [("A", [2.80, 2.82, 3], [3.05, 3.10, 3.15]), ("B", [1.47, 1.48, 1.49], [1.50, 1.51, 1.52])]
    # The bookmaker market comes first on purpose, with the same rows and team names.
    # The row groups are display:none, as on a narrow window: prices must still not be
    # glued to the amounts under them.
    browser_ex.page.set_content(score + book + _market("Match Odds", odds) + "<style>.hidden{display:none}</style>")
    snap = browser_ex.read()
    assert snap.names == ["A", "B"] and snap.back == [3.0, 1.49] and snap.lay == [3.05, 1.50]
    assert scoreparse.parse(snap.score_text) == S(1, 118, 2, 93)
    browser_ex.page.set_content(score + book + _market("Match Odds", odds, suspended=True))
    snap = browser_ex.read()
    assert snap.names == ["A", "B"] and snap.back == [None, None] and snap.lay == [None, None]


def test_a_score_inside_an_embedded_frame_can_be_picked_and_read(browser_ex):
    from dataclasses import replace
    from iplquant.exchange import calibrate
    pg = browser_ex.page
    pg.evaluate("""() => { const f = document.createElement('iframe'); f.id = 'card';
                           f.srcdoc = '<div id="sc">MI 96/3 (12.0)</div>'; document.body.appendChild(f); }""")
    frame = pg.frame_locator("#card")
    frame.locator("#sc").wait_for()
    calibrate.arm(pg)
    assert calibrate.picked(pg) is None
    frame.locator("#sc").click()
    sel = calibrate.picked(pg)
    assert sel.startswith("frame[") and calibrate.describe(pg, sel) == "MI 96/3 (12.0)"
    browser_ex.cfg = replace(browser_ex.cfg, score=sel)
    snap = browser_ex.read()
    assert scoreparse.parse(snap.score_text) == S(1, 96, 3, 72) and snap.priced


def test_bot_trades_a_whole_match_in_the_browser(browser_ex, practice, bundle, tmp_path):
    d, _ = practice
    bot = TradingBot(browser_ex, bundle, "execute", d["batting_first"], d["bowling_first"], d["venue"],
                     cfg=TraderConfig(commission=0.02), bankroll=10_000,
                     limits=RiskLimits(100, 300, str(tmp_path / "STOP")),
                     ledger_path=tmp_path / "ledger.jsonl", notify=lambda *_: None, prior="model")
    out = bot.run(poll_seconds=0.03, max_seconds=60)
    assert out["event"] == "finished" and out["a_won"] == (d["winner"] == d["batting_first"])
    page_bets = browser_ex.page.evaluate("window.__mock.bets")
    orders = [r for r in map(json.loads, (tmp_path / "ledger.jsonl").read_text().splitlines())
              if r.get("event") == "order"]
    assert all(b["runner"] == d["batting_first"] for b in page_bets)
    # The page keeps moving while the bot clicks (a ball every 60 ms here), so a bet can
    # miss its price or the market can close under it. What must hold: the orders the
    # ledger counts as filled are exactly the bets the page matched, at the page's price.
    matched = [b["odds"] for b in page_bets if b["matched"]]
    assert len([o for o in orders if o["ok"]]) == len(matched)
    booked = [(t["entry_odds"], t["exit_odds"]) for t in bot.session.trader.trades]
    flat = [x for pair in booked for x in pair if x == x]
    assert flat == pytest.approx(matched[:len(flat)])
    assert summary(tmp_path / "ledger.jsonl")["matches"] == 1
