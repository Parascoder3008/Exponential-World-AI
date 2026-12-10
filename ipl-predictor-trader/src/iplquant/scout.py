"""Toss-time labels from Claude: what is known before the first ball that the scoreboard
history cannot show (dew, rain, how the pitch is expected to play, a key player missing).

One request per match, made by the match-day wizard after the pre-match card. Claude
searches the web for today's reports and answers with labels from the fixed list below.
The labels are written into the log beside the card's own labels and never reach the
trading rule: `ipl forward` scores each one, and a label means something only after
about 30 matches under it.

Optional. Without the `anthropic` package or a key (`ipl claude-key`) the wizard skips it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LABELS = ("dew expected", "rain risk", "batting pitch", "bowling pitch", "key player out",
          "leans batting first", "leans bowling first")
DEFAULT_MODEL = "claude-opus-5-5"
CONFIG = Path.home() / ".iplquant" / "claude.json"
# Models that take the server-side refusal fallback; others are sent without it.
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5",
                   "claude-sonnet-5-5")

SYSTEM = f"""You label a T20 cricket match at the toss for a forward test of a win-probability \
model. The model already knows the teams' past results, the ground's usual scores, the toss and \
the announced XIs. It knows nothing about today: weather, dew, the pitch report, or who is \
missing and why. Search the web for today's reports on this match and judge only those things.

Use a label only when a report from the last two days supports it; when reports are missing or \
vague, use none. A match with no labels is a normal answer.

Labels (exact text):
- dew expected: reports expect dew to help the side batting second
- rain risk: a real chance that rain shortens or interrupts the match
- batting pitch / bowling pitch: reports expect clearly more, or clearly fewer, runs than usual \
here (at most one of the two)
- key player out: a first-choice player of either side is missing from today's XI
- leans batting first / leans bowling first: today's conditions and absences, taken together, \
help that side (at most one of the two)

Answer with two or three plain sentences on what you found, then a last line in exactly this \
form, with nothing after it:
LABELS: label, label
or, when none apply:
LABELS: none"""


def settings() -> tuple[str | None, str]:
    """(API key or None, model). The environment wins over the file `ipl claude-key` writes."""
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    return (os.environ.get("ANTHROPIC_API_KEY") or cfg.get("api_key") or None,
            os.environ.get("IPL_CLAUDE_MODEL") or cfg.get("model") or DEFAULT_MODEL)


def save(api_key: str, model: str) -> Path:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({"api_key": api_key, "model": model}), encoding="utf-8")
    return CONFIG


def parse(text: str) -> tuple[list[str], str]:
    """Claude's answer -> (labels as logged, its sentences). Anything not on the list is
    dropped, so a label in the log is always one `ipl forward` can count."""
    head, _, tail = text.rpartition("LABELS:")
    said = [x.strip().lower() for x in tail.split("\n")[0].split(",")] if head or text.startswith("LABELS:") else []
    return [f"ai: {x}" for x in LABELS if x in said], (head or text).strip()


REVIEW = """You review one finished T20 match for the owner of a paper-trading bot. You get what \
the bot logged: its settings, then the model's and the market's chance for team_a every three \
overs, every paper trade, and the result. p_model and p_market are chances that team_a wins.

Write under 200 words, plain sentences, no headings: where the model and the market disagreed \
most and which was nearer the result; what each paper trade did and why it ended as it did; one \
thing worth checking across more matches. One match proves nothing: do not recommend changing \
the bot from it, and say when the log is too thin to tell."""


def _ask(system: str, user: str, search: bool) -> str:
    import anthropic
    key, model = settings()
    client = anthropic.Anthropic(api_key=key, timeout=180.0)
    messages = [{"role": "user", "content": user}]
    kw = {"model": model, "max_tokens": 16000, "system": system}
    if search:
        kw["tools"] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 5}]
    for _ in range(4):                  # a long search turn can pause; send it back to go on
        if model in FALLBACK_MODELS:
            r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                            fallbacks="default", messages=messages, **kw)
        else:
            r = client.messages.create(messages=messages, **kw)
        if r.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": r.content})
    if r.stop_reason != "end_turn":
        raise RuntimeError(f"Claude stopped early ({r.stop_reason})")
    return "".join(b.text for b in r.content if b.type == "text")


def review(summary: str) -> str:
    """Claude's reading of one finished match, from the bot's own log. For the owner to read."""
    return _ask(REVIEW, summary, search=False).strip()


def labels(batting_first: str, bowling_first: str, venue: str, league: str | None,
           sent_in: bool, xi_a: str | None, xi_b: str | None, today: str) -> tuple[list[str], str]:
    """Ask Claude once. Raises on any failure; the caller carries on without labels."""
    toss = f"{bowling_first} won the toss and chose to field" if sent_in else \
        f"{batting_first} won the toss and chose to bat"
    user = (f"Date: {today}. League: {league or 'T20'}. {batting_first} (batting first) v "
            f"{bowling_first}, at {venue}. {toss}.\n"
            f"{batting_first} XI: {xi_a or 'not announced'}\n"
            f"{bowling_first} XI: {xi_b or 'not announced'}")
    return parse(_ask(SYSTEM, user, search=True))
