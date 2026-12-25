"""What the match data can't know, laid over the made-up league: line-ups and pools from public reports, disabled champions,
and champions nobody has brought to stage."""
import json
from typing import get_type_hints

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from fearless import api, planner, practice, rosters
from fearless.config import ROLES
from fearless.data import get_store
from fearless.draft import DraftState, get_model
from fearless.rosters import Edits, apply_edits
from fearless.simulate import simulate

NEW = "Teemo"  # nobody plays Teemo in the made-up league


@pytest.fixture(scope="module")
def model():
    return get_model(get_store())


@pytest.fixture(scope="module")
def teams(model):
    return list(model.lineup)[:2]


@pytest.fixture(scope="module")
def star(model):
    """The champion teams use most."""
    return model.champions[int(model.presence.argmax())]


def reported(tmp_path, model, team, lineup, pools):
    path = tmp_path / "rosters.json"
    path.write_text(json.dumps({
        "season": "Next year", "checked": "2027-01-01",
        "teams": {team: {"status": "announced", "source": "https://example.com", "lineup": lineup}},
        "pools": {p: {"source": "https://example.com", "about": "", "games": games} for p, games in pools.items()}}))
    return rosters.with_reported_rosters(model, path)


def test_a_sourced_pool_is_combined_with_the_games_in_the_data(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    player = model.lineup[team]["top"]
    name = model.player_name[player]
    most, *_, least = model.pool(player)
    more = sum(e.games for e in model.pool(player)) + 5
    m, info = reported(tmp_path, model, model.team_name(team), {"top": name},
                       {name: {most.champion: more, least.champion: 0, "Not A Champion": 9}})
    pool = m.player_pool[player]
    assert pool[most.champion].games == more  # the public count is higher
    assert pool[least.champion].games == least.games  # the data has more
    assert set(pool) == set(model.player_pool[player])  # nothing lost, nothing unknown added
    assert info[team]["returning"] == 1


def test_a_new_player_gets_only_the_sourced_pool(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    m, info = reported(tmp_path, model, model.team_name(team), {"mid": "Somebody New"}, {"Somebody New": {"Ahri": 7, "Azir": 2}})
    pid = m.lineup[team]["mid"]
    assert pid == "new:Somebody New" and {c: e.games for c, e in m.player_pool[pid].items()} == {"Ahri": 7, "Azir": 2}
    assert m.pools(team, set())[2]["champions"] == [{"champion": "Ahri", "games": 7, "wins": 0, "gone": False}]
    assert info[team]["returning"] == 0


def test_games_in_another_role_dont_count(tmp_path):
    model = get_model(get_store())
    team = next(iter(model.lineup))
    name = model.player_name[model.lineup[team]["top"]]
    m, _ = reported(tmp_path, model, model.team_name(team), {"support": name}, {name: {"Leona": 4}})
    assert set(m.player_pool[model.lineup[team]["top"]]) == {"Leona"}


# ---- disabled champions -----------------------------------------------------------------------------
def places(x, champion, path=()):
    """Where a champion turns up in an answer of the API."""
    if x == champion:
        yield path
    for key, inner in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        if key == champion:
            yield *path, key
        yield from places(inner, champion, (*path, key))


def test_no_page_expects_or_suggests_a_disabled_champion(model, teams, star):
    """Asks everything the app can ask with a coach's changes, so a new endpoint is covered as soon as there is one."""
    client, seen, others = TestClient(api.app), 0, [c for c in model.champions if c != star]
    known = {"us": teams[0], "them": teams[1], "role": "mid", "first": "us", "game": {"us": others[:5], "them": others[5:10]},
             "begins": "us", "champions": [star, *others[:3]]}  # the draft room has a test of its own for these two
    asks = [(route.path, body.model_fields) for route in api.app.routes if route.path.startswith("/api/")
            for body in get_type_hints(route.endpoint).values() if "edits" in getattr(body, "model_fields", ())]
    for path, fields in asks:
        if path == "/api/scout":
            continue  # the report counts matches from when it was still allowed
        request = {name: known[name] for name, field in fields.items() if field.is_required()}
        usual, without = (client.post(path, json={**request, "edits": {"disabled": off}}).json() for off in ([], [star]))
        seen += any(True for _ in places(usual, star))
        for place in places(without, star):  # it still belongs to somebody's pool, where it's struck out
            assert "champions" in place or "gone_by" in place, f"{path} has {star} at {place}"
    assert len(asks) >= 4 and seen > 1


def test_a_disabled_champion_is_gone_from_the_first_game_on(model, teams, star):
    us, them = teams
    usual, without = (api.series_plan(api.PlanRequest(us=us, them=them, edits=Edits(disabled=off))) for off in ([], [star]))
    has = model.comfort(them)[:, model.cidx[star]]
    assert has.any()
    for r in np.flatnonzero(has):
        assert without["boards"]["none"]["gone_by"][1][r][star] == [1.0] * 5
        assert without["boards"]["none"]["left"][1][0][r] == usual["boards"]["none"]["left"][1][0][r] - 1
    draft = api.draft(api.DraftRequest(us=us, them=them, planned=[star], edits=Edits(disabled=[star])))
    assert all(c["gone"] == (c["champion"] == star) for row in draft["pools"]["them"] for c in row["champions"])


def test_the_plan_goes_on_without_a_champion_we_were_going_to_take(teams):
    """It leaves the target's list, and what we take and ban, even if the coach still has it in the plan."""
    us, them = teams
    best = api.series_plan(api.PlanRequest(us=us, them=them))["targets"][0]
    first, *others = [c["champion"] for c in best["order"]]
    plan = api.series_plan(api.PlanRequest(us=us, them=them, wants={1: {"pick": [first]}, 3: {"ban": [first]}}, edits=Edits(disabled=[first])))
    order = [c["champion"] for t in plan["targets"] if t["role"] == best["role"] for c in t["order"]]
    assert set(order) == set(others)
    for strength in ("lean", "commit"):
        board = plan["boards"][f"{best['role']}:{strength}"]
        assert [take[0][0] for take in board["take"]] == order[:5], "one of the others in every game, the first one as well"
        assert all(len(ban) == 3 and first not in [c for c, _ in ban] for ban in board["ban"])


def test_a_game_from_before_it_was_disabled_still_counts(model, teams, star):
    five = [star, *(c for c in model.champions if c != star)][:5]
    p = api.series_plan(api.PlanRequest(us=teams[0], them=teams[1], played=[{"us": five, "them": []}], edits=Edits(disabled=[star])))
    assert star in p["played"][0]["us"].values()


def test_whoever_simulates_with_the_coachs_model_never_sees_it(model, teams, star):
    """Even without passing it on as gone, and even if the plan still has it."""
    m = apply_edits(model, Edits(disabled=[star]))
    i = m.cidx[star]
    plan = planner.make_lean(m, [0, 1, 2], {g: {"pick": [star], "ban": [star]} for g in range(3)})
    usual, sim = simulate(model, *teams, games=3, runs=200, seed=1), simulate(m, *teams, games=3, runs=200, seed=1, lean=plan)
    assert (usual.played == i).any() and (usual.bans == i).any()
    assert not (sim.played == i).any() and not (sim.bans == i).any()
    start = DraftState(*teams)
    assert m.probabilities(start, "pick", "blue")[i] == 0 < model.probabilities(start, "pick", "blue")[i], "the original keeps it"


# ---- champions nobody has brought to stage ------------------------------------------------------------
@pytest.mark.parametrize("side", [0, 1])
def test_a_champion_nobody_has_played_is_usable_once_a_player_has_it(model, teams, side):
    assert NEW not in model.cidx
    player = model.lineup[teams[side]]["jungle"]
    m = apply_edits(model, Edits(pools={player: {NEW: "ready"}}))
    i = m.cidx[NEW]
    assert m.role_dist[:, i].tolist() == [0, 1, 0, 0, 0] and m.comfort(teams[side])[1, i] and not m.comfort(teams[1 - side])[:, i].any()
    row = m.pools(teams[side], set())[1]["champions"]
    assert {"champion": NEW, "games": 0, "wins": 0, "gone": False} in row, "no stage games, and the app says so"

    # left alone, hardly anybody goes for it: no team has. In a plan it is taken, by the player who has it
    alone = simulate(m, *teams, games=3, runs=400, seed=1)
    assert (alone.played == i).any((1, 3)).mean() < 0.05
    if side == 0:
        sim = simulate(m, *teams, games=3, runs=400, seed=1, lean=planner.make_lean(m, [0, 1, 2], {1: {"pick": [NEW]}}))
        assert (sim.played[0, 1, :, 1] == i).mean() > 0.9 and not (np.delete(sim.played[0, 1], 1, axis=1) == i).any()

    # and in a live draft it takes its role
    state = DraftState(*teams, [("ban", s, c) for s, c in zip(("blue", "red") * 3, model.champions)] + [("pick", ("blue", "red")[side], NEW)])
    assert m.assign_roles(teams[side], [NEW]) == {NEW: "jungle"} and m._open(state, ("blue", "red")[side]) == 0b11101


def test_plan_and_practice_count_it_as_a_comfort_champion(model, teams):
    us, them = teams
    edits = Edits(pools={model.lineup[us]["top"]: {NEW: "main"}, model.lineup[them]["mid"]: {NEW: "ready"}})
    usual, plan = (api.series_plan(api.PlanRequest(us=us, them=them, wants={2: {"pick": [NEW]}}, edits=e)) for e in (Edits(), edits))
    ours, theirs = (plan["boards"]["none"]["left"][t][0] for t in (0, 1))
    assert ours[0] == usual["boards"]["none"]["left"][0][0][0] + 1 and theirs[2] == usual["boards"]["none"]["left"][1][0][2] + 1
    assert plan["boards"]["none"]["likely"][0][1][0][0][0] == NEW, "it's what our top laner plays in game 2"
    top = next(p for p in api.what_to_practice(api.PlanRequest(us=us, them=them, edits=edits))["players"] if p["role"] == "top")
    assert top["comfort"] == len(model.pools(us, set())[0]["champions"]) + 1 and NEW not in [c["champion"] for c in top["learn"]]


def test_its_role_comes_from_the_players_who_have_it(model, teams):
    us, them = (model.lineup[t] for t in teams)
    m = apply_edits(model, Edits(pools={us["top"]: {NEW: "main"}, them["mid"]: {NEW: "ready"}, us["bot"]: {NEW: "off"}, "new:Nobody": {NEW: "main"}}))
    assert m.role_dist[:, m.cidx[NEW]].tolist() == [0.5, 0, 0.5, 0, 0]
    assert m.assign_roles(teams[0], [NEW]) == {NEW: "top"} and m.assign_roles(teams[1], [NEW]) == {NEW: "mid"}
    for level, player in (("off", us["bot"]), ("main", "new:Nobody")):  # somebody who won't play it, or who doesn't play at all
        assert NEW not in apply_edits(model, Edits(pools={player: {NEW: level}})).cidx


def test_a_missed_ban_is_never_a_ban_of_the_new_champion(model, teams):
    m = apply_edits(model, Edits(pools={model.lineup[teams[0]]["top"]: {NEW: "ready"}}))
    plan = planner.make_lean(m, [0], {0: {"pick": [NEW]}})
    sim = simulate(m, *teams, games=1, runs=200, seed=1, lean=plan, first="us", drafted=["", "", ""])
    assert (sim.played[0, 0, :, 0] == m.cidx[NEW]).mean() > 0.9


def test_disabled_and_new_at_once(model, teams):
    """A new champion often isn't allowed on stage right away. Learning something for next week doesn't change that."""
    m = apply_edits(model, Edits(pools={model.lineup[teams[0]]["top"]: {NEW: "main"}}, disabled=[NEW]))
    later = practice.learn(m, teams[0], {2: ["Azir"]})
    assert later.disabled == {NEW} and NEW in later.cidx and later.comfort(teams[0])[0, later.cidx[NEW]]
    plan = planner.make_lean(later, [0], {0: {"pick": [NEW]}})
    assert not (simulate(later, *teams, games=1, runs=200, lean=plan).played == later.cidx[NEW]).any()


def test_a_coachs_changes_leave_the_shared_model_alone(model, teams, star):
    """Every request gets a light copy, and the copies share their arrays. Here a copy that writes to one fails on the spot."""
    def arrays(x):
        return [x] if isinstance(x, np.ndarray) else [a for inner in x.values() for a in arrays(inner)] if isinstance(x, dict) else []
    tops = [model.lineup[t]["top"] for t in teams]
    shared, before = arrays(vars(model)), repr([model.champions, model.disabled, *(model.player_pool[p] for p in tops)])
    edits = Edits(pools={p: {NEW: "main", star: "off"} for p in tops}, disabled=[star])
    for x in shared:
        x.setflags(write=False)
    try:
        api.series_plan(api.PlanRequest(us=teams[0], them=teams[1], edits=edits))
        api.what_to_practice(api.PlanRequest(us=teams[0], them=teams[1], best_of=3, edits=edits))
    finally:
        for x in shared:
            x.setflags(write=True)
    assert len(shared) > 5 and repr([model.champions, model.disabled, *(model.player_pool[p] for p in tops)]) == before


def test_without_either_the_model_is_the_one_from_the_data(model, teams):
    assert apply_edits(model, Edits()) is model and model.with_champions({}) is model
    known = apply_edits(model, Edits(pools={model.lineup[teams[0]]["top"]: {"Ornn": "main"}}))
    assert known.champions is model.champions and known.role_dist is model.role_dist


def test_a_request_cant_fill_the_memory_with_made_up_names(model, teams):
    pool = {f"Champion {i}": "main" for i in range(500)}
    m = apply_edits(model, Edits(pools={model.lineup[teams[0]]["top"]: pool}))
    assert len(m.champions) == len(model.champions) + rosters.MOST_NEW and m.view(teams[0]).games.shape == (len(ROLES), len(m.champions))
    with pytest.raises(ValidationError):
        Edits(disabled=list(pool))


@pytest.mark.parametrize("level", ["main", "ready"])
def test_a_coachs_word_counts_for_a_role_the_champion_is_never_played_in(model, teams, level):
    us, them = teams
    support, r = model.lineup[them]["support"], ROLES.index("support")
    new = [c for i, c in enumerate(model.champions) if model.role_dist[r, i] < 0.15 and not model.player_pool[support].get(c)][:3]
    before, m = model.comfort(them)[r].sum(), apply_edits(model, Edits(pools={support: dict.fromkeys(new, level)}))
    assert m.comfort(them)[r].sum() == before + len(new) == before + 3
    assert np.allclose(m.role_dist.sum(0), 1)
    sim = simulate(m, us, them, games=5, runs=400, seed=1)
    ours = [m.cidx[c] for c in new]
    assert np.isin(sim.played[1][..., r], ours).any()  # and they get to play it
    assert not np.isin(simulate(model, us, them, games=5, runs=400, seed=1).played[1][..., r], ours).sum() > np.isin(sim.played[1][..., r], ours).sum()


def test_a_replay_calls_the_same_champions_off_comfort_as_the_plan(model, teams):
    team = teams[0]
    for r, role in enumerate(ROLES):
        player = model.lineup[team][role]
        assert [not model.off_comfort(player, role, c) for c in model.champions] == model.comfort(team)[r].tolist()


def test_a_player_the_coach_has_moved_counts_where_they_moved(model, teams):
    """A mid laner who now plays bot, with a champion of their own that nobody has brought to stage."""
    us, _ = teams
    mid = model.lineup[us]["mid"]
    m = apply_edits(model, Edits(lineups={us: {"bot": mid}}, pools={mid: {NEW: "main"}}))
    assert m.role_dist[ROLES.index("bot"), m.cidx[NEW]] == 1
