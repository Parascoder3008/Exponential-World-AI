"""Command line interface: ``ipl <command>``."""
from __future__ import annotations

import argparse
import json
import sys

from . import odds as O


def _overs_to_balls(overs: str) -> int:
    """'12.3' -> 75 legal balls (12 overs and 3 balls)."""
    whole, _, part = str(overs).partition(".")
    balls = int(part) if part else 0
    if not 0 <= balls <= 5:
        raise SystemExit("overs must look like 12.3 (the part after the dot is balls, 0-5)")
    return int(whole) * 6 + balls


def _parse_position(text: str | None) -> O.Position:
    """'back@2.5x100,lay@2.1x40' -> Position (all bets quoted on team A)."""
    pos = O.Position()
    if not text:
        return pos
    for part in text.split(","):
        side, rest = part.strip().split("@")
        price, stake = rest.split("x")
        pos.add(O.Bet(side.strip(), float(price), float(stake)))
    return pos


def _print(obj) -> None:
    def fmt(v):
        return round(v, 4) if isinstance(v, float) else v
    if isinstance(obj, dict):
        obj = {k: fmt(v) for k, v in obj.items() if k != "features"}
    print(json.dumps(obj, indent=2, default=str))


def _bundle(args):
    from .models import Bundle
    try:
        return Bundle.load(args.model)
    except FileNotFoundError:
        raise SystemExit("no trained model found - run `ipl train` first")


# ---- commands -------------------------------------------------------------
def cmd_ingest(a):
    from pathlib import Path
    from .ingest import LEAGUES, ingest, ingest_leagues
    src = Path(a.json_dir)
    if any((src / code).is_dir() for code in LEAGUES):
        m, b = ingest_leagues(src, a.out)
    else:
        m, b = ingest(src, a.out, league=a.league)
    print(f"wrote {len(m)} matches and {len(b)} deliveries to {a.out}")
    print(m.groupby("league").size().to_string())


def cmd_refresh(a):
    from .data import DEFAULT_DATA_DIR
    from .ingest import download, ingest_leagues
    from .models import train_bundle
    print("Downloading from cricsheet.org ...")
    m, b = ingest_leagues(download(a.dir), a.data or DEFAULT_DATA_DIR)
    last = m.groupby("league")["date"].max()
    print(f"{len(m)} matches. Newest match per league:\n{last.to_string()}")
    bundle = train_bundle(a.data)
    print(f"trained through {bundle.trained_through}; saved to {bundle.save(a.model)}")


def cmd_train(a):
    from .models import train_bundle
    b = train_bundle(a.data)
    print(f"trained through {b.trained_through}; saved to {b.save(a.model)}")


def cmd_evaluate(a):
    from . import report
    r = report.evaluate(a.data)
    out = report.write(r, a.out)
    print(report.to_markdown(r))
    print(f"written to {out}/REPORT.md and {out}/metrics.json")


