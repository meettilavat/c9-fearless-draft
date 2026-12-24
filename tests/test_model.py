"""Draft model, simulator, planner and rosters."""
from datetime import timedelta

import numpy as np
import pytest

from fearless import planner, winners
from fearless.config import PROJECT_ROOT, ROLES
from fearless.data import DRAFT_ORDER, Store, draft_order, get_store
from fearless.draft import BAN_FEATURES, COMFORT_GAMES, PICK_FEATURES, DraftModel, DraftState, get_model, state_from_game
from fearless.rosters import Edits, apply_edits
from fearless.simulate import Lean, off_comfort, simulate

US, THEM = "t0", "t1"


@pytest.fixture(scope="module")
def model():
    return get_model(get_store())


# ---- draft order -------------------------------------------------------------------------------
def test_draft_order_follows_whoever_picks_first():
    blue, red = draft_order("blue"), draft_order("red")
    assert len(DRAFT_ORDER) == 20 and [a for a, _ in blue].count("ban") == 10
    assert blue[0] == ("ban", "blue") and blue[6] == ("pick", "blue") and blue[7] == blue[8] == ("pick", "red")
    assert blue[12] == ("ban", "red") and blue[19] == ("pick", "red")
    assert [(a, {"blue": "red", "red": "blue"}[s]) for a, s in blue] == red


def test_red_can_pick_first():
    state = DraftState(US, THEM, first="red")
    assert state.next_turn() == ("ban", "red")
    state = DraftState(US, THEM, [("ban", "red", "Azir")], {"Vi"}, first="red")
    assert state.next_turn() == ("ban", "blue") and state.unavailable() == {"Azir", "Vi"}


@pytest.mark.skipif(not (PROJECT_ROOT / "data" / "index.sqlite").exists(), reason="needs the licensed GRID data")
def test_real_drafts_follow_the_order():
    drafts = [g for g in Store(PROJECT_ROOT / "data" / "index.sqlite").valid_games if g.complete_draft]
    fits = [[(d.action, g.side_of(d.team_id)) for d in g.draft] == draft_order(g.first_side) for g in drafts]
    assert len(drafts) > 1500 and np.mean(fits) > 0.99
    assert {g.first_side for g in drafts if g.started_at.year == 2026} == {"blue", "red"}


