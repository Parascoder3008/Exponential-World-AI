from iplquant import prematch


def test_tags_label_a_match_from_what_is_known_at_the_toss():
    assert prematch.tags(0.62, 0.55, 185, 170) == ["clear", "model disagrees with market", "high-scoring pitch"]
    assert prematch.tags(0.45, 0.47, 162, 170) == ["unclear", "model agrees with market", "usual pitch"]
    assert prematch.tags(0.38, None, None, 170) == ["clear"]            # no odds, no runs line
    assert prematch.tags(0.50, 0.50, 155, 170)[-1] == "low-scoring pitch"


def test_team_sheet_names_are_matched_to_the_names_in_the_data():
    known = {"V Kohli": 200.0, "SM Curran": 90.0, "TK Curran": 60.0, "Rashid Khan": 150.0, "S Kohli": 2.0,
             "PVD Chameera": 80.0, "Waseem Muhammad": 70.0, "Muhammad Naeem": 40.0, "Hassan Nawaz": 30.0}
    names, missing = prematch.resolve_players(
        ["Virat Kohli (c)", "Sam Curran", "rashid khan", "Dushmantha Chameera", "Muhammad Waseem",
         "Hasan Nawaz", "A Newcomer"], known)
    assert names == ["V Kohli", "SM Curran", "Rashid Khan", "PVD Chameera", "Waseem Muhammad",
                     "Hassan Nawaz", "A Newcomer"]
    assert missing == ["A Newcomer"]
    assert prematch.split_names("A B, C D;E F\nG H") == ["A B", "C D", "E F", "G H"]


def test_cricbuzz_pages_give_toss_ground_and_the_announced_xis():
    from iplquant import cricbuzz
    from iplquant.cli import from_cricbuzz
    facts = ('<div class="grid"><div class="font-bold">Match</div><div>MI vs CSK • 1st Match • '
             'Indian Premier League 2026</div></div><div class="grid"><div class="font-bold">Toss</div>'
             '<div>Chennai Super Kings won the toss and opt to Bowl</div></div><div class="grid">'
             '<div class="font-bold">Stadium</div><div>Wankhede Stadium</div></div>')
    assert cricbuzz.parse_facts(facts) == {"series": "Indian Premier League 2026", "venue": "Wankhede Stadium",
                                           "toss_winner": "Chennai Super Kings", "toss_choice": "field"}
    assert cricbuzz.parse_facts("<p>nothing yet</p>")["toss_winner"] is None

    def side(slug, names, extra):                       # as the page embeds it, quotes escaped
        js = lambda ns: ",".join('{"id":1,"fullName":"%s","substitute":false}' % n for n in ns)   # noqa: E731
        return ('"profileUrl":"/cricket-team/%s/62"},"players":{"playing XI":[%s],"substitutes":[%s],"bench":[]}'
                % (slug, js(names), js(extra))).replace('"', '\\"')
    mi, csk = [f"Mumbai Player {i}" for i in range(11)], [f"Chennai Player {i}" for i in range(11)]
    squads = side("mumbai-indians", mi, ["Impact Sub"]) + side("chennai-super-kings", csk, [])
    xi = cricbuzz.parse_squads(squads)
    assert xi == {"mumbai indians": mi, "chennai super kings": csk}          # the substitute is not in the XI
    assert cricbuzz.parse_live('<a href="/live-cricket-scores/175350/dcp-vs-mie-16th-match-ilt20-026">'
                               '<a href="/live-cricket-scores/175350/dcp-vs-mie-16th-match-international-league-t20-2026">'
                               ) == [("175350", "dcp vs mie 16th match international league t20 2026")]
    assert cricbuzz.match_id_of("https://www.cricbuzz.com/live-cricket-scores/175350/dcp-vs-mie") == "175350"

    class State:                                         # the data's own names
        team_league = {"Mumbai Indians": "ipl", "Chennai Super Kings": "ipl"}
        venue_league = {"Wankhede Stadium": "ipl"}
    got = from_cricbuzz(cricbuzz.parse_facts(facts) | {"xi": xi}, State)
    assert (got["batting_first"], got["bowling_first"], got["sent_in"]) == ("Mumbai Indians", "Chennai Super Kings", True)
    assert got["venue"] == "Wankhede Stadium" and got["league"] == "ipl" and got["xi_a"].startswith("Mumbai Player 0, ")
    # before the toss there is a ground but no teams: the wizard asks for the rest
    assert from_cricbuzz({"venue": "Wankhede Stadium", "toss_winner": None, "xi": {}}, State) == {"venue": "Wankhede Stadium"}


