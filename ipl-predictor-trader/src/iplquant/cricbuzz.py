"""Read a match's teams, ground, toss and announced XIs from Cricbuzz's public pages.

Two ordinary page fetches per match, made when you ask for a card; nothing is polled.
Cricbuzz has no public interface, so this reads the pages a browser would and will need
fixing when they change their layout: every field that cannot be found comes back empty
and the wizard asks for it by hand instead.
"""
from __future__ import annotations

import html
import re
import urllib.request

BASE = "https://www.cricbuzz.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
_TAG = re.compile(r"<[^>]+>")
_ROW = re.compile(r'<div class="font-bold">([^<]{1,30})</div><div>(.*?)</div></div>', re.S)
_TOSS = re.compile(r"(.+?) won the toss and (?:opt|chose|elect)\w* to (bat|bowl|field)", re.I)
# Up to the first "]": once play starts the page lists substitutes and the bench after the XI.
_XI = re.compile(r'"players":\{"playing XI":\[([^\]]*)\]')
_LINK = re.compile(r'href="/live-cricket-scores/(\d+)/([a-z0-9-]+)')


def _get(path: str) -> str:
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def parse_live(page: str) -> list[tuple[str, str]]:
    """(match id, title) for every match on the live-scores page, e.g.
    ('175350', 'dcp vs mie 16th match international league t20 2026')."""
    best: dict = {}
    for mid, slug in _LINK.findall(page):
        if len(slug) > len(best.get(mid, "")):
            best[mid] = slug
    return [(mid, slug.replace("-", " ")) for mid, slug in best.items()]


def parse_facts(page: str) -> dict:
    """Match-facts page -> {series, venue, toss_winner, toss_choice ('bat' or 'field')}."""
    rows = {k.strip(): html.unescape(_TAG.sub("", v)).strip() for k, v in _ROW.findall(page)}
    out = {"series": rows.get("Match", "").split("•")[-1].strip() or None,
           "venue": rows.get("Stadium") or None, "toss_winner": None, "toss_choice": None}
    m = _TOSS.search(rows.get("Toss", ""))
    if m:
        out["toss_winner"] = m.group(1).strip()
        out["toss_choice"] = "bat" if m.group(2).lower() == "bat" else "field"
    return out


def parse_squads(page: str) -> dict:
    """Squads page -> {team name: [11 full names]}; empty until the XIs are announced."""
    s = page.replace('\\"', '"')
    out = {}
    for m in _XI.finditer(s):
        before = s[max(0, m.start() - 1500):m.start()]
        team = re.findall(r"/cricket-team/([a-z0-9-]+)/\d+", before)
        names = [html.unescape(n) for n in re.findall(r'"fullName":"([^"]+)"', m.group(1))]
        if team and names:
            out[team[-1].replace("-", " ")] = names
    return out


def live_matches() -> list[tuple[str, str]]:
    return parse_live(_get("/cricket-match/live-scores"))


def match(match_id: str) -> dict:
    """Everything known about one match right now. ``xi`` maps Cricbuzz's team name to
    its announced XI; ``teams`` is those names (empty before the toss)."""
    out = parse_facts(_get(f"/cricket-match-facts/{match_id}/x"))
    out["xi"] = parse_squads(_get(f"/cricket-match-squads/{match_id}/x"))
    return out


def match_id_of(text: str) -> str | None:
    """A Cricbuzz match link or a bare id -> the id."""
    m = re.search(r"(\d{4,})", text or "")
    return m.group(1) if m else None
