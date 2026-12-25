"""The whole league at a glance, and what a scouting report calls out about a team."""
import random
import shutil
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from statistics import fmean, mean

import pytest
from fastapi.testclient import TestClient

from fearless import api, league, scouting
from fearless.config import INDEX_PATH
from fearless.data import Game, Store, get_store
from fearless.draft import get_model

client = TestClient(api.app)
START = datetime(2026, 1, 10, 18, tzinfo=timezone.utc)


def ask(path: str, **question) -> dict:
    r = client.post(path, json=question)
    assert r.status_code == 200, r.text
    return r.json()


class Record:
    """Who played where and when, without drafts. Each event is (its name, first day, games, teams that take turns)."""
    team_league = Store.team_league

    def __init__(self, *events):
        self.valid_games, self.games_by_team = [], defaultdict(list)
        for name, first, count, teams in events:
            for i in range(count):
                blue, red = teams[i % len(teams)], teams[(i + 1) % len(teams)]
                g = Game(f"{name} {i}", f"{name} {i}", 1, True, "", START + timedelta(days=first + i // 4), blue, red, blue, name)
                self.valid_games.append(g)
        self.valid_games.sort(key=lambda g: g.started_at)
        for g in self.valid_games:
            for t in (g.blue, g.red):
                self.games_by_team[t].append(g)


def test_a_team_belongs_to_the_league_it_plays_most_in():
    seen = Record(("North - Spring 2026", 0, 60, ["t0", "t1"]), ("Worlds - 2026", 100, 40, ["t0", "t9"]))
    assert seen.team_league("t0") == "North", "its last game was at Worlds, but most games weren't"
    assert seen.team_league("nobody") == ""
    moved = Record(("South - Spring 2024", -700, 90, ["t0", "t1"]), ("North - Spring 2026", 0, 30, ["t0", "t2"]))
    assert moved.team_league("t0") == "North", "what counts is the last year, however long they were somewhere else"
    renamed = Record(("LTA North - Split 3 2025", -160, 40, ["t0", "t1", "t2"]), ("KeSPA Cup - 2025", -40, 50, ["t0", "t1"]),
                     ("LCS - Lock-In 2026", 0, 40, ["t0", "t1"]))
    assert renamed.team_league("t0") == "LCS" == renamed.team_league("t2"), "one league under two names"


def test_the_league_is_whoever_plays_in_it_now():
    model = get_model(get_store())
    seen = Record(("North - Spring 2026", 0, 100, ["t0", "t1", "t2", "t3", "t4"]),  # t4 folds after this one
                  ("North - Summer 2026", 100, 60, ["t0", "t1", "t2", "t3"]),  # t3 is out after this one, but not gone
                  ("North - Finals 2026", 190, 60, ["t0", "t1", "t2"]), ("North - Finals 2026", 200, 9, ["t0", "t8"]),  # t8 is a guest
                  ("North - 2027 Promotion Tournament", 210, 40, ["t3", "t5"]),  # t5 wants to get in
                  ("South - Summer 2026", 140, 60, ["t6", "t7"]), ("Worlds - 2026", 220, 20, ["t0", "t6"]))
    r = league.rivals(seen, model, {}, "t0")
    assert (r["league"], r["season"]) == ("North", None) and {t["id"] for t in r["teams"]} == {"t1", "t2", "t3"}
    assert [t["name"] for t in league.rivals(seen, model, {}, "t6")["teams"]] == [model.team_name("t7")]
    assert all(league.rivals(seen, model, {}, t)["teams"] == [] for t in ("t4", "t5", "t8", "t9")), "they aren't in a league"

    reported = {t: {"season": "North 2027"} for t in ("t1", "t2", "t8")}  # t8 is new, t0 and t3 are out
    for us, others in (("t1", {"t2", "t8"}), ("t8", {"t1", "t2"}), ("t0", set())):
        r = league.rivals(seen, model, reported, us)
        assert (r["league"], r["season"], {t["id"] for t in r["teams"]}) == ("North", "North 2027", others)
    r = league.rivals(seen, model, reported, "t6")
    assert r["season"] is None and len(r["teams"]) == 1, "another league keeps the line-ups from its last matches"


@pytest.fixture(scope="module")
def everyone() -> dict:
    return ask("/api/league", us="t0", best_of=3)


def test_the_team_with_the_smallest_pool_is_asked_about_first(everyone):
    assert everyone["league"] == "Demo League" and len(everyone["teams"]) == 9 and "t0" not in [t["id"] for t in everyone["teams"]]
    m = get_model(get_store())
    smallest = [min(len(p["champions"]) for p in m.pools(t["id"], set())) for t in everyone["teams"]]
    assert smallest == sorted(smallest)


def test_a_row_says_what_the_plan_says(everyone):
    us, them = "t0", everyone["teams"][0]["id"]
    row = ask("/api/league/row", us=us, them=them, best_of=3)
    # What the Plan page asks when nothing has been changed. The row has already worked it out.
    began = len(api._ANSWERS)
    plan = ask("/api/plan", us=us, them=them, best_of=3, played=[], wants={}, first=None, edits={"lineups": {}, "pools": {}})
    assert len(api._ANSWERS) == began, "it was asked the same question"
    most_exposed = sorted(plan["targets"], key=lambda t: -t["lean"])
    assert [(t["role"], t["normal"], t["lean"]) for t in row["targets"]] == [(t["role"], t["normal"], t["lean"]) for t in most_exposed]
    assert row["best"] == plan["targets"][0]["role"], "whom the Plan page chooses by itself"
    names = {p["role"]: p["player"] for p in plan["teams"][1]["players"]}
    assert all(t["player"] == names[t["role"]] for t in row["targets"]) and row["late"] == plan["late"] and row["runs"] == plan["runs"]
    assert len(row["take"]) == 3 and [[c] for c in row["take"]] == [[c for c, _ in game] for game in plan["boards"][f"{row['targets'][0]['role']}:lean"]["take"]]


def test_a_row_names_the_most_exposed_player_even_if_the_plan_suggests_another():
    """Somebody who would run out anyway is still the first to run out."""
    players = [{"role": role, "player": name, "known": True, "stage_games": 60} for role, name in (("bot", "Bo"), ("support", "Su"))]
    targets = [{"role": "support", "normal": 0.35, "lean": 0.75, "order": [{"champion": "Karma"}]},
               {"role": "bot", "normal": 0.72, "lean": 0.96, "order": [{"champion": c} for c in ("Ezreal", "Caitlyn", "Jinx", "Vayne")]}]
    row = league.row({"teams": [None, {"id": "t9", "name": "Them", "players": players}], "late": [3, 4, 5], "runs": 9, "targets": targets})
    assert [t["player"] for t in row["targets"]] == ["Bo", "Su"] and row["best"] == "support" and row["take"] == ["Ezreal", "Caitlyn", "Jinx"]


def test_a_changed_pool_changes_the_row(everyone):
    them = everyone["teams"][0]["id"]
    before = ask("/api/league/row", us="t0", them=them, best_of=3)
    target = before["targets"][0]
    player = get_model(get_store()).lineup[them][target["role"]]
    pool = [c["champion"] for c in client.get(f"/api/players/{player}").json()["champions"]]
    edits = {"lineups": {}, "pools": {player: dict.fromkeys(pool, "off")}}
    after = ask("/api/league/row", us="t0", them=them, best_of=3, edits=edits)
    assert [u["role"] for u in after["unknown"]] == [target["role"]], "a player who plays nothing we know of can't be a target"
    assert target["role"] not in [t["role"] for t in after["targets"]]


def test_the_league_looks_back_at_us(everyone):
    ours = ask("/api/league/ours", us="t0", best_of=3)
    plans = [ask("/api/plan", us=t["id"], them="t0", best_of=3) for t in everyone["teams"]]
    assert ours["opponents"] == 9 and [p["lean"] for p in ours["players"]] == sorted((p["lean"] for p in ours["players"]), reverse=True)
    for p in ours["players"]:  # from fewer simulated series than those plans
        assert p["lean"] == pytest.approx(mean(next(t["lean"] for t in plan["targets"] if t["role"] == p["role"]) for plan in plans), abs=0.03)
    most = ours["players"][0]
    first = next(t["order"][0]["champion"] for t in plans[0]["targets"] if t["role"] == most["role"])
    without = ask("/api/league/ours", us="t0", best_of=3, edits={"disabled": [first]})
    assert next(p["lean"] for p in without["players"] if p["role"] == most["role"]) > most["lean"] + 0.02, "one champion less to fall back on"
    nobody = {"targets": [], "late": [3]}
    assert league.ours([nobody]) == {"opponents": 0, "late": [], "players": []}, "nobody knows what we can play"


def test_mistakes_are_refused():
    for path, question, status in (("/api/league", {"us": "nobody"}, 404), ("/api/league/ours", {"us": "nobody"}, 404),
                                   ("/api/league/row", {"us": "t0", "them": "t0"}, 400), ("/api/league/row", {"us": "t0", "them": "nobody"}, 404)):
        assert client.post(path, json=question).status_code == status, path


# ---- the scouting report --------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sides() -> dict:
    """What each team did in every game of the made-up league, by series and team."""
    store, out = get_store(), defaultdict(list)
    for g in store.valid_games:
        for t in (g.blue, g.red):
            out[g.series_id, t].append(scouting._side(store, g.game_id, t))
    return out


def fake_team(sides: dict, rng: random.Random, games: int) -> tuple[list[dict], list[dict]]:
    """A random side of random series until there are enough games, and everybody else."""
    series, mine = sorted({s for s, _ in sides}), {}
    for s in rng.sample(series, len(series)):
        if sum(map(len, mine.values())) < games:
            key = rng.choice([k for k in sides if k[0] == s])
            mine[key] = sides[key]
    return [r for rows in mine.values() for r in rows], [r for key, rows in sides.items() if key not in mine for r in rows]


def called_out(ours: list[dict], others: list[dict]) -> list[str]:
    return [s["text"] for s in scouting.standouts([], scouting.draft_habits(ours, others), ours, others)]


@pytest.mark.parametrize("games", (10, 20, 50))
def test_nothing_stands_out_about_a_team_without_habits(sides, games):
    rng = random.Random(games)
    found = [called_out(*fake_team(sides, rng, games)) for _ in range(40)]
    assert sum(map(len, found)) <= 4, found


def test_a_habit_stands_out(sides):
    ours, others = fake_team(sides, random.Random(1), 50)
    banned = [{**r, "bans": ["Teemo", *r["bans"][1:]]} if i % 2 else r for i, r in enumerate(ours)]
    assert "They keep banning Teemo." in called_out(banned, others)
    assert "They keep banning Teemo." not in called_out(banned[:8], others), "eight games are too few to tell"
    longest = sorted({r["series"] for r in ours}, key=lambda s: sum(r["series"] == s for r in ours))[-4:]
    stubborn = [{**r, "bans": ["Teemo", *r["bans"][1:]]} if r["series"] in longest else r for r in ours]
    assert sum("Teemo" in r["bans"] for r in stubborn) >= 0.2 * len(ours)
    assert "They keep banning Teemo." not in called_out(stubborn, others), "in every game of four series, and never again"


def test_what_is_usual_depends_on_the_event():
    def rows(event: str, team: str, games: int, share: float) -> list[dict]:
        return [{"series": (f"{event} {i // 3}", team), "event": event, "x": i % 10 < 10 * share} for i in range(games)]
    ours = rows("Spring", "us", 30, 0.1) + rows("Worlds", "us", 10, 0.7)
    others = rows("Spring", "them", 60, 0.1) + rows("Worlds", "them", 200, 0.7)
    theirs, usual, z, games = scouting.next_to(ours, others, lambda r: r["x"])
    assert (theirs, usual, games) == pytest.approx((0.25, 0.25, 40)) and abs(z) < 0.01, "most games of the others were at Worlds, most of ours weren't"


def test_a_champion_opponents_ban_comes_with_its_player():
    ban = {"champion": "Teemo", "games": 20, "rate": 0.4, "others": 0.05, "z": 6.0, "unusual": True}
    draft = {"picks": [], "bans": [ban], "banned_against": [ban], "last_pick_roles": {}}
    five = [{"player": "Pip", "role": "top", "role_swap": False, "known": True, "depth": 9, "joined": False,
             "champions": [{"champion": "Teemo", "games": 12, "wins": 6}]}]
    plays, bans = scouting.standouts(five, draft, [], [])
    assert plays["text"] == "Opponents ban Teemo against them." and plays["detail"] == "40% of games, others 5%. Pip has played it 12 times on stage."
    assert bans["detail"] == "40% of games, others 5%."
    for now, whose in (({"joined": True}, "Pip, who joined later, has played it 12 times on stage."), ({"champions": []}, "Nobody in the line-up plays it now.")):
        five[0] |= now
        bans, plays = scouting.standouts(five, draft, [], [])
        assert bans["text"] == "They keep banning Teemo." and plays["detail"].endswith(whose), "it was about somebody who has left, so it can wait"


def test_players_who_share_a_fact_share_a_line():
    def player(name: str, role: str, depth: int, swap: bool = False) -> dict:
        return {"player": name, "role": role, "depth": depth, "known": depth > 0, "role_swap": swap, "usual": ("jungle", 40), "champions": []}

    def lines(*five: dict) -> list[tuple[str, str]]:
        return [(s["text"], s["detail"]) for s in scouting.standouts(list(five), None, [], [])]
    assert lines(player("Ada", "top", 5), player("Bo", "jungle", 7), player("Cy", "mid", 2), player("Di", "bot", 0), player("Ed", "support", 6)) == [
        ("Cy, Ada, and Ed have thin pools.", "Champions with three or more stage games: Cy 2, Ada 5, Ed 6."),
        ("Di is an unknown at bot.", "Fewer than three stage games on any champion in the data.")]
    assert [text for text, _ in lines(player("Ada", "top", 1), player("Cy", "mid", 0), player("Di", "bot", 0), player("Ed", "support", 0, True))] == [
        "Ed is new to support.", "Ada has a thin pool at top.", "Cy and Di are unknowns."]


def test_a_report_without_gold_and_objectives_says_nothing_about_them(tmp_path):
    """The public record has neither."""
    bare = tmp_path / "bare.sqlite"
    shutil.copy(INDEX_PATH, bare)
    with closing(sqlite3.connect(bare)) as db:
        for table in ("team_games", "objectives", "snapshots"):
            db.execute(f"DELETE FROM {table}")
        db.commit()
    known, unknown = get_store(), Store(bare)
    full, less = ([scouting.report(s, get_model(s), t) for t in s.teams] for s in (known, unknown))
    for a, b in zip(full, less, strict=True):
        assert [s for s in a.pop("standouts") if s["kind"] != "map"] == b.pop("standouts") and a == b, "everything else is counted from the drafts"
    ours, others = ([{**r, "gold": gold + 50 * (i % 5)} for i, r in enumerate(rows)] for rows, gold in
                    zip(([{"series": (s, "t0"), "event": "e", "game": 1, "before": [], "took": {}} for s in range(20)],
                         [{"series": (s, "t1"), "event": "e", "game": 1, "before": [], "took": {}} for s in range(20)]), (900, -900)))
    nothing = {"picks": [], "bans": [], "banned_against": [], "last_pick_roles": {}}
    assert [s["text"] for s in scouting.standouts([], nothing, ours, others)] == ["They are ahead by 15 minutes."]
