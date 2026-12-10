"""Unattended match days: `ipl auto` waits for each match of a league and starts
`ipl automatch` for it in a window of its own, so overlapping matches run side by side.

For one match, `automatch` waits for the toss on Cricbuzz, opens the exchange in a
visible browser (demo login if nobody is logged in), prints the pre-match card, asks
Claude for today's labels and a preview, runs the bot in paper mode to the result, then
asks Claude for a review of how the model and the market did. Card, preview and review
are written to `reviews/`. Claude is called before and after the match, never during it,
and nothing it writes reaches the trading rule or the model's training.
"""
from __future__ import annotations

import datetime
import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import cricbuzz

EARLY = 40 * 60            # start a match's window this long before its start time
TOSS_GRACE = 60 * 60       # no toss this long after the start time: abandoned, give up
REJOIN = 150 * 60          # `ipl auto` started mid-match still joins it this long after the start
LOCK_PORT = 48620          # held while `ipl auto` runs, so a second copy exits
LIST_URL = "https://www.probet247.net/exchange_sports/cricket"
SERIES_WORDS = {"bbl": "big-bash", "ilt": "international-league", "ipl": "indian-premier", "sat": "sa20",
                "psl": "pakistan-super", "cpl": "caribbean-premier", "bpl": "bangladesh-premier",
                "lpl": "lanka-premier", "mlc": "major-league-cricket", "ssm": "super-smash", "ntb": "t20-blast"}
_MATCH = re.compile(r'\{"matchId":(\d+),"seriesId":(\d+),.*?"venueInfo"', re.S)


def parse_schedule(page: str, series_id: str) -> list[dict]:
    """A Cricbuzz series' matches page -> [{id, start (epoch seconds), desc, teams}], in order."""
    out = {}
    for m in _MATCH.finditer(page.replace('\\"', '"')):
        if m.group(2) != str(series_id) or m.group(1) in out:
            continue
        t = m.group(0)
        start = re.search(r'"startDate":"?(\d+)', t)
        if start:
            out[m.group(1)] = {"id": m.group(1), "start": int(start.group(1)) / 1000,
                               "desc": (re.search(r'"matchDesc":"([^"]+)', t) or [0, ""])[1],
                               "teams": re.findall(r'"teamName":"([^"]+)', t)[:2]}
    return sorted(out.values(), key=lambda x: x["start"])


def find_series(league: str) -> str | None:
    """'12731/big-bash-league-2026-27' for the league's men's series now on Cricbuzz."""
    page = cricbuzz._get("/cricket-match/live-scores")
    for sid, slug in re.findall(r"/cricket-series/(\d+)/([a-z0-9-]+)", page):
        if SERIES_WORDS[league] in slug and "women" not in slug:
            return f"{sid}/{slug}"
    return None


def schedule(series: str) -> list[dict]:
    return parse_schedule(cricbuzz._get(f"/cricket-series/{series}/matches"), series.split("/")[0])


def open_match(ex, team: str, other: str) -> None:
    """On the exchange's cricket list: log in to the demo if nobody is logged in, then open
    the match between ``team`` and ``other`` (a side can have a later match listed too)."""
    pg = ex.page
    pg.goto(LIST_URL, timeout=60000)
    pg.wait_for_timeout(6000)
    login = pg.locator("button:visible", has_text=re.compile(r"^\s*Login\s*$"))
    if login.count():
        login.first.click(timeout=5000)
        pg.locator("button:visible", has_text=re.compile("demo login", re.I)).first.click(timeout=5000)
        pg.wait_for_timeout(5000)
        pg.goto(LIST_URL, timeout=60000)
        pg.wait_for_timeout(6000)
    pg.locator("tr:visible", has_text=team).filter(has_text=other).first.click(timeout=10000)
    pg.wait_for_timeout(8000)


