"""The pre-match card: what the model thinks of a match against what the market thinks,
from what is known at the toss (teams, ground, toss, announced XIs, the odds and the
first-innings runs line).

It labels a match; it does not decide. Which labels are worth trading is not known until
`ipl forward` has scored enough recorded matches by label (the same ``tags`` are used
there), so the labels are a way to find a skip rule, not a skip rule.
"""
from __future__ import annotations

import difflib

CLEAR = 0.10        # model's own rating has one side at 60%+
GAP = 0.05          # model and market differ by 5 points or more before the start
PITCH = 10.0        # runs line this far from the ground's usual first-innings score
LATE_BALLS = 6      # a bot started after the first over has no pre-match price


def tags(prior_model: float, p_market: float | None, par: float | None,
         par_venue: float | None) -> list[str]:
    """Labels for one match, from the side batting first's point of view."""
    out = ["clear" if abs(prior_model - 0.5) >= CLEAR else "unclear"]
    if p_market is not None:
        out.append("model disagrees with market" if abs(prior_model - p_market) >= GAP
                   else "model agrees with market")
    if par is not None and par_venue is not None and par != par_venue:
        d = par - par_venue
        out.append("high-scoring pitch" if d >= PITCH else "low-scoring pitch" if d <= -PITCH
                   else "usual pitch")
    return out


def resolve_players(names: list[str], known) -> tuple[list[str], list[str]]:
    """Map names as a team sheet prints them ("Virat Kohli") to the names in the data
    ("V Kohli"). Returns (names to use, the ones not found). A name not found is kept as
    typed and rated as a new player (a little below the league average)."""
    pool = {k.lower(): k for k in known}
    words = {frozenset(k.lower().split()): k for k in known}     # "Muhammad Waseem" = "Waseem Muhammad"
    by_surname: dict = {}
    for k in known:
        by_surname.setdefault(k.split()[-1].lower(), []).append(k)
    out, missing = [], []
    for raw in names:
        name = " ".join(raw.replace("(c)", "").replace("(wk)", "").split()).strip(" ,.")
        if not name:
            continue
        parts = name.split()
        hit = pool.get(name.lower()) or words.get(frozenset(name.lower().split()))
        if hit is None:
            # Same surname, and the first name's initial is one of the data's initials:
            # "Dushmantha Chameera" is "PVD Chameera", "Sam Curran" is "SM Curran".
            first = parts[0][0].lower()
            same = [k for k in by_surname.get(parts[-1].lower(), []) if len(parts) > 1 and (
                first in k.split()[0].lower() if k.split()[0].isupper() else k[0].lower() == first)]
            if same:                                    # several: the one who has played most
                hit = max(same, key=lambda k: known[k])
            else:
                close = difflib.get_close_matches(name.lower(), list(pool), n=1, cutoff=0.92)
                hit = pool[close[0]] if close else None
        if hit is None:
            missing.append(name)
        out.append(hit or name)
    return out, missing


def split_names(text: str | None) -> list[str]:
    """'A, B; C' or one name per line -> list."""
    return [x.strip() for x in (text or "").replace(";", ",").replace("\n", ",").split(",") if x.strip()]


