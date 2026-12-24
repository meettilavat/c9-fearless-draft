"""Evidence from real series and past meetings, on the made-up league and small invented tables."""
import json
from datetime import timedelta

import numpy as np
import pytest
from compression import zstd
from fastapi.testclient import TestClient

from fearless import evidence, meetings
from fearless.api import app
from fearless.config import ROLES
from fearless.data import Store, get_store
from fearless.draft import COMFORT_GAMES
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
    assert c["gap"] == .55 and c["took"] == 3.5 and (c["took_normal"], c["took_lean"]) == (2, 3)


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
    e = client.get("/api/evidence").json()
    none, _, two, _ = e["taken"]["levels"]
    assert two["happened"] > 1.3 * none["happened"], "it's the other team's picks that do it"
    assert all(s["happened"]["z"] > 3 for s in (e["taken"], *e["seasons"].values())), "in both seasons"
    assert all(abs(b["said"] - b["happened"]) < 0.06 for b in e["taken"]["levels"]), "the app has the size right"
    other, theirs = e["placebo"]["lane_champion_not_theirs"], e["placebo"]["lane_champion_of_theirs"]
    assert other["points"] < min(2 * other["error"], theirs["points"] / 3), "champions they don't play didn't push them off comfort"
    c = e["calls"]
    assert c["plans"] > 500 and abs(c["gap"]) < max(3 * c["error"], .03), "the forecasts hold for the player it tells you to go after"
    assert abs(e["pool_left_and_winning"]["z"]) < 2, "teams with more champions left didn't clearly win more"
    lane = e["gold_in_lane"]["minute_15"]
    assert abs(lane["gold"]) < 2 * lane["error"] < 0.1 * lane["typical_gap"], "off comfort cost nothing in lane"
    assert abs(e["focus"]["happened"] - e["focus"]["normal"]) < 3 * e["focus"]["error"], "nobody goes after one player yet"
    jungle = e["map_habits"]["jungle_2026"]
    assert jungle["spread_players"] < jungle["spread_games"] / 3, "a jungler's habit is hard to see"
    won = client.get("/api/proof").json()["winners"]["effects"]
    assert won["season"]["comfort"]["z"] > 2 > won["all_games"]["comfort"]["z"], "they won less this season, over both it could be luck"