# ---- model -------------------------------------------------------------------------------------
def test_past_only(model):
    """A model built for a day must not know anything from that day on."""
    store = get_store()
    day = store.valid_games[len(store.valid_games) // 2].started_at
    old = DraftModel(store, as_of=day)
    assert old.games and max(g.started_at for g in old.games) < day
    assert old.meta_games.total() == 10 * len(old.games) < model.meta_games.total()


def test_live_scores_match_the_trained_features(model):
    """The fast scorer used live and in simulations equals features times weights, which is what was trained."""
    games = [g for g in get_store().valid_games if g.complete_draft][-6:]
    for g in games:
        for step in range(20):
            state = state_from_game(g, step, {"Ahri"})
            action, names, X = model.features(state)
            z = X @ np.array([model.weights[action][k] for k in (PICK_FEATURES if action == "pick" else BAN_FEATURES)])
            p = np.exp((z - z.max()) / model.weights["temperature"][action])
            live = model.probabilities(state, *state.next_turn())
            assert np.allclose(p / p.sum(), live[[model.cidx[c] for c in names]])


@pytest.mark.parametrize("first", ["blue", "red"])
def test_predictions_leave_out_what_is_gone(model, first):
    favourite, second = [c for c, _ in model.predict(DraftState(US, THEM, first=first), top=2)]
    preds = dict(model.predict(DraftState(US, THEM, [("ban", first, favourite)], {second}, first), top=999))
    assert favourite not in preds and second not in preds and sum(preds.values()) == pytest.approx(1)


def test_every_pick_gets_its_own_role(model):
    for g in get_store().valid_games[-40:]:
        roles = model.assign_roles(g.blue, [p.champion for p in g.picks if p.team_id == g.blue])
        assert sorted(roles.values()) == sorted(ROLES)


# ---- line-ups and pools -------------------------------------------------------------------------
def test_coach_edits_change_the_pool_but_not_the_facts(model):
    pid = model.lineup[THEM]["mid"]
    known = {e.champion for e in model.pool(pid)}
    new = next(c for c in model.champions if model.role_dist[2, model.cidx[c]] > 0.5 and c not in known)
    most = model.pools(THEM, set())[2]["champions"][0]["champion"]
    m = apply_edits(model, Edits(pools={pid: {new: "ready", most: "off", "Not A Champion": "main"}}))
    pool = {c["champion"]: c for c in m.pools(THEM, set())[2]["champions"]}
    assert pool[new]["games"] == 0, "a coach's rating must not be shown as stage games"
    assert most not in pool and most in {c["champion"] for c in model.pools(THEM, set())[2]["champions"]}


def test_a_player_in_a_new_role_starts_with_an_unknown_pool(model):
    top = model.lineup[THEM]["top"]
    m = model.with_rosters({THEM: {"support": top}})
    assert m.role_swap(top, "support") and not m.view(THEM).known[4]
    entered = apply_edits(m, Edits(pools={top: {"Rell": "main"}}))
    assert entered.view(THEM).known[4] and [c["champion"] for c in entered.pools(THEM, set())[4]["champions"]] == ["Rell"]


def test_new_players_and_teams(model):
    m = apply_edits(model, Edits(lineups={THEM: {"bot": "new:Somebody"}}))
    row = planner.players(m, THEM)[3]
    assert (row["player"], row["known"], row["champions"]) == ("Somebody", False, [])


# ---- simulator ------------------------------------------------------------------------------------
@pytest.mark.parametrize("first", [None, "us", "them"])
def test_simulated_series_are_legal(model, first):
    gone = {"Azir", "Vi", "Jinx"}
    sim = simulate(model, US, THEM, games=5, runs=60, seed=3, gone=gone, first=first)
    for run in range(60):
        used = {model.cidx[c] for c in gone if c in model.cidx}
        for g in range(5):
            assert set(np.flatnonzero(sim.locked[g, run])) == used
            picks, bans = sim.played[:, g, run].ravel(), sim.bans[:, g, run].ravel()
            assert len({*picks, *bans}) == 20 and not used & {*picks, *bans}
            used |= set(picks)
        assert (np.diff(sim.we_picked_first[:, run].astype(int)) != 0).all(), "first pick alternates"
    assert first is None or sim.we_picked_first[0].all() == (first == "us")


def test_taking_champions_from_a_pool_pushes_the_player_off_it(model):
    pool = model.comfort(THEM)[0] * 2.0
    lean = Lean(np.tile(pool, (5, 1)), np.tile(pool, (5, 1)))
    normal, squeezed = (off_comfort(model, THEM, simulate(model, US, THEM, runs=300, lean=x).played[1])[2:, :, 0].mean() for x in (None, lean))
    assert squeezed > normal + 0.05


# ---- planner --------------------------------------------------------------------------------------
def test_plan_covers_the_rest_of_the_series(model):
    p = planner.plan(model, US, THEM, best_of=5, games_played=2, gone={"Ahri"}, runs=60)
    assert p["games"] == [3, 4, 5] == p["late"] and len(p["targets"]) == 5
    gain = [t["lean"] - t["normal"] + 0.1 * t["lean"] for t in p["targets"]]
    assert gain == sorted(gain, reverse=True)
    for t in p["targets"]:
        board = p["boards"][f"{t['role']}:lean"]
        pool = {c["champion"] for c in p["teams"][1]["players"][ROLES.index(t["role"])]["champions"]}
        assert np.shape(board["off"]) == (2, 3, 5) and {c for row in board["take"] for c, _ in row} <= pool - {"Ahri"}


@pytest.mark.parametrize(("best_of", "late"), [(1, [1]), (3, [2, 3]), (5, [3, 4, 5])])
def test_late_games(model, best_of, late):
    p = planner.plan(model, US, THEM, best_of=best_of, runs=40)
    assert p["late"] == late and len(p["boards"]["none"]["off"][0]) == best_of


def test_the_coachs_own_picks_end_up_in_the_plan(model):
    """Even a champion nobody plays, and without giving a second mid laner to another role."""
    mids = [c for c in model.champions if model.role_dist[2, model.cidx[c]] > 0.9]
    rare = min(mids, key=lambda c: model.presence[model.cidx[c]])
    top = max(mids, key=lambda c: model.presence[model.cidx[c]])
    lean = planner.make_lean(model, THEM, [0, 1], 5, wants={0: {"pick": [rare]}, 1: {"pick": [rare, top], "ban": ["Vi"]}})
    sim = simulate(model, US, THEM, 2, 300, lean=lean)
    rare, top, vi = (model.cidx[c] for c in (rare, top, "Vi"))
    got_it, again = ((game == rare).any(1) for game in sim.played[0])
    assert got_it.mean() > 0.9 and not (got_it & again).any(), "picked in game 1, so gone in game 2"
    assert (sim.bans[0, 1] == vi).any(1).mean() > 0.6
    both = simulate(model, US, THEM, 1, 300, lean=planner.make_lean(model, THEM, [0], 5, wants={0: {"pick": [mids[0], mids[1]]}})).played[0, 0]
    assert ((both == model.cidx[mids[0]]).any(1) & (both == model.cidx[mids[1]]).any(1)).mean() < 0.1


# ---- what the draft says about winning --------------------------------------------------------------
def test_winner_study_uses_earlier_games_only():
    X, y, when = winners.table(get_store())
    assert list(when) == sorted(when) and set(y) == {0, 1}
    assert (X[0, 3:] == 0).all(), "the first game has no history to go on"
    study = winners.study(get_store(), (get_store().latest_date - timedelta(days=120)).date().isoformat())
    assert 0.4 < study["strength"]["accuracy"] < 0.9 and study["games"] > 50


def test_comfort_needs_three_games_in_a_fitting_role(model):
    games, comfort = model.view(US).games, model.comfort(US)
    assert comfort.any() and (games[comfort] >= COMFORT_GAMES).all() and (model.role_dist[comfort] > 0.15).all()