def card(bundle, batting_first: str, bowling_first: str, venue: str, league: str | None = None,
         sent_in: bool = False, line: float | None = None, odds_a: float | None = None,
         odds_b: float | None = None, xi_a: list[str] | None = None,
         xi_b: list[str] | None = None, today=None) -> dict:
    """Everything on the card as numbers. ``odds_a``/``odds_b``: the two sides' prices at
    the toss (batting first, bowling first); ``line``: the first-innings runs line."""
    import pandas as pd
    from .data import normalize_team, normalize_venue
    st = bundle.state
    toss = (bowling_first if sent_in else batting_first, "field" if sent_in else "bat")
    a, b = normalize_team(batting_first), normalize_team(bowling_first)
    warn = [f"no {what} named {name!r} in the data, so it gets a default {dflt}"
            for name, pool, what, dflt in ((a, st.team_league, "team", "rating"),
                                           (b, st.team_league, "team", "rating"),
                                           (normalize_venue(venue), st.venue_league, "ground", "par score"))
            if name not in pool]
    base = bundle.prematch_prob(batting_first, bowling_first, venue, *toss, league=league)
    out = {"batting_first": batting_first, "bowling_first": bowling_first, "venue": venue,
           "league": base["league"], "sent_in": sent_in, "p_model_last_xi": base["p_team1"],
           "p_model": base["p_team1"], "par_venue": base["par"], "line": line, "xi": {}}
    xis = {}
    for team, key, given in ((a, "a", xi_a), (b, "b", xi_b)):
        if not given:
            continue
        names, missing = resolve_players(given, st.apps)
        last = st.last_xi.get(team, [])
        xis[key] = names
        out["xi"][team] = {"n": len(names), "not_found": missing,
                           "in": [p for p in names if p not in last] if last else [],
                           "out": [p for p in last if p not in names]}
        if len(names) != 11:
            warn.append(f"{team}: {len(names)} players given, a side has 11")
    if xis:
        out["p_model"] = bundle.prematch_prob(batting_first, bowling_first, venue, *toss,
                                              xis.get("a"), xis.get("b"), league)["p_team1"]
    out["xi_a"], out["xi_b"] = xis.get("a"), xis.get("b")
    out["p_market"] = None
    if odds_a and odds_b and odds_a > 1 and odds_b > 1:
        out["p_market"] = (1 / odds_a) / (1 / odds_a + 1 / odds_b)     # margin removed
    out["tags"] = tags(out["p_model"], out["p_market"], line, base["par"] if line else None)
    age = (pd.Timestamp(today or pd.Timestamp.now()).normalize() - pd.Timestamp(bundle.trained_through)).days
    if age > 10:
        warn.append(f"the model last saw a result {age} days ago ({bundle.trained_through}); "
                    "run Update first so ratings and form are current")
    out["warnings"] = warn
    return out


def to_text(c: dict) -> str:
    a, b = c["batting_first"], c["bowling_first"]
    pct = lambda p: f"{p * 100:.1f}%"          # noqa: E731
    L = [f"PRE-MATCH CARD   {a} (batting first) v {b}",
         f"  Ground: {c['venue']}   League: {c['league'] or 'unknown'}   "
         f"Toss: {b + ' won, chose to field' if c['sent_in'] else a + ' won, chose to bat'}", ""]
    L.append(f"  Model rates {a}: {pct(c['p_model'])}"
             + (f"  (with the last-known XIs: {pct(c['p_model_last_xi'])})" if c["xi"] else
                "  (last-known XIs; none typed in)"))
    for team, x in c["xi"].items():
        L.append(f"    {team}: in {', '.join(x['in']) or 'nobody new'}; out {', '.join(x['out']) or 'nobody'}"
                 + (f"; NOT FOUND in the data, rated as new players: {', '.join(x['not_found'])}"
                    if x["not_found"] else ""))
    if c["p_market"] is not None:
        gap = (c["p_model"] - c["p_market"]) * 100
        L.append(f"  Market rates {a}: {pct(c['p_market'])}   "
                 f"Model is {abs(gap):.1f} points {'higher' if gap >= 0 else 'lower'}.")
    else:
        L.append("  Market: no odds given.")
    L.append(f"  Usual first-innings score here: {c['par_venue']:.0f}"
             + (f"   Runs line today: {c['line']:.0f} ({c['line'] - c['par_venue']:+.0f})" if c["line"] else
                "   Runs line today: not given, the usual score is used"))
    L += ["", f"  Labels: {', '.join(c['tags'])}"]
    L += [f"  ! {w}" for w in c["warnings"]]
    L += ["", "  The labels do not say trade or skip. `ipl forward` shows what each label has made on",
          "  the matches recorded so far; until that says otherwise, record every match in paper mode."]
    return "\n".join(L)
