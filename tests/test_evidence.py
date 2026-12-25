"""Evidence from real series and past meetings, on the made-up league and small invented tables."""
import json
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np
import pytest
from compression import zstd
from fastapi.testclient import TestClient

from fearless import evidence, meetings, planner
from fearless.api import app
from fearless.config import ROLES, shipped
from fearless.data import Series, Store, get_store
from fearless.draft import COMFORT_GAMES, get_model
from fearless.walk import match_days

client = TestClient(app)


# ---- comparing players with themselves -----------------------------------------------------------
def season(effect: float) -> evidence.Table:
    """50 players whose pools grow over a season. Small pools mean off comfort more often, whatever the opponent takes."""
    rng, n = np.random.default_rng(3), 80
    who = np.repeat(np.arange(50), n)
    pool = np.tile(np.linspace(4, 16, n).round(), 50)
    t = {"player": who, "series": np.arange(who.size) // 5, "game": rng.integers(1, 6, who.size), "pool": pool,
         "own": rng.random(who.size) * .3, "taken": rng.binomial(2, .5, who.size) / pool}
    return t | {"off": rng.random(who.size) < .8 - .04 * pool + effect * t["taken"]}


def test_growing_pools_dont_pass_for_an_effect():
    t = season(effect=0)
    slope, error = evidence.compare(t, [t["taken"]])
    assert abs(slope[0]) < 3 * error[0]
    blind, error = evidence.compare(t | {"pool": np.ones(len(t["pool"]))}, [t["taken"]])
    assert blind[0] > 5 * error[0], "without the pool size, the same numbers show an effect that isn't there"


def test_a_real_effect_comes_back():
    t = season(effect=.5)
    slope, error = evidence.compare(t, [t["taken"]])
    assert slope[0] > 4 * error[0] and abs(slope[0] - .5) < 3 * error[0]


def test_a_team_that_always_loses_doesnt_pass_for_an_effect():
    """Weaker teams are off comfort more often, whatever that does to them. So only a change within a series counts."""
    store, rng = get_store(), np.random.default_rng(5)
    games = [g for s in store.series.values() if len(meetings.played(s)) > 1 for g in meetings.played(s)]

    def effect(chance):
        rows = [(g.game_id, p.team_id, rng.random() < chance(g, p.team_id)) for g in games for p in g.picks]
        return evidence.off_comfort_and_winning(store, dict(zip(("game_id", "team", "off"), map(np.array, zip(*rows)))))
    lost = {s.series_id: min((s.wins(t), t) for t in (s.games[0].blue, s.games[0].red))[1] for s in store.series.values()}
    assert abs(effect(lambda g, team: .7 if team == lost[g.series_id] else .3)["z"]) < 3
    assert effect(lambda g, team: .3 if team == g.winner else .7)["z"] < -5


def last_days(store, n):
    days = [(day, games) for day, games in match_days(store, evidence.SINCE) if any(g.number > 1 for g in games)]
    return [part for day, games in days[-n:] for part in evidence.one_day(store, day, games)]


def test_rows_only_count_what_was_gone_by_then(monkeypatch):
    store = get_store()
    monkeypatch.setattr(evidence, "look_back", lambda *a: {})
    rows = [r for part, _ in last_days(store, 4) for r in part]
    assert {r["game"] for r in rows} >= {1, 2} and all(len(r["sim"]["off"]) == evidence.SERIES_RUNS for r in rows)
    for r in rows:
        g = store.games[r["game_id"]]
        foe = g.opponent(r["team"])
        theirs = {p.champion for h in store.series[g.series_id].games if h.number < g.number for p in h.picks if p.team_id == foe}
        before = [p.champion for h in store.valid_games if h.started_at < min(x.started_at for x in store.series[g.series_id].games)
                  for p in h.picks if p.player_id == r["player"]]
        assert r["taken_n"] <= sum(before.count(c) >= COMFORT_GAMES for c in theirs), "only champions they had played enough by that morning"
        assert (r["taken"] > 0) <= (r["taken_n"] > 0) and r["own"] + r["taken"] <= 1.0001
        assert r["game"] > 1 or r["own"] == r["taken"] == r["taken_n"] == 0
    out = evidence.taken(rows)
    assert out["player_games"] == sum(b["n"] for b in out["taken"]["levels"]) == sum(r["game"] > 1 for r in rows)
    assert out["series"] == sum(r["series"] for r in out["regions"].values())
    late = [r for r in rows if r["game"] > 1]
    for know in out["counted"]:
        same = [r for r in late if know["from"] <= r["pool"] <= (know["to"] or 999)]
        assert [(x["n"], x["off"]) for x in know["levels"]] == [
            (len(at), sum(r["off"] for r in at)) for k in range(4) for at in [[r for r in same if min(r["taken_n"], 3) == k]]]
    assert sum(x["n"] for know in out["counted"] for x in know["levels"]) == len(late)