def cmd_backtest(a):
    import pandas as pd
    from . import backtest, models, report
    from .trader import TraderConfig
    cfg = TraderConfig(commission=a.commission, entry_edge=a.entry_edge, exit_edge=a.exit_edge,
                       stop_loss=a.stop_loss, hedge_exits=not a.hold)
    *_, states = models.prepare(a.data)
    seasons = a.seasons or report.TEST_SEASONS
    oos = models.walk_forward_inplay(states, seasons)
    d = backtest.to_team1(oos)
    if a.odds_csv:
        d = backtest.load_odds_csv(a.odds_csv, d)
        trades = backtest.run(d, cfg, a.bankroll)
        _print(backtest.market_quality(d) | backtest.summarize(trades, d["match_id"].nunique(), a.bankroll))
        if a.trades_out:
            trades.to_csv(a.trades_out, index=False)
        return
    print("No real odds supplied: prices are SIMULATED. This is a stress test, not proof of profit.\n")
    grid = backtest.scenario_grid(oos, cfg)
    cols = ["scenario", "market_logloss", "model_logloss", "trades", "roi_on_risk_pct",
            "green_both_sides_pct", "red_both_sides_pct", "held_to_result_pct", "prob_profit_pct"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(grid[cols].round(3).to_string(index=False))


def cmd_swings(a):
    import pandas as pd
    from . import models, report, swings
    *_, states = models.prepare(a.data)
    oos = models.walk_forward_inplay(states, a.seasons or report.TEST_SEASONS, with_baseline=False)
    r = swings.analyse(oos, tuple(a.thresholds))
    _print(r["lead_changes"])
    cols = ["threshold", "turnaround_pct", "turnaround_pct_if_prices_fair", "avg_profit_when_turned",
            "avg_result_when_not_turned", "roi_pct", "matches_in_profit_pct"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print("\nAt the model's fair prices:")
        print(pd.DataFrame(r["fair_prices"])[cols].round(2).to_string(index=False))
        print("\nAfter a 1-point spread and 5% commission:")
        print(pd.DataFrame(r["with_costs"])[cols].round(2).to_string(index=False))


def cmd_replay(a):
    from . import data
    from .live import replay
    matches, balls = data.load(a.data)
    r = replay(_bundle(a), matches, balls, a.match_id, ledger_path=a.ledger)
    print(f"{r['batting_first']} batted first against {r['bowling_first']}; winner {r['winner']}")
    print("Prices were simulated, so the profit figure is not evidence of anything.")
    for t in r["trades"]:
        print(f"  {t['side']:>4} {r['batting_first']} at {t['entry_odds']:.2f}, stake {t['stake']:,.0f}"
              f" -> {t['exit']}: {t['pnl']:+,.0f}")
    _print(r["summary"])


def _site(path):
    from .exchange.config import SiteConfig
    try:
        return SiteConfig.load(path)
    except FileNotFoundError:
        raise SystemExit(f"no site file at {path} - run `ipl calibrate` first")


def cmd_calibrate(a):
    from .exchange import calibrate
    from .exchange.browser import BrowserExchange
    from .exchange.config import SiteConfig
    cfg = SiteConfig.load(a.out) if a.update else SiteConfig(name=a.name, url=a.url or "")
    ex = BrowserExchange(cfg, headless=False).start()
    try:
        input("A browser window has opened. Log in yourself, open a LIVE match's match-odds "
              "market, then press Enter here.")
        cfg.url = ex.page.url
        calibrate.run(ex.page, cfg, with_slip=not a.read_only)
        print("\nReading the page with what you clicked:\n" + calibrate.readback(ex))
        from pathlib import Path
        dump = Path(a.out).with_suffix(".page.html")
        dump.write_text("<!-- frames: " + " | ".join(f.url.split("?")[0] for f in ex.page.frames)
                        + " -->\n" + ex.page.content(), encoding="utf-8")
        print(f"A copy of the page is in {dump} (it stays on this computer) so the picks can be checked.")
    finally:
        print(f"\nSaved to {cfg.save(a.out)}. Missing for reading: {cfg.missing() or 'nothing'}; "
              f"for placing bets: {cfg.missing(execute=True) or 'nothing'}")
        ex.close()


def cmd_bot(a):
    from .exchange.bot import RiskLimits, TradingBot, load_aliases
    from .exchange.browser import BrowserExchange
    from .trader import TraderConfig
    cfg = _site(a.site)
    missing = cfg.missing(execute=a.mode == "execute")
    if missing:
        raise SystemExit(f"{a.site} is missing {missing}; run `ipl calibrate --update --out {a.site}`")
    if a.mode == "execute" and not a.yes_place_bets:
        raise SystemExit("execute mode clicks real bet slips on whatever account the browser is "
                         "logged into. Re-run with --yes-place-bets once you have checked it is "
                         "the account you mean.")
    bundle = _bundle(a)
    from . import prematch
    xi_a, xi_b = (prematch.resolve_players(prematch.split_names(x), bundle.state.apps)[0] or None
                  for x in (a.xi_a, a.xi_b))
    ex = getattr(a, "ex", None)           # `ipl matchday` hands over the window it opened
    if ex is None:
        ex = BrowserExchange(cfg, headless=a.headless).start()
        wait = not a.no_wait
    else:
        wait = False
    if wait:
        input("Browser open. Log in if needed and open the match-odds market of the match, "
              "then press Enter to start.")
    bot = TradingBot(ex, bundle, a.mode, a.batting_first, a.bowling_first, a.venue, a.league,
                     TraderConfig(commission=a.commission, entry_edge=a.entry_edge),
                     a.bankroll, RiskLimits(a.max_risk, a.daily_loss_limit),
                     ledger_path=a.ledger, aliases=load_aliases(a.alias), record_path=a.record,
                     signals_path=a.signals, sent_in=a.sent_in, par=a.par, prior=a.prior,
                     fill_delay=a.fill_delay, min_clear=a.min_clear, xi_a=xi_a, xi_b=xi_b,
                     ai_tags=[t.strip() for t in (a.ai_tags or "").split(",") if t.strip()])
    # A misspelt name is not an error to the model: it just gets default ratings.
    import difflib
    from .data import normalize_team, normalize_venue
    known = bundle.state
    for name, pool, what in ((normalize_team(a.batting_first), known.team_league, "team"),
                             (normalize_team(a.bowling_first), known.team_league, "team"),
                             (normalize_venue(a.venue), known.venue_league, "ground")):
        if name not in pool and not (what == "ground" and a.par is not None):
            close = difflib.get_close_matches(name, list(pool), n=3)
            print(f"WARNING: no {what} named {name!r} in the data, so it gets a default "
                  f"{'rating' if what == 'team' else 'par (pass --par)'}."
                  + (f" Did you mean: {', '.join(close)}?" if close else ""))
    print(f"Model trained through {bundle.trained_through} (`ipl refresh` fetches newer results). "
          f"League {bot.session.league}, par {bot.session.par:.0f}, prior from the {a.prior}.")
    from pathlib import Path
    if Path(bot.limits.stop_file).exists():     # left over from stopping an earlier match
        Path(bot.limits.stop_file).unlink()
        print("Removed an old STOP file, left from an earlier match.")
    print(f"Mode: {a.mode}. Stop with Ctrl+C or by creating a file named STOP here.")
    if sys.platform == "win32":
        # Keep Windows and the screen awake until this process ends: a sleeping PC stops
        # the bot mid-match, and the scoreboard does not update in a browser that is not shown.
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)
    try:
        _print(bot.run(poll_seconds=cfg.poll_seconds))
    finally:
        ex.close()


def _card(a, bundle) -> dict:
    from . import prematch
    c = prematch.card(bundle, a.batting_first, a.bowling_first, a.venue, a.league, a.sent_in, a.par,
                      a.odds_a, a.odds_b, prematch.split_names(a.xi_a), prematch.split_names(a.xi_b))
    print("\n" + prematch.to_text(c) + "\n")
    return c


def cmd_prematch(a):
    _card(a, _bundle(a))


# Words in a Cricbuzz match title that mark a league the model covers.
LEAGUE_WORDS = {"ilt": ("international league", "ilt20"), "bbl": ("big bash", "bbl"),
                "ipl": ("indian premier", "ipl"), "sat": ("sa20",), "psl": ("pakistan super", "psl"),
                "cpl": ("caribbean premier", "cpl"), "bpl": ("bangladesh premier", "bpl"),
                "lpl": ("lanka premier", "lpl"), "mlc": ("major league cricket", "mlc"),
                "ntb": ("t20 blast", "vitality blast"), "ssm": ("super smash",)}


def _closest(name, pool):
    """The entry of ``pool`` that ``name`` most likely means, ignoring case; else None."""
    import difflib
    low = {p.lower(): p for p in pool}
    hit = difflib.get_close_matches((name or "").lower(), list(low), n=1, cutoff=0.75)
    return low[hit[0]] if hit else None


def from_cricbuzz(cb: dict, st) -> dict:
    """Turn what Cricbuzz gave into the wizard's answers, in the data's own names. Only
    what could be matched with confidence is returned; the wizard asks for the rest."""
    from .data import normalize_team, normalize_venue
    out = {}
    teams = {t: _closest(normalize_team(t), st.team_league) or _closest(t, st.team_league) for t in cb.get("xi", {})}
    winner = _closest(cb.get("toss_winner"), st.team_league)
    known = [t for t in teams.values() if t]
    if winner and len(known) == 2 and winner in known:
        other = next(t for t in known if t != winner)
        bats = cb.get("toss_choice") == "bat"
        out |= {"batting_first": winner if bats else other, "bowling_first": other if bats else winner,
                "sent_in": not bats}
        xi = {teams[t]: names for t, names in cb["xi"].items() if teams[t]}
        out |= {"xi_a": ", ".join(xi[out["batting_first"]]), "xi_b": ", ".join(xi[out["bowling_first"]])}
        out["league"] = st.team_league.get(out["batting_first"])
    venue = _closest(normalize_venue(cb.get("venue")), st.venue_league)
    if venue:
        out["venue"] = venue
    return out


def cmd_matchday(a):
    """Take the match from Cricbuzz and the odds from the exchange page (asking for
    whatever either cannot give), show the pre-match card, then start the bot."""
    from . import cricbuzz
    from .exchange.bot import match_runner
    from .exchange.browser import BrowserExchange
    bundle = _bundle(a)
    st = bundle.state

    def ask(q, default=""):
        return input(f"{q}{f' [{default}]' if default else ''}: ").strip() or default

    def num(q, default=None):
        while True:
            v = ask(q + ("" if default else " (Enter to skip)"), f"{default:g}" if default else "")
            try:
                return float(v) if v else None
            except ValueError:
                print("  a number, please")

    def pick(q, options):
        """Choose by number from a list, or type a name that is not on it."""
        for i, o in enumerate(options, 1):
            print(f"  {i:>2}  {o}")
        while True:
            v = ask(q + " (number, or type the name)")
            if v.isdigit() and 1 <= int(v) <= len(options):
                return options[int(v) - 1]
            if v and not v.isdigit():
                return v

    # ---- 1. the match, from Cricbuzz ----------------------------------------------
    got = {}
    if not a.no_cricbuzz:
        try:
            words = [w for ws in LEAGUE_WORDS.values() for w in ws]
            # The model is of men's matches: the Women's Big Bash also says "big bash".
            listed = [m for m in cricbuzz.live_matches()
                      if any(w in m[1] for w in words) and "women" not in m[1]]
            print("Matches on Cricbuzz now in leagues the model covers:" if listed else
                  "Cricbuzz lists no match in a league the model covers right now.")
            for i, (_, title) in enumerate(listed, 1):
                print(f"  {i:>2}  {title}")
            v = ask("Match number, or paste a Cricbuzz match link (Enter to type everything by hand)")
            mid = listed[int(v) - 1][0] if v.isdigit() and 1 <= int(v) <= len(listed) else cricbuzz.match_id_of(v)
            if mid:
                cb = cricbuzz.match(mid)
                got = from_cricbuzz(cb, st)
                print(f"  Cricbuzz: toss {cb['toss_winner'] or 'not yet'}"
                      + (f", chose to {cb['toss_choice']}" if cb["toss_winner"] else "")
                      + f"; ground {cb['venue'] or 'not found'}; XIs "
                      + (", ".join(f"{t} {len(x)}" for t, x in cb["xi"].items()) or "not announced yet"))
                if "batting_first" not in got:
                    print("  Teams and toss could not be taken from it yet (they appear after the toss); "
                          "answer below.")
        except Exception as e:  # noqa: BLE001 - their page changed or there is no connection
            print(f"  Could not read Cricbuzz ({type(e).__name__}: {e}); answer below instead.")

    if "batting_first" in got:
        a.league, a.sent_in = got["league"], got["sent_in"]
        a.batting_first, a.bowling_first = got["batting_first"], got["bowling_first"]
        a.xi_a, a.xi_b = got["xi_a"], got["xi_b"]
        print(f"  Batting first: {a.batting_first}. Bowling first: {a.bowling_first}. League: {a.league}.")
    else:
        leagues = sorted(set(st.team_league.values()))
        a.league = ask(f"League ({', '.join(leagues)})").lower() or None
        teams = sorted(t for t, l in st.team_league.items() if l == a.league) or sorted(st.team_league)
        a.batting_first = pick("Team batting FIRST", teams)
        a.bowling_first = pick("Team bowling first", [t for t in teams if t != a.batting_first])
        a.sent_in = ask(f"Did {a.batting_first} win the toss? y/n", "y").lower().startswith("n")
        print("Announced XIs, comma-separated on one line (Enter to use each side's last XI):")
        a.xi_a, a.xi_b = ask(f"  {a.batting_first}"), ask(f"  {a.bowling_first}")
    a.venue = got.get("venue") or pick("Ground", sorted(v for v, l in st.venue_league.items() if l == a.league))
    if "venue" in got:
        print(f"  Ground: {a.venue}.")

    # ---- 2. the odds and the runs line, from the exchange page ---------------------
    ex, odds, line = None, [None, None], None
    if not a.no_browser:
        ex = BrowserExchange(_site(a.site), headless=False).start()
        input("\nA browser window has opened. Log in (or click Demo login), open this match's page, "
              "then press Enter here.\nKeep that window open and visible: the scoreboard does not load "
              "in a hidden browser.")
        try:
            snap = ex.read()
            ia, ib = match_runner(snap.names, a.batting_first), match_runner(snap.names, a.bowling_first)
            if None in (ia, ib) or ia == ib:
                print(f"  The page shows {snap.names}, not these two sides; type the odds below.")
            else:
                odds = [(snap.back[i] + snap.lay[i]) / 2 if snap.back[i] and snap.lay[i] else None for i in (ia, ib)]
            line = ex.runs_line()
        except Exception as e:  # noqa: BLE001
            print(f"  Could not read the page ({type(e).__name__}); type the odds below.")
    print("Read from the page; press Enter to accept each, or type the right number." if any(odds) or line
          else "From the exchange page:")
    a.odds_a = num(f"  Odds for {a.batting_first}", odds[0])
    a.odds_b = num(f"  Odds for {a.bowling_first}", odds[1])
    a.par = num("  First-innings runs line (a pre-match figure: skip it once the match has started)", line)
    _card(a, bundle)

    # ---- 2b. Claude's labels for today (optional; logged, never traded on) ------------
    from . import scout
    ai_tags = []
    if not scout.settings()[0]:
        print("Claude labels: off (no key; menu option 7 adds one).")
    else:
        import datetime
        print(f"Asking Claude ({scout.settings()[1]}) for today's conditions; up to 3 minutes ...")
        try:
            ai_tags, note = scout.labels(a.batting_first, a.bowling_first, a.venue, a.league, a.sent_in,
                                         a.xi_a, a.xi_b, datetime.date.today().isoformat())
            print(f"  {note}\n  Claude labels: {', '.join(ai_tags) or 'none'}  (logged only; the bot does not act on them)")
        except Exception as e:  # noqa: BLE001 - no package, bad key, no connection: the match goes on
            print(f"  Claude labels skipped ({type(e).__name__}: {str(e)[:200]}).")

    # ---- 3. the bot -----------------------------------------------------------------
    mode = ask("Start the bot? paper (log only), advise (you click), execute (bot clicks), n (no)", "paper").lower()
    if mode == "execute":
        print("EXECUTE places bets on whatever account the browser is logged into.")
        if input("Type PLACE BETS to go on: ").strip() != "PLACE BETS":
            print("Not confirmed.")
            mode = "n"
    if mode not in ("paper", "advise", "execute"):
        if ex is not None:
            ex.close()
        return
    argv = ["bot", "--site", a.site, "--mode", mode, "--record", a.record,
            "--batting-first", a.batting_first, "--bowling-first", a.bowling_first, "--venue", a.venue]
    for flag, v in (("--league", a.league), ("--par", a.par), ("--xi-a", a.xi_a), ("--xi-b", a.xi_b),
                    ("--model", a.model), ("--ai-tags", ",".join(ai_tags))):
        if v:
            argv += [flag, str(v)]
    argv += ["--sent-in"] * a.sent_in + ["--yes-place-bets"] * (mode == "execute")
    args = build_parser().parse_args(argv)
    args.ex = ex                    # the bot carries on in the window that is already open
    args.fn(args)


def cmd_practice(a):
    import tempfile
    import time
    from . import data
    from .exchange import mock
    matches, balls = data.load(a.data)
    d = mock.build_ticks(_bundle(a), matches, balls, a.match_id)
    site = mock.write_site(d, a.dir or tempfile.mkdtemp(prefix="practice-"), ms=a.ms)
    srv = mock.serve(site, a.port)
    mock.practice_site(a.port).save(a.site_out)
    print(f"Practice exchange: http://127.0.0.1:{a.port}/index.html  ({d['title']})")
    print(f"Site file for the bot: {a.site_out}")
    # --prior model: practice prices are the model's own plus noise, so a bot anchored to
    # them rarely trades. --fill-delay 0: the replay is far faster than a real match.
    print(f"Try: ipl bot --site {a.site_out} --mode paper --prior model --fill-delay 0 "
          f"--batting-first \"{d['batting_first']}\" "
          f"--bowling-first \"{d['bowling_first']}\" --venue \"{d['venue']}\"")
    print("The page restarts the match each time it is reloaded. Ctrl+C to stop the server.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.shutdown()


def cmd_dashboard(a):
    import getpass
    from .dashboard.auth import MIN_LENGTH, PasswordStore
    from .dashboard.server import make_server
    store = PasswordStore(a.password_file)
    if a.set_password or not store.is_set:
        if not store.is_set:
            print("No dashboard password yet. Choose one now.")
        while True:
            p1 = getpass.getpass(f"New password (at least {MIN_LENGTH} characters): ")
            if p1 == getpass.getpass("Again: "):
                try:
                    store.set(p1)
                    break
                except ValueError as e:
                    print(e)
            else:
                print("They did not match.")
        print(f"Saved (hashed) to {store.path}")
        if a.set_password:
            return
    if a.host not in ("127.0.0.1", "localhost", "::1") and not a.cert:
        print("WARNING: other devices on your network can reach this page and it is plain HTTP, "
              "so the password and signals cross the network unencrypted. Use --cert/--key "
              "for HTTPS, or only do this on a network you trust.")
    srv = make_server(a.signals, a.host, a.port, store, a.cert, a.key)
    scheme = "https" if a.cert else "http"
    shown = "127.0.0.1" if a.host in ("0.0.0.0", "::") else a.host
    print(f"Dashboard: {scheme}://{shown}:{a.port}  (reading {a.signals}). Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


def cmd_claude_key(a):
    """Save the Claude API key and model the match-day wizard uses, after checking both."""
    import getpass
    from . import scout
    try:
        import anthropic
    except ImportError:
        raise SystemExit("the anthropic package is not installed: run  .venv\\Scripts\\python -m pip install anthropic")
    old_key, old_model = scout.settings()
    key = getpass.getpass("Claude API key (from platform.claude.com; typing is hidden"
                          + (", Enter keeps the saved one" if old_key else "") + "): ").strip() or old_key
    if not key:
        raise SystemExit("no key given")
    model = input(f"Model [{old_model}]: ").strip() or old_model
    try:
        anthropic.Anthropic(api_key=key).models.retrieve(model)
    except anthropic.AuthenticationError:
        raise SystemExit("That key was refused. Nothing saved.")
    except anthropic.NotFoundError:
        raise SystemExit(f"No model named {model!r} on this account. Nothing saved.")
    except anthropic.APIStatusError as e:
        raise SystemExit(f"Claude answered {e.status_code}: {e.message}. Nothing saved.")
    except anthropic.APIConnectionError:
        raise SystemExit("Could not reach Claude: check the internet connection. Nothing saved.")
    print(f"Key and model work. Saved to {scout.save(key, model)} (this PC only; not part of the folder).")


def cmd_forward(a):
    from pathlib import Path
    from . import forward
    from .models import Bundle
    try:
        bundle = Bundle.load(a.model)
    except FileNotFoundError:
        bundle = None
    import pandas as pd
    from .data import DEFAULT_DATA_DIR, normalize_team
    res = pd.read_csv(Path(a.data or DEFAULT_DATA_DIR) / "matches.csv",
                      usecols=["date", "team1", "team2", "winner"], parse_dates=["date"])
    for col in ("team1", "team2", "winner"):
        res[col] = res[col].map(normalize_team)
    try:
        r = forward.report(a.signals, bundle, a.entry_edge, results=res)
    except FileNotFoundError:
        raise SystemExit(f"no signals file at {a.signals} - it is written by `ipl bot`")
    text = forward.to_markdown(r)
    print(text)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")


def cmd_demo(a):
    from .exchange.demo import run_demo
    res = run_demo(a.leagues, a.matches, a.ms, a.mode, a.port, a.signals, a.ledger,
                   headless=a.headless)
    total = sum(r.get("pnl", 0) for r in res)
    print(f"\nDone: {len(res)} matches, result {total:+,.2f} (simulated prices).")


def cmd_predict_match(a):
    b = _bundle(a)
    r = b.prematch_prob(a.team1, a.team2, a.venue, a.toss_winner, a.toss_decision)
    _print({"team1": a.team1, "team2": a.team2, "p_team1": r["p_team1"], "p_team2": r["p_team2"],
            "fair_odds_team1": O.fair_odds(r["p_team1"]), "fair_odds_team2": O.fair_odds(r["p_team2"]),
            "par_first_innings": r["par"], "model_trained_through": b.trained_through})


def _live_prob(b, a) -> dict:
    """P(batting side wins) for a live state, plus the context used."""
    first, second = (a.batting, a.bowling) if a.innings == 1 else (a.bowling, a.batting)
    toss_w, toss_d = (a.toss_winner, a.toss_decision) if a.toss_winner else (first, "bat")
    pm = b.prematch_prob(a.batting, a.bowling, a.venue, toss_w, toss_d)
    balls = _overs_to_balls(a.overs)
    p = b.inplay_prob(a.innings, a.score, a.wickets, balls, pm["p_team1"], pm["par"], a.target,
                      pm["league"])
    out = {"batting": a.batting, "bowling": a.bowling, "p_batting_wins": p, "p_bowling_wins": 1 - p,
           "fair_odds_batting": O.fair_odds(min(max(p, 1e-4), 1 - 1e-4)),
           "fair_odds_bowling": O.fair_odds(min(max(1 - p, 1e-4), 1 - 1e-4)),
           "prematch_p_batting": pm["p_team1"], "par_first_innings": pm["par"]}
    if a.innings == 1:
        tot = b.innings_total(a.score, a.wickets, balls, pm["p_team1"], pm["par"], a.line)
        out |= {"expected_total": tot["expected_total"], "total_sd": tot["sd"]}
        if a.line is not None:
            out |= {"line": a.line, "p_over": tot["p_over"], "p_under": 1 - tot["p_over"]}
    return out


def cmd_predict_live(a):
    _print(_live_prob(_bundle(a), a))


def cmd_advise(a):
    from .trader import TraderConfig, advise
    if a.prob is not None:
        p = a.prob
    else:
        need = [a.batting, a.bowling, a.venue, a.innings, a.score, a.wickets, a.overs]
        if any(v is None for v in need):
            raise SystemExit("give --prob, or the live state: --batting --bowling --venue "
                             "--innings --score --wickets --overs [--target]")
        p = _live_prob(_bundle(a), a)["p_batting_wins"]
    cfg = TraderConfig(commission=a.commission, entry_edge=a.entry_edge, exit_edge=a.exit_edge,
                       stop_loss=a.stop_loss)
    pos = _parse_position(a.position)
    risk = sum(b.liability for b in pos.bets[:1])
    _print(advise(p, a.back, a.lay, a.bankroll, cfg, pos, risk))


def cmd_hedge(a):
    pos = _parse_position(a.position)
    if not pos.bets:
        raise SystemExit("give --position, e.g. 'back@2.5x100'")
    before = pos.exposure()
    h = pos.hedge(a.back, a.lay)
    out = {"profit_if_a_wins_before": before[0], "profit_if_a_loses_before": before[1]}
    if h is None:
        out["hedge"] = "already flat"
    else:
        pos.add(h)
        after = pos.exposure()
        net = pos.locked(a.back, a.lay, a.commission)
        out |= {"hedge_side": h.side, "hedge_odds": h.odds, "hedge_stake": h.stake,
                "hedge_liability": h.liability, "profit_either_way_before_commission": after[0],
                "profit_either_way_after_commission": net,
                "result": "GREEN on both outcomes" if net > 0 else "RED on both outcomes - this locks in a loss"}
    _print(out)


def cmd_arb(a):
    quotes = {}
    for q in a.quote:
        name, prices = q.split(":")
        pa, pb = prices.split(",")
        quotes[name] = (float(pa), float(pb))
    _print(O.scan_arbitrage(quotes, a.stake))


def cmd_odds(a):
    from . import oddsfeed
    events = oddsfeed.fetch(a.api_key, regions=a.regions)
    for e in oddsfeed.summarize(events, a.stake):
        _print(e)


# ---- parser ---------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ipl", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    def live_args(sp, required=True):
        sp.add_argument("--batting", required=required, help="side batting now")
        sp.add_argument("--bowling", required=required)
        sp.add_argument("--venue", required=required)
        sp.add_argument("--innings", type=int, choices=(1, 2), required=required)
        sp.add_argument("--score", type=float, required=required)
        sp.add_argument("--wickets", type=int, required=required)
        sp.add_argument("--overs", required=required, help="overs bowled, e.g. 12.3")
        sp.add_argument("--target", type=float, help="runs needed to win (innings 2)")
        sp.add_argument("--line", type=float, help="innings-runs line to price (innings 1)")
        sp.add_argument("--toss-winner")
        sp.add_argument("--toss-decision", choices=("bat", "field"))
        sp.add_argument("--model")

    def trade_args(sp):
        sp.add_argument("--commission", type=float, default=0.05)
        sp.add_argument("--entry-edge", type=float, default=0.04)
        sp.add_argument("--exit-edge", type=float, default=0.01)
        sp.add_argument("--stop-loss", type=float, default=0.5)
        sp.add_argument("--bankroll", type=float, default=100_000.0)

    sp = add("ingest", cmd_ingest, "build data tables from Cricsheet match JSON files "
                                   "(a folder of files, or a folder of league folders)")
    sp.add_argument("json_dir"); sp.add_argument("--out", default="data")
    sp.add_argument("--league", default="ipl", help="league code when json_dir is a single league")

    sp = add("refresh", cmd_refresh, "download the latest matches from Cricsheet, rebuild data/, retrain")
    sp.add_argument("--dir", default="leagues", help="where the downloaded match files are kept")
    sp.add_argument("--data"); sp.add_argument("--model")

    sp = add("train", cmd_train, "train on all data and save the model bundle")
    sp.add_argument("--data"); sp.add_argument("--model")

    sp = add("evaluate", cmd_evaluate, "walk-forward evaluation, writes reports/")
    sp.add_argument("--data"); sp.add_argument("--out")

    sp = add("backtest", cmd_backtest, "backtest the trading rule (real odds CSV or simulated)")
    sp.add_argument("--data"); sp.add_argument("--odds-csv"); sp.add_argument("--trades-out")
    sp.add_argument("--seasons", type=int, nargs="*"); sp.add_argument("--hold", action="store_true",
                                                                      help="no hedging; hold to result")
    trade_args(sp)

    sp = add("swings", cmd_swings, "how often matches turn around, and what backing both underdogs earns")
    sp.add_argument("--data"); sp.add_argument("--seasons", type=int, nargs="*")
    sp.add_argument("--thresholds", type=float, nargs="*", default=[2.5, 3.0, 4.0, 6.0])

    sp = add("replay", cmd_replay, "run a past match through the live paper-trading engine")
    sp.add_argument("match_id"); sp.add_argument("--data"); sp.add_argument("--model")
    sp.add_argument("--ledger", help="append the paper ledger to this file")

    sp = add("calibrate", cmd_calibrate, "click through your exchange page once to record where things are")
    sp.add_argument("--url", help="exchange page to open (you can navigate after)")
    sp.add_argument("--out", default="site.json"); sp.add_argument("--name", default="exchange")
    sp.add_argument("--update", action="store_true", help="start from an existing --out file")
    sp.add_argument("--read-only", action="store_true", help="skip the bet slip (advise/paper only)")

    sp = add("bot", cmd_bot, "run the in-play trader on an exchange page in the browser")
    sp.add_argument("--site", default="site.json")
    sp.add_argument("--mode", choices=("advise", "paper", "execute"), default="advise")
    sp.add_argument("--batting-first", required=True); sp.add_argument("--bowling-first", required=True)
    sp.add_argument("--venue", required=True); sp.add_argument("--league", help="e.g. ipl, bbl, psl")
    sp.add_argument("--alias", help="page name=team name pairs, e.g. 'MI=Mumbai Indians,CSK=Chennai Super Kings'")
    sp.add_argument("--sent-in", action="store_true",
                    help="the side batting first lost the toss and was put in")
    sp.add_argument("--par", type=float, help="expected first-innings total today, e.g. the "
                    "market's innings-runs line (default: this venue's history)")
    sp.add_argument("--fill-delay", type=float, default=5.0,
                    help="paper mode: seconds the exchange holds an in-play bet before matching it "
                    "(shown on the market page); the bet is booked at the price after that wait")
    sp.add_argument("--prior", choices=("market", "model"), default="market",
                    help="market: start from the price on the page; model: the model's own team ratings")
    sp.add_argument("--min-clear", type=float, default=0.0,
                    help="trade only matches the model's own pre-match rating calls clearly: one side "
                    "at least 50%% + this, e.g. 0.10 for 60/40 (research/INFO_EDGE.md: pays only if the "
                    "market prices the teams, XIs, toss and ground worse than the model)")
    sp.add_argument("--bankroll", type=float, default=10_000.0)
    sp.add_argument("--max-risk", type=float, default=100.0, help="money at risk per new position")
    sp.add_argument("--daily-loss-limit", type=float, default=300.0)
    sp.add_argument("--commission", type=float, default=0.02)
    sp.add_argument("--entry-edge", type=float, default=0.04)
    sp.add_argument("--ledger", default="ledger.jsonl"); sp.add_argument("--model")
    sp.add_argument("--record", help="also save every score and price reading to this CSV")
    sp.add_argument("--signals", default="signals.jsonl", help="every signal, for `ipl dashboard`")
    sp.add_argument("--xi-a", help="today's XI of the side batting first, comma-separated "
                    "(default: its last-known XI); it changes the model's own rating only")
    sp.add_argument("--xi-b", help="today's XI of the side bowling first")
    sp.add_argument("--ai-tags", help="Claude's toss-time labels, comma-separated; logged for `ipl forward` only")
    sp.add_argument("--headless", action="store_true"); sp.add_argument("--no-wait", action="store_true")
    sp.add_argument("--yes-place-bets", action="store_true", help="required for execute mode")

    sp = add("prematch", cmd_prematch, "pre-match card: the model's rating against the market's, with labels")
    sp.add_argument("--batting-first", required=True); sp.add_argument("--bowling-first", required=True)
    sp.add_argument("--venue", required=True); sp.add_argument("--league"); sp.add_argument("--model")
    sp.add_argument("--sent-in", action="store_true", help="the side batting first lost the toss")
    sp.add_argument("--par", type=float, help="the market's first-innings runs line today")
    sp.add_argument("--odds-a", type=float, help="price of the side batting first at the toss")
    sp.add_argument("--odds-b", type=float, help="price of the side bowling first")
    sp.add_argument("--xi-a", help="announced XI of the side batting first, comma-separated")
    sp.add_argument("--xi-b")

    sp = add("matchday", cmd_matchday, "ask for the match, show the pre-match card, start the bot")
    sp.add_argument("--site", default="probet247.json"); sp.add_argument("--record", default="ticks.csv")
    sp.add_argument("--model")
    sp.add_argument("--no-cricbuzz", action="store_true", help="type the teams, toss and XIs by hand")
    sp.add_argument("--no-browser", action="store_true", help="type the odds by hand; card only, no bot")

    sp = add("practice", cmd_practice, "serve a practice exchange that replays a past match")
    sp.add_argument("match_id", nargs="?", default="ipl-1535465")
    sp.add_argument("--port", type=int, default=8777); sp.add_argument("--ms", type=int, default=1500,
                                                                        help="milliseconds per ball")
    sp.add_argument("--site-out", default="practice_site.json"); sp.add_argument("--dir")
    sp.add_argument("--data"); sp.add_argument("--model")

    sp = add("dashboard", cmd_dashboard, "password-protected live dashboard of every signal")
    sp.add_argument("--signals", default="signals.jsonl")
    sp.add_argument("--host", default="127.0.0.1",
                    help="0.0.0.0 to open it from your phone on the same Wi-Fi")
    sp.add_argument("--port", type=int, default=8800)
    sp.add_argument("--set-password", action="store_true", help="set or change the password and exit")
    sp.add_argument("--password-file", help="where the hashed password is kept")
    sp.add_argument("--cert", help="TLS certificate file, to serve over HTTPS")
    sp.add_argument("--key", help="TLS private key file")

    from . import auto
    sp = add("auto", auto.run_season, "unattended: wait for every match of a league and run each in paper mode")
    sp.add_argument("--league", default="bbl", choices=sorted(auto.SERIES_WORDS))
    sp.add_argument("--series", help="Cricbuzz series as id/slug, if it is not found by the league's name")
    sp.add_argument("--site", default="probet247.json")
    sp = add("automatch", auto.run_match, "unattended: one match by its Cricbuzz id (started by `ipl auto`)")
    sp.add_argument("match_id"); sp.add_argument("--start", type=float, help="start time, epoch seconds")
    sp.add_argument("--site", default="probet247.json"); sp.add_argument("--record", default="ticks.csv")
    sp.add_argument("--reviews", default="reviews"); sp.add_argument("--model")

    add("claude-key", cmd_claude_key, "save the Claude API key and model for the wizard's toss-time labels")

    sp = add("forward", cmd_forward, "forward-test report: model against the market on the matches the bot logged")
    sp.add_argument("--signals", default="signals.jsonl"); sp.add_argument("--model")
    sp.add_argument("--data", help="match data, for results the bot did not see")
    sp.add_argument("--entry-edge", type=float, default=0.04); sp.add_argument("--out")

    sp = add("demo", cmd_demo, "replay recent matches on the practice exchange with the bot trading them")
    sp.add_argument("--leagues", nargs="+", default=["ipl", "bbl"])
    sp.add_argument("--matches", type=int, default=6)
    sp.add_argument("--ms", type=int, default=1200, help="milliseconds per ball")
    sp.add_argument("--mode", choices=("advise", "paper", "execute"), default="execute")
    sp.add_argument("--port", type=int, default=8777)
    sp.add_argument("--signals", default="signals.jsonl"); sp.add_argument("--ledger", default="ledger.jsonl")
    sp.add_argument("--headless", action="store_true", help="no visible browser window")

    sp = add("predict-match", cmd_predict_match, "pre-match win probability")
    sp.add_argument("--team1", required=True); sp.add_argument("--team2", required=True)
    sp.add_argument("--venue", required=True); sp.add_argument("--toss-winner")
    sp.add_argument("--toss-decision", choices=("bat", "field")); sp.add_argument("--model")

    sp = add("predict-live", cmd_predict_live, "in-play win probability and innings total")
    live_args(sp)

    sp = add("advise", cmd_advise, "trade advice: enter, hold or hedge, with stakes")
    live_args(sp, required=False)
    sp.add_argument("--prob", type=float, help="skip the model: your own P(team A wins)")
    sp.add_argument("--back", type=float, required=True, help="price available to back team A")
    sp.add_argument("--lay", type=float, required=True, help="price available to lay team A")
    sp.add_argument("--position", help="open bets on A, e.g. 'back@2.5x100,lay@2.1x40'")
    trade_args(sp)

    sp = add("hedge", cmd_hedge, "stake that equalises profit on both outcomes")
    sp.add_argument("--position", required=True); sp.add_argument("--back", type=float, required=True)
    sp.add_argument("--lay", type=float, required=True); sp.add_argument("--commission", type=float, default=0.05)

    sp = add("arb", cmd_arb, "check bookmaker quotes for an arbitrage")
    sp.add_argument("quote", nargs="+", help="book:oddsA,oddsB  e.g. bet365:1.95,1.95")
    sp.add_argument("--stake", type=float, default=1000.0)

    sp = add("odds", cmd_odds, "fetch live IPL odds from The Odds API and scan for arbitrage")
    sp.add_argument("--api-key", required=True); sp.add_argument("--regions", default="uk,eu,au")
    sp.add_argument("--stake", type=float, default=1000.0)
    return p


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):     # a character the console cannot show must not stop a run
        sys.stdout.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    args.fn(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