def match_summary(signals: str | Path, match: str, since: float) -> str:
    """What the bot logged for one match, cut down to what a review needs: the two ratings
    every three overs, every trade, and the result."""
    rows = []
    for line in Path(signals).read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("match") == match and r.get("t", 0) >= since:
            rows.append(r)
    out, seen = [], set()
    for r in rows:
        if r.get("action") in ("enter", "exit") or r.get("event") in ("finished", "stopped"):
            out.append({k: r[k] for k in ("event", "action", "reason", "side", "odds", "stake", "locked", "innings",
                                          "runs", "wickets", "balls", "p_model", "p_market", "a_won", "trades",
                                          "pnl", "why") if k in r})
        elif r.get("p_model") is not None and r.get("p_market") is not None:
            key = (r.get("innings"), (r.get("balls") or 0) // 18)
            if key not in seen:
                seen.add(key)
                out.append({k: r.get(k) for k in ("innings", "runs", "wickets", "balls", "target", "p_model", "p_market")})
    first = rows[0] if rows else {}
    head = {k: first.get(k) for k in ("team_a", "team_b", "league", "par", "par_venue", "prior", "prior_model", "ai_tags")}
    return json.dumps(head) + "\n" + "\n".join(json.dumps(o) for o in out)


def run_match(a) -> None:
    """`ipl automatch <cricbuzz id>`: one match, start to finish, with nobody at the PC."""
    from . import prematch, scout
    from .cli import _bundle, _site, build_parser, from_cricbuzz
    from .exchange.browser import BrowserExchange
    bundle = _bundle(a)
    start = a.start or time.time()
    # ---- the toss ------------------------------------------------------------------
    got: dict = {}
    while "batting_first" not in got:
        try:
            got = from_cricbuzz(cricbuzz.match(a.match_id), bundle.state)
        except Exception as e:  # noqa: BLE001 - no connection for a moment
            print(f"  Cricbuzz not readable ({type(e).__name__}); trying again.")
        if "batting_first" not in got:
            if time.time() > start + TOSS_GRACE:
                print("No toss on Cricbuzz an hour after the start time: abandoned or delayed. Giving up.")
                return
            print(f"{datetime.datetime.now():%H:%M} waiting for the toss ...")
            time.sleep(60)
    A, B, venue = got["batting_first"], got["bowling_first"], got.get("venue") or "unknown"
    name = f"{datetime.date.today():%Y-%m-%d} {A} v {B}"
    notes = Path(a.reviews) / f"{name}.md"
    notes.parent.mkdir(parents=True, exist_ok=True)

    def write(title, text):
        with open(notes, "a", encoding="utf-8") as fh:
            fh.write(f"## {title}\n\n{text}\n\n")
        print(f"\n{title}\n{text}\n")

    key = scout.settings()[0]
    ai_tags, began, first = [], time.time(), True
    for attempt in range(1, 4):                 # a page that breaks mid-match is opened again
        ex = BrowserExchange(_site(a.site), headless=False).start()
        try:
            open_match(ex, A, B)
            if first:
                first = False
                odds, line = [None, None], None
                if time.time() < start:         # after the start these are in-play figures, not pre-match
                    from .exchange.bot import match_runner
                    snap = ex.read()
                    ia, ib = match_runner(snap.names, A), match_runner(snap.names, B)
                    if None not in (ia, ib) and ia != ib:
                        odds = [(snap.back[i] + snap.lay[i]) / 2 if snap.back[i] and snap.lay[i] else None for i in (ia, ib)]
                    line = ex.runs_line()
                a.par = line
                card = prematch.card(bundle, A, B, venue, got["league"], got["sent_in"], line, odds[0], odds[1],
                                     prematch.split_names(got["xi_a"]), prematch.split_names(got["xi_b"]))
                write("Pre-match card", prematch.to_text(card))
                if key:
                    try:
                        ai_tags, note = scout.labels(A, B, venue, got["league"], got["sent_in"], got["xi_a"],
                                                     got["xi_b"], datetime.date.today().isoformat())
                        write("Claude's preview", f"{note}\n\nLabels: {', '.join(ai_tags) or 'none'}")
                    except Exception as e:  # noqa: BLE001
                        print(f"Claude preview skipped ({type(e).__name__}: {str(e)[:200]}).")
            argv = ["bot", "--site", a.site, "--mode", "paper", "--record", a.record, "--no-wait",
                    "--batting-first", A, "--bowling-first", B, "--venue", venue]
            for flag, v in (("--league", got["league"]), ("--par", a.par), ("--xi-a", got["xi_a"]),
                            ("--xi-b", got["xi_b"]), ("--model", a.model), ("--ai-tags", ",".join(ai_tags))):
                if v:
                    argv += [flag, str(v)]
            args = build_parser().parse_args(argv + ["--sent-in"] * got["sent_in"])
            args.ex = ex
            args.fn(args)                       # returns at the result, or when stopped
            break
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            ex.close()
            print(f"Attempt {attempt} failed ({type(e).__name__}: {str(e)[:200]}).")
            if attempt == 3 or time.time() > start + 4 * 3600:
                print("Giving up on this match.")
                break
            time.sleep(30)
    # ---- the review ----------------------------------------------------------------
    if key and Path("signals.jsonl").exists():
        try:
            write("Claude's review", scout.review(match_summary("signals.jsonl", f"{A} v {B}", began)))
        except Exception as e:  # noqa: BLE001
            print(f"Claude review skipped ({type(e).__name__}: {str(e)[:200]}).")
    print(f"Notes for this match: {notes}")


def run_season(a) -> None:
    """`ipl auto`: stay running; update the data each day; start every match's window."""
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        print("T20 Trader auto is already running on this PC.")
        return
    if sys.platform == "win32":                 # a sleeping PC misses the match
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    exe = [sys.executable, "-m", "iplquant.cli"]
    launched, fixtures, fetched, refreshed = set(), [], 0.0, None
    print(f"T20 Trader auto: every {a.league.upper()} match, paper mode. Leave this window open. Ctrl+C stops it.")
    while True:
        now = time.time()
        try:
            if now - fetched > 6 * 3600 or not fixtures:
                series = a.series or find_series(a.league)
                if series:
                    fixtures, fetched = schedule(series), now
                    nxt = next((f for f in fixtures if f["start"] > now), None)
                    print(f"{datetime.datetime.now():%d %b %H:%M} {len(fixtures)} matches on the list. Next: "
                          + (f"{' v '.join(nxt['teams'])}, {datetime.datetime.fromtimestamp(nxt['start']):%a %d %b %H:%M}"
                             if nxt else "none left"))
                else:
                    print(f"No {a.league.upper()} series on Cricbuzz's live page yet; looking again in a minute.")
            soon = [f for f in fixtures if f["start"] - EARLY <= now <= f["start"] + REJOIN]
            today = datetime.date.today()
            if refreshed != today and not soon and not any(0 < f["start"] - now < 3600 for f in fixtures):
                refreshed = today
                print("Updating results and retraining ...")
                subprocess.run(exe + ["refresh"], check=False)
            for f in soon:
                if f["id"] not in launched:
                    launched.add(f["id"])
                    print(f"{datetime.datetime.now():%H:%M} starting {' v '.join(f['teams'])} ({f['desc']})")
                    subprocess.Popen(exe + ["automatch", f["id"], "--start", str(f["start"]), "--site", a.site],
                                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001 - no internet for a while must not end the season
            print(f"  {type(e).__name__}: {str(e)[:200]}; carrying on.")
        time.sleep(60)