def test_a_gap_in_the_bans_doesnt_bring_champions_back(monkeypatch):
    """The feed misses a ban in a few games. Their picks are still gone for the rest of the series."""
    monkeypatch.setattr(evidence, "look_back", lambda *a: {})
    whole, gap = Store(), Store()
    expected = [r for part, _ in last_days(whole, 1) for r in part]
    first = gap.games[next(r["game_id"] for r in expected if r["game"] == 1)]
    first.draft.remove(next(d for d in first.draft if d.action == "ban"))
    rows = [r for part, _ in last_days(gap, 1) for r in part]
    same = ("game_id", "player", "game", "taken_n", "off")
    assert [[r[k] for k in same] for r in rows] == [[r[k] for k in same] for r in expected]


def test_calls_compare_game_by_game():
    def look(series, off, said):
        games = [{"champion": "Azir", "off": o, "said": s, "took": ["Ahri"]} for o, s in zip(off, said)]
        players = [{"role": r, "games": games, **({"took_normal": 2, "took_lean": 3} if r == "mid" else {})} for r in ROLES]
        return {"series_id": series, "late": [3, 4, 5], "call": "mid", "players": players}
    c = evidence.calls([look("a", [True] * 3, [.2, .3, .4]), look("b", [False, False, True, None], [.1, .2, .5, .6])])
    assert c["plans"] == 2 and c["named"] == {"off": 2, "of": 2, "said": .45} and c["others"] == {"off": 8, "of": 8, "said": .45}
    assert c["gap"] == c["gap_all"] == .55 and c["took"] == 3.5 and (c["took_normal"], c["took_lean"]) == (2, 3)


# ---- which matches of the public record count ---------------------------------------------------------
def test_only_new_matches_of_club_teams_on_a_stage_count(monkeypatch):
    monkeypatch.setattr(evidence, "SOURCE", "public")

    def place(event, day):
        return evidence.region(Series("1", event, "", datetime.fromisoformat(f"{day}T12:00:00+00:00"), None, None, None))
    for event, day in (("LCK - 2025 Rounds 1-2", "2025-04-02"), ("LTA South - 2025 Split 2", "2025-04-05"), ("LCS - 2026 Summer", "2026-08-20")):
        assert place(event, day) == "shared", "the licensed data has these"
    assert [place("LCK - 2026 Rounds 1-2", "2026-04-01"), place("LEC - 2026 Summer", "2026-07-24"), place("LPL - 2026 Regional Finals", "2026-09-24"),
            place("LCP - 2025 Mid Season Qualifying Series", "2025-05-30"), place("CBLOL - Cup 2026", "2026-01-17")] == [
        "Korea", "Europe", "China", "Pacific", "Americas"], "these are new"
    assert place("EWC - 2026", "2026-07-15") == place("Worlds - 2026 Main Event", "2026-10-20") == "International"
    for event, day in (("EWC - 2026 Online Qualifier: Korea", "2026-05-04"), ("Demacia Cup - 2025", "2025-12-16"), ("Nations Cup - 2026", "2026-06-20")):
        assert place(event, day) == "aside"


# ---- the first minutes of a feed -------------------------------------------------------------------
def test_gold_and_place_from_a_feed(tmp_path):
    def spot(clock):  # on the top half of the map until 6:30, then on the bottom half, 5 gold a second
        return {"position": {"x": 0, "y": 1000 if clock <= 390 else -1000}, "totalMoneyEarned": 500 + 5 * clock}

    def line(clock, state, full=False):
        game = {"id": "g", "clock": {"currentSeconds": clock}}
        if full:
            game["teams"] = [{"players": [{"id": "ann", **state}]}]
        who = {} if full else {"actor": {"type": "player", "id": "ann", "state": {"game": state}}}
        return json.dumps({"events": [{**who, "includesFullState": full, "seriesState": {"games": [game]}}]})
    lines = [line(c, spot(c), full=c % 60 == 0) for c in range(0, 1000, 30)]
    lines += [line(1500, {"position": {"x": 9, "y": 0}, "totalMoneyEarned": 90000}), '{"events": []}']
    lines += [line(c, spot(c)).replace("ann", "bob") for c in (10, 400)]
    path = tmp_path / "feed.jsonl.zst"
    with zstd.open(path, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines))
    seen = {player: rest for _, player, *rest in evidence.early_game(str(path))}
    ten, fifteen, on_top, start = seen["ann"]
    assert (ten, fifteen, start) == (3500, 5000, 1.0) and on_top == pytest.approx(22.5 / 42, abs=.03)
    assert seen["bob"] == [None, None, None, None], "seen twice in ten minutes says nothing"


