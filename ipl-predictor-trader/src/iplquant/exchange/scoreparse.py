"""Read a cricket score out of whatever text the exchange page shows.

Handles the usual shapes, e.g.::

    MI 96/3 (12.0)                 -> innings 1, 96 for 3 after 12.0 overs
    MI 96-3 (12.2 ov)
    CSK 180/6 (20) | MI 96/3 (12)  -> innings 2, target 181
    MI 96/3 (12.0) Target 181      -> innings 2
    96/3 in 12.4 overs, need 85 from 44 balls

Also Sportradar's match-tracker scoreboard, which many sites embed::

    Australia Yet to bat : England 7.61 CRR 118/2 INN 1 | 15.3/20 OV

If a site uses something else, ``parse`` returns None and the bot will not trade:
a score it cannot read is treated as a stale score.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# runs/wickets, then overs either in brackets or after "in"/"from"
_INNINGS = re.compile(
    r"(?P<runs>\d{1,3})\s*[/-]\s*(?P<wkts>\d{1,2})"
    r"\s*(?:\(\s*|in\s+|from\s+|,\s*)?(?P<ov>\d{1,2})(?:\.(?P<b>\d))?\s*(?:ov(?:ers?)?|\))?",
    re.IGNORECASE)
_ALL_OUT = re.compile(r"(?P<runs>\d{1,3})\s*(?:all\s*out|a/o)", re.IGNORECASE)
_TARGET = re.compile(r"target\s*[:\-]?\s*(?P<t>\d{1,3})", re.IGNORECASE)
_NEED = re.compile(r"need(?:s)?\s+(?P<n>\d{1,3})\s+(?:runs?\s+)?(?:from|off|in)\s+(?P<b>\d{1,3})\s*b",
                   re.IGNORECASE)


# Match tracker: overs are written "15.3/20 OV" (bowled / scheduled).
_TRACKER_OVERS = re.compile(r"(?P<ov>\d{1,2})(?:\.(?P<b>\d))?\s*/\s*(?P<max>\d{1,2})\s*OV\b", re.IGNORECASE)
_TRACKER_SCORE = re.compile(r"(?<![\d.])(?P<runs>\d{1,3})\s*/\s*(?P<wkts>\d{1,2})(?![\d.])")
_TRACKER_INN = re.compile(r"\bINN\s*(?P<n>[12])\b", re.IGNORECASE)
_CRR = re.compile(r"(?P<v>\d{1,2}(?:\.\d+)?)\s*CRR", re.IGNORECASE)


@dataclass(frozen=True)
class Score:
    innings: int
    runs: int
    wickets: int
    balls: int
    target: int | None = None
    # The completed first innings as the page shows it: (runs, wickets, balls).
    first: tuple | None = field(default=None, compare=False)


def _balls(ov: str, b: str | None) -> int | None:
    o, bb = int(ov), int(b) if b else 0
    if bb == 6:          # the match tracker writes a finished over as 13.6, not 14.0
        o, bb = o + 1, 0
    if bb > 5 or o > 20 or (o == 20 and bb):
        return None
    return o * 6 + bb


def _tracker(text: str, ov) -> Score | None:
    """The match-tracker layout. Scheduled overs other than 20 mean another format or a
    rain-cut match, which the model does not cover.

    First innings: one score, the other side "Yet to bat" (seen live). Second innings:
    both scores are shown in home/away order, so which one is the chase is taken from
    the current run rate, which is printed just before the batting side's score and has
    to agree with it. That part is inferred from the first-innings layout and still
    needs checking against a recorded chase; when it does not add up, nothing is read."""
    balls = _balls(ov["ov"], ov["b"])
    if int(ov["max"]) != 20 or balls is None:
        return None
    scores = [(m.start(), int(m["runs"]), int(m["wkts"])) for m in _TRACKER_SCORE.finditer(text)
              if not ov.start() <= m.start() < ov.end() and int(m["wkts"]) <= 10]
    inn = _TRACKER_INN.search(text)
    n = int(inn["n"]) if inn else 1 if "yet to bat" in text.lower() else 2
    if n == 1 and len(scores) == 1:
        return Score(1, scores[0][1], scores[0][2], balls)
    crr = _CRR.search(text)
    if n == 2 and len(scores) == 2 and crr:
        bat = next((s for s in scores if s[0] > crr.end()), None)
        if bat is None or (balls >= 12 and abs(bat[1] * 6 / balls - float(crr["v"])) > 0.3):
            return None
        other = scores[1] if bat is scores[0] else scores[0]
        return Score(2, bat[1], bat[2], balls, other[1] + 1)
    return None


def parse(text: str | None) -> Score | None:
    if not text:
        return None
    text = " ".join(str(text).split())
    ov = _TRACKER_OVERS.search(text)
    if ov:
        return _tracker(text, ov)
    found = []
    for m in _INNINGS.finditer(text):
        balls = _balls(m["ov"], m["b"])
        if balls is None:
            continue
        found.append((m.start(), int(m["runs"]), int(m["wkts"]), balls))
    allout = [(m.start(), int(m["runs"])) for m in _ALL_OUT.finditer(text)]
    if not found:
        return None
    runs, wkts, balls = found[-1][1:]
    if wkts > 10:
        return None
    earlier = [f for f in found[:-1]] + [(pos, r, 10, 120) for pos, r in allout if pos < found[-1][0]]
    first = max(earlier, key=lambda f: f[0])[1:] if earlier else None
    t = _TARGET.search(text)
    if t:
        return Score(2, runs, wkts, balls, int(t["t"]), first)
    need = _NEED.search(text)
    if need:
        return Score(2, runs, wkts, balls, runs + int(need["n"]), first)
    if first:
        return Score(2, runs, wkts, balls, first[0] + 1, first)
    return Score(1, runs, wkts, balls)