def test_card_compares_model_and_market_and_takes_an_announced_xi(bundle):
    args = (bundle, "Mumbai Indians", "Chennai Super Kings", "Wankhede Stadium")
    c = prematch.card(*args, odds_a=1.80, odds_b=2.10, line=210, today=bundle.trained_through)
    assert abs(c["p_market"] - (1 / 1.8) / (1 / 1.8 + 1 / 2.1)) < 1e-12
    assert c["p_model"] == c["p_model_last_xi"] and c["warnings"] == []
    assert c["tags"][-1] in ("high-scoring pitch", "usual pitch", "low-scoring pitch")
    assert "PRE-MATCH CARD" in prematch.to_text(c) and "do not say trade or skip" in prematch.to_text(c)
    # an XI of unknown players is weaker than the real one, so the rating moves down
    weak = prematch.card(*args, xi_a=[f"Nobody {i}" for i in range(11)], today=bundle.trained_through)
    assert weak["p_model"] < c["p_model"] and len(weak["xi"]["Mumbai Indians"]["not_found"]) == 11
    assert weak["p_market"] is None and weak["tags"] == weak["tags"][:1]
    # a typo and an old model are said out loud
    odd = prematch.card(bundle, "Mumbay Indians", "Chennai Super Kings", "Wankhede Stadium", today="2099-01-01")
    assert any("Mumbay" in w for w in odd["warnings"]) and any("run Update" in w for w in odd["warnings"])


def test_claude_labels_are_parsed_sent_once_and_counted_by_the_report(monkeypatch):
    import types
    import anthropic
    from iplquant import forward, scout
    assert scout.parse("Dew.\nLABELS: Dew expected, leans bowling first, made up") == (
        ["ai: dew expected", "ai: leans bowling first"], "Dew.")
    assert scout.parse("Nothing.\nLABELS: none") == ([], "Nothing.") and scout.parse("no last line")[0] == []

    calls = []

    class Client:                                  # stands in for the API: pauses once, then answers
        def __init__(self, **kw):
            self.beta = types.SimpleNamespace(messages=self)
            self.messages = self

        def create(self, **kw):
            calls.append(kw)
            done = len(calls) > 1
            return types.SimpleNamespace(stop_reason="end_turn" if done else "pause_turn", content=[
                types.SimpleNamespace(type="text", text="Rain about.\nLABELS: rain risk" if done else "")])
    monkeypatch.setattr(anthropic, "Anthropic", Client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("IPL_CLAUDE_MODEL", raising=False)
    monkeypatch.setattr(scout, "CONFIG", scout.CONFIG.with_name("no-such-file.json"))
    assert scout.labels("Perth Scorchers", "Sydney Sixers", "Perth Stadium", "bbl", True, None, None,
                        "2026-12-20") == (["ai: rain risk"], "Rain about.")
    assert calls[0]["model"] == scout.DEFAULT_MODEL and calls[0]["fallbacks"] == "default"
    assert "Sydney Sixers won the toss and chose to field" in calls[0]["messages"][0]["content"]
    assert len(calls[1]["messages"]) == 2          # the paused turn was sent back

    rows = [{"prior_model": 0.7, "ai_tags": ["ai: rain risk"]},
            {"prior_model": 0.7, "p_market": 0.6, "innings": 1, "balls": 0}]
    assert forward.run_tags({"rows": rows}) == ["clear", "model disagrees with market", "ai: rain risk"]


def test_unattended_schedule_and_match_summary(tmp_path):
    import json
    from iplquant import auto
    def rec(mid, sid, start, t1, t2):                      # as the series page embeds a match
        return ('{"matchInfo":{"matchId":%d,"seriesId":%d,"matchDesc":"1st Match","startDate":"%d",'
                '"team1":{"teamName":"%s"},"team2":{"teamName":"%s"},"venueInfo":{"ground":"X"}}}'
                % (mid, sid, start, t1, t2)).replace('"', '\\"')
    page = rec(2, 12731, 2000000, "C", "D") + rec(1, 12731, 1000000, "A", "B") + rec(9, 555, 5, "E", "F") + rec(1, 12731, 1000000, "A", "B")
    assert auto.parse_schedule(page, "12731") == [
        {"id": "1", "start": 1000.0, "desc": "1st Match", "teams": ["A", "B"]},
        {"id": "2", "start": 2000.0, "desc": "1st Match", "teams": ["C", "D"]}]
    f = tmp_path / "signals.jsonl"
    rows = [{"t": 5, "match": "A v B", "p_model": 0.1, "p_market": 0.1},                      # an earlier run
            {"t": 100, "match": "A v B", "team_a": "A", "event": "start", "ai_tags": ["ai: rain risk"]},
            {"t": 101, "match": "A v B", "innings": 1, "balls": 1, "p_model": 0.5, "p_market": 0.4},
            {"t": 102, "match": "A v B", "innings": 1, "balls": 2, "p_model": 0.6, "p_market": 0.4},
            {"t": 103, "match": "A v B", "action": "enter", "side": "back", "odds": 2.5, "stake": 100},
            {"t": 104, "match": "C v D", "action": "enter"},
            {"t": 105, "match": "A v B", "event": "finished", "a_won": True, "pnl": 12.0}]
    f.write_text("\n".join(json.dumps(r) for r in rows))
    out = [json.loads(x) for x in auto.match_summary(f, "A v B", 50).splitlines()]
    assert out[0]["ai_tags"] == ["ai: rain risk"] and len(out) == 4          # head, one checkpoint, trade, result
    assert out[1]["p_model"] == 0.5 and out[2]["odds"] == 2.5 and out[3]["pnl"] == 12.0