# ---- past meetings -----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def pair():
    """The two teams with the fewest series between them, but at least two."""
    ids = [t["id"] for t in client.get("/api/meta").json()["teams"]]
    met = {(a, b): len(meetings.history(a, b)) for a in ids for b in ids if a < b}
    return min((p for p, n in met.items() if n > 1), key=met.get)


@pytest.fixture(scope="module")
def past(pair):
    r = client.get("/api/meetings", params={"us": pair[0], "them": pair[1]}).json()
    assert [r["us"], r["them"]] == [get_store().team_name(t) for t in pair]
    return r


def test_a_look_back_only_knows_earlier_days(pair, past, monkeypatch):
    seen = {}
    monkeypatch.setattr(meetings, "get_model", lambda store, day: day)
    monkeypatch.setattr(meetings, "look_back", lambda day, series, us, them: seen.setdefault(series.series_id, day) and {"call": None})
    meetings._season.__wrapped__(*pair, past["season"])
    assert set(seen) == {m["series_id"] for m in past["meetings"]}
    for sid, day in seen.items():
        first = min(g.started_at for g in get_store().series[sid].games)
        assert first - timedelta(days=1) < day <= first and day.hour == day.minute == 0


def test_a_series_that_begins_before_its_time_doesnt_know_its_own_games(past, monkeypatch):
    """A few were scheduled for midnight UTC and began an hour before it. Going by the schedule, the model knew their first games."""
    sid = past["meetings"][0]["series_id"]
    series = get_store().series[sid]
    first = min(g.started_at for g in series.games)
    before = client.get(f"/api/series/{sid}").json()
    monkeypatch.setattr(series, "scheduled", first.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    assert meetings.morning(series) <= first
    assert client.get(f"/api/series/{sid}").json() == before
    assert next(r["date"] for r in client.get("/api/series?limit=1000").json() if r["series_id"] == sid) == before["date"]


def test_meetings_match_what_was_played(pair, past):
    us, them = pair
    store = get_store()
    assert past["meetings"] and [m["date"] for m in past["meetings"]] == sorted((m["date"] for m in past["meetings"]), reverse=True)
    for m in past["meetings"]:
        series = store.series[m["series_id"]]
        games = meetings.played(series)
        assert m["best_of"] > 1 and m["date"][:4] == str(past["season"]) and m["score"] == [series.wins(us), series.wins(them)]
        assert [p["role"] for p in m["players"]] == list(ROLES) and m["call"] in ROLES
        for p in m["players"]:
            before = [x.champion for g in store.valid_games if g.started_at.date().isoformat() < m["date"] for x in g.picks if x.player == p["player"]]
            for g, row in zip(games, p["games"], strict=True):
                pick = next(x for x in g.picks if x.team_id == them and x.role == p["role"])
                ours = {x.champion for x in g.picks if x.team_id == us}
                assert row["champion"] == pick.champion and set(row["took"]) <= ours
                assert all(before.count(c) >= COMFORT_GAMES for c in row["took"])
                assert row["off"] is not False or before.count(pick.champion) >= COMFORT_GAMES
            assert ("took_lean" in p) == (p["role"] == m["call"])
    late = [p["games"][n - 1]["off"] for m in past["meetings"] for p in m["players"] for n in m["late"] if n <= len(p["games"])]
    named, others = past["summary"]["named"], past["summary"]["others"]
    assert named["of"] + others["of"] == sum(x is not None for x in late) and named["off"] + others["off"] == sum(x is True for x in late)


def test_meetings_say_when_there_is_nothing_to_show(pair, monkeypatch):
    us, them = pair
    assert client.get("/api/meetings", params={"us": us, "them": us}).status_code == 400
    assert client.get("/api/meetings", params={"us": us, "them": "nobody"}).status_code == 404
    monkeypatch.setattr(meetings, "history", lambda us, them: [])
    empty = client.get("/api/meetings", params={"us": us, "them": them}).json()
    assert empty["meetings"] == empty["seasons"] == [] and empty["summary"] is None and empty["season"] is None


# ---- what the Proof page says ------------------------------------------------------------------------
def test_published_evidence_backs_up_what_the_proof_page_says():
    """The sentences on that page are written by hand. If new evidence no longer supports them, this fails."""
    first = client.get("/api/evidence").json()
    again = first["public"]
    for e in (first, again):
        levels, effect = e["taken"]["levels"], e["taken"]["happened"]
        assert [b["happened"] for b in levels] == sorted(b["happened"] for b in levels) and effect["z"] > 5, "it held both times"
        assert all(abs(b["said"] - b["happened"]) < .06 for b in levels), "the app has the size right"
        assert all(r["happened"]["points"] > 0 and r["levels"][2]["happened"] > r["levels"][0]["happened"] for r in e["regions"].values()), "in every region"
        assert set(e["regions"]) <= {*evidence.REGIONS.values()}, "each has a name a reader knows"
        for know in e["counted"]:
            rates = [x["off"] / x["n"] for x in know["levels"] if x["n"] >= 20]
            assert len(rates) >= 3 and rates == sorted(rates), "plain counts say the same, for players who know about equally many"
        theirs, other, elsewhere = (e["placebo"][k] for k in ("theirs_or_not", "not_theirs", "taken_in_another_series"))
        assert theirs["z"] > 5 and other["points"] < 2 * other["error"], "of the champions of their role, only the ones they know pushed them off comfort"
        assert elsewhere["points"] < 2 * elsewhere["error"], "nor did what the other team took from them in its last series"
        for best_of, p in e["plan"].items():  # the picks do more than the bans, and going down the list matters
            assert p["usual"]["target"] < p["bans"]["target"] < p["picks"]["target"] < p["lean"]["target"] < p["commit"]["target"], best_of
            assert p["reversed"]["target"] < p["random"]["target"] < p["lean"]["target"], best_of
        assert set(e["plan"]) == {"3", "5"}
        c = e["calls"]
        assert c["plans"] > 500 and abs(c["gap"]) < .03, "off comfort about as often as it says, also for the player it names"
        assert abs(e["pool_left_and_winning"]["z"]) < 2, "teams with more champions left didn't clearly win more"
        assert abs(e["off_comfort_and_winning"]["z"]) < 2, "from one game to the next, it made no clear difference to who won"
        assert abs(e["focus"]["happened"] - e["focus"]["normal"]) < .1, "nobody goes after one player on purpose yet"
    effect, new = first["taken"], again["taken"]
    assert effect["happened"]["points"] / 2 < new["happened"]["points"] < effect["happened"]["points"], "there too, though weaker"
    assert new["said"]["points"] < effect["said"]["points"] and again["pool"] > first["pool"] + 2, "as expected, because they have more champions"
    assert abs(again["with_aside"]["happened"]["points"] - new["happened"]["points"]) < new["happened"]["error"], "what we left out would change nothing"
    everybody = [sum(k["levels"][n]["off"] for k in first["counted"]) / sum(k["levels"][n]["n"] for k in first["counted"]) for n in (0, 2)]
    assert abs(everybody[1] - everybody[0]) < .03, "a count over everybody shows nothing"
    lane = first["gold_in_lane"]["minute_15"]
    assert abs(lane["gold"]) < 2 * lane["error"] < 0.1 * lane["typical_gap"], "off comfort cost nothing in lane"
    jungle = first["map_habits"]["jungle_2026"]
    assert jungle["spread_players"] < jungle["spread_games"] / 3, "a jungler's habit is hard to see"
    weaker = client.get("/api/proof").json()["public"]["winners"]["effects"]
    assert weaker["season"]["comfort"]["z"] > 2 and weaker["all_games"]["comfort"]["z"] > 2, "teams with more players off comfort lose more"


def test_the_app_expected_too_much_at_worlds():
    """These matches were played after the ones the app was made from. The page says what it expected and what came."""
    worlds = client.get("/api/evidence").json()["public"]["worlds"]
    assert worlds["series"] == 26 and worlds["gap"] < 0, "too much for the players it named"
    assert worlds["gap_all"] < -2 * worlds["error_all"], "they stuck to what they knew more than it thought"
    weights, checks = (json.loads(shipped(name, "public").read_text(encoding="utf-8")) for name in ("weights", "results"))
    assert weights["trained_on"]["end"] == "2026-01-01" and checks["percentages"]["factor_until"] < "2026-10-15", "nothing was fitted to them"
    assert weights["temperature"] == checks["percentages"]["factor"]


def test_a_substitute_counts_for_nobody(monkeypatch):
    """In game 2 somebody else sits in for their mid laner. What they play says nothing about the one we named."""
    monkeypatch.setattr(planner, "RUNS", 200)
    store = get_store()
    series = next(s for s in reversed(store.series.values()) if len(meetings.played(s)) > 1)
    games, day = meetings.played(series), meetings.morning(series)
    us, them = games[0].blue, games[0].red

    def mids():
        look = meetings.look_back(get_model(store, day), series, us, them, runs=100)
        rows = evidence.series_rows(store, get_model(store, day), games, (us, them), day)
        return next(p for p in look["players"] if p["role"] == "mid")["games"], {r["game"] for r in rows if r["player"] == mid.player_id}
    mid = next(p for p in games[1].picks if p.team_id == them and p.role == "mid")
    look, counted = mids()
    assert look[1]["off"] is not None and {1, 2} <= counted
    monkeypatch.setattr(games[1], "picks", [replace(p, player_id="sub") if p is mid else p for p in games[1].picks])
    look, counted = mids()
    assert (look[1]["off"], look[1]["said"]) == (None, None) and look[0]["off"] is not None and 1 in counted and 2 not in counted
