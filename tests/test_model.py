"""Draft model, simulator, planner and rosters."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from fearless import api, backtest, draft, planner, train, winners
from fearless.config import PROJECT_ROOT, ROLES, shipped
from fearless.data import DRAFT_ORDER, DraftAction, Game, Store, draft_order, get_store
from fearless.draft import (BAN_FEATURES, COMFORT_GAMES, PICK_FEATURES, DraftModel, DraftState, ban_memory, bans_before,
                            fearless_locks_before, get_model, state_from_game)
from fearless.rosters import Edits, apply_edits
from fearless.simulate import BLOCK, Lean, _luck, off_comfort, simulate
from fearless.walk import is_fearless, match_days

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
    nothing_later = DraftModel(SimpleNamespace(valid_games=old.games), as_of=day)
    for state in (DraftState(US, THEM), DraftState(US, THEM, [("ban", "blue", "Vi")] + [("ban", "red", "Azir")] * 5)):
        assert nothing_later.predict(state) == old.predict(state)


def some_draft(model, rng) -> DraftState:
    """Any draft at any step: random picks and bans, champions gone, a missed ban here and there, bans of earlier games."""
    names, first = rng.permutation(model.champions).tolist(), ["blue", "red"][rng.integers(2)]
    gone = {names.pop() for _ in range(10 * rng.integers(3))}
    actions = [(action, side, "" if action == "ban" and rng.random() < 0.1 else names.pop())
               for action, side in draft_order(first)[:rng.integers(20)]]
    earlier = [{team: rng.permutation(model.champions)[:5].tolist() for team in (US, THEM)} for _ in range(rng.integers(3))]
    return DraftState(US, THEM, actions, gone, first, ban_memory(earlier))


def test_the_score_tables_match_the_trained_features(model):
    """The tables that live drafts and simulations read equal features times weights, which is what was trained."""
    rng = np.random.default_rng(1)
    for _ in range(300):
        state = some_draft(model, rng)
        action, names, X = model.features(state)
        z = X @ np.array([model.weights[action][k] for k in (PICK_FEATURES if action == "pick" else BAN_FEATURES)])
        p = np.exp((z - z.max()) / model.heat(state, action))
        live = model.probabilities(state, *state.next_turn())
        assert np.allclose(p / p.sum(), live[[model.cidx[c] for c in names]], rtol=1e-9) and live.sum() == pytest.approx(1)


def test_bans_of_earlier_games_count(model):
    """Full weight for the game before, half for the ones before that."""
    assert ban_memory([{US: ["Vi", "Azir"]}, {US: ["Vi", ""], THEM: ["Jinx"]}]) == {US: {"Vi": 1, "Azir": 0.5}, THEM: {"Jinx": 1}}
    store = get_store()
    one, two = next(s.games[:2] for s in store.series.values() if len(s.games) > 2)
    assert bans_before(store, one) == {}
    assert bans_before(store, two)[one.blue] == {d.champion: 1 for d in one.draft if d.action == "ban" and d.team_id == one.blue}
    fresh, again = (model.probabilities(DraftState(US, THEM, past_bans=past), "ban", "blue")[model.cidx["Vi"]]
                    for past in ({}, ban_memory([{US: ["Vi"]}])))
    assert again > 1.5 * fresh


def test_the_app_passes_on_earlier_bans():
    them_first = {"us": US, "them": THEM, "us_side": "red"}
    fresh = {a["champion"]: a["probability"] for a in api.draft(api.DraftRequest(**them_first))["predicted"]}
    champion = list(fresh)[1]
    again = {a["champion"]: a["probability"] for a in
             api.draft(api.DraftRequest(**them_first, bans_before=[{"us": [], "them": [champion]}]))["predicted"]}
    assert again[champion] > 1.5 * fresh[champion]
    picks = {"us": ["Vi", "Azir", "Jinx", "Rell", "Gnar"], "them": ["Ahri", "Rumble", "Varus", "Rakan", "Wukong"]}
    plans = [api.series_plan(api.PlanRequest(us=US, them=THEM, best_of=3, played=[game]))["boards"]["none"]
             for game in (picks, {**picks, "bans": {"them": [champion]}})]
    assert plans[0]["off"] != plans[1]["off"]


DAY = datetime(2026, 5, 1, tzinfo=timezone.utc)
SPARE = [f"Spare {i:02}" for i in range(60)]


def season(*games) -> DraftModel:
    """A model of made-up games. Each is a dict: series, number, teams, and which champion went on which turn (1 to 20)."""
    out, spare = [], iter(SPARE * 50)
    for i, g in enumerate(games):
        blue, red = g.get("teams", ("a", "b"))
        gone = {d.champion for old in out if old.series_id == g["series"] for d in old.draft}
        drafted = [g["turns"].get(turn) or next(c for c in spare if c not in gone) for turn in range(1, 21)]
        out.append(Game(str(i), g["series"], g.get("number", 1), True, g.get("patch", "1"), DAY - timedelta(days=g.get("days", 1), minutes=-i), blue, red,
                        blue, event=g.get("league", "LCS") + " - Spring",
                        draft=[DraftAction(turn, action, blue if who == "first" else red, champion, champion)
                               for turn, ((action, who), champion) in enumerate(zip(DRAFT_ORDER, drafted), 1)]))
    return DraftModel(SimpleNamespace(valid_games=out), as_of=DAY)


def test_popular_is_what_goes_when_it_is_there():
    """Two champions are drafted in half of the games. One was gone in the others, the other was left over."""
    m = season(*(dict(series=f"{s}", number=n, turns={7: "Always"} if n == 1 else {}) for s in range(6) for n in (1, 2)),
               *(dict(series=f"other {s}", turns={7: "Sometimes"} if s % 2 else {}) for s in range(12)))
    always, sometimes = m.cidx["Always"], m.cidx["Sometimes"]
    now = np.exp(m._popular("LCS")["meta_short"])
    assert m.presence[always] == pytest.approx(m.presence[sometimes], rel=0.01) and now[always] > 1.1 * now[sometimes]
    # Six times it went on turn 7. In the second games it was gone, and in the other twelve nobody took it on 20 turns.
    assert now[always] == pytest.approx(20 * 6 / (6 * 7 + 12 * 20), rel=0.02)


def test_games_of_the_own_league_and_on_the_latest_patch_count_more():
    m = season(*(dict(series=f"{league} {patch} {s}", teams=(f"{league} one", f"{league} two"), league=league, patch=patch, turns={7: f"{league} on {patch}"})
                 for s in range(4) for patch in ("26.1", "26.2") for league in ("LCK", "LCS", "LTA North")))

    def likely(team, against):
        return dict(m.predict(DraftState(team, against, [(action, side, "") for action, side in draft_order()[:6]]), top=99))
    lcs, lck, new = likely("LCS one", "LCS two"), likely("LCK one", "LCK two"), likely("new:Somebody", "LCK one")
    for patch in ("26.1", "26.2"):
        assert lcs[f"LCS on {patch}"] > 2 * lcs[f"LCK on {patch}"] and lck[f"LCK on {patch}"] > 2 * lck[f"LCS on {patch}"]
        assert lcs[f"LTA North on {patch}"] > 2 * lcs[f"LCK on {patch}"], "that was the name of the LCS in 2025"
        assert new[f"LCK on {patch}"] > 2 * new[f"LCS on {patch}"], "a new team plays where its opponent plays"
    assert m.latest_patch == "26.2" and lcs["LCS on 26.2"] > 1.2 * lcs["LCS on 26.1"]


def test_a_habit_is_more_than_others_do_with_the_same_chances():
    m = season(*(dict(series=f"{t}{s}", teams=(t, "sparring"), turns={7: "Everybody's", 10: f"Only {t}'s"}) for t in "abc" for s in range(6)),
               *(dict(series=f"d{s}", teams=("sparring", "d"), turns={1: "Everybody's"}) for s in range(6)))
    everybodys, only_a = m.cidx["Everybody's"], m.cidx["Only a's"]
    assert m.view("a").picks[only_a] > 1 and m.view("b").picks[only_a] < 0, "b could have taken it six times"
    assert m.view("a").picks[everybodys] == pytest.approx(0) and m.view("d").picks[everybodys] == 0, "d never had the chance"
    assert m.view("d").banned[everybodys] > 1 and not m.view("a team without games").picks.any()


def test_a_champion_the_coach_adds_gets_likelier(model):
    """The coach knows what they practise, so the model expects it more often."""
    pid = model.lineup[THEM]["mid"]
    new = next(c for c in model.champions if model.role_dist[2, model.cidx[c]] > 0.8 and c not in {e.champion for e in model.pool(pid)})
    their_pick = DraftState(US, THEM, [(action, side, "") for action, side in draft_order("red")[:6]], first="red")
    before, after = (dict(m.predict(their_pick, top=999))[new] for m in (model, apply_edits(model, Edits(pools={pid: {new: "main"}}))))
    assert after > 1.2 * before


@pytest.mark.parametrize("source", ["grid", "public"])
def test_the_shipped_weights_fit_the_model(source):
    """Each source has weights of its own, and they are for the features the model has now."""
    weights = json.loads(shipped("weights", source).read_text())
    assert list(weights["pick"]) == PICK_FEATURES and list(weights["ban"]) == BAN_FEATURES
    assert {a: len(factors) for a, factors in weights["temperature"].items()} == {"pick": 3, "ban": 3}
    assert shipped("weights", "public") != shipped("weights", "grid")


def test_percentages_get_softer_as_a_series_goes_on(model):
    """Each game has its own factor. It changes how sure we sound and never the order."""
    weights = {**model.weights, "temperature": {"pick": [0.8, 1.0, 1.5], "ban": [1.0, 1.0, 1.0]}}
    m, raw = DraftModel(get_store(), weights=weights), DraftModel(get_store(), weights={k: model.weights[k] for k in ("pick", "ban")})
    rare = [m.champions[i] for i in np.argsort(m.presence)[:40]]
    their_pick = [(action, side, "") for action, side in draft_order("red")[:6]]
    for gone, stage, factor in ((0, 0, 0.8), (3, 0, 0.8), (10, 1, 1.0), (20, 2, 1.5), (40, 2, 1.5)):
        state = DraftState(US, THEM, their_pick, set(rare[:gone]), first="red")
        assert (state.stage, m.heat(state, "pick"), raw.heat(state, "pick")) == (stage, factor, 1.0)
        (_, sure), (_, plain) = (x.predict(state, top=1)[0] for x in (m, raw))
        assert (sure > plain) == (factor < 1) and (sure < plain) == (factor > 1)
        assert [c for c, _ in m.predict(state)] == [c for c, _ in raw.predict(state)]


def test_the_factors_undo_what_is_too_sure():
    """Teams that are easier to read than the model thinks in game 1, and harder from game 3 on, get factors that make up for it."""
    rng, rows = np.random.default_rng(3), []
    for stage, truth in ((0, 1.25), (1, 1.0), (2, 0.75)):
        for _ in range(3000):
            z = rng.normal(0, 1.5, 12)
            p = np.exp(truth * z)
            rows += [{"action": a, "stage": stage, "z": z, "y": int(rng.choice(12, p=p / p.sum()))} for a in ("pick", "ban")]
    found = backtest.heats(rows)
    assert np.allclose([found["pick"], found["ban"]], [[0.8, 1.0, 1.33]] * 2, atol=0.08)
    assert backtest.heats([])["ban"] == [1.0] * 3 and backtest.reliability(backtest.top5_pairs([], found), (0, 1)) == []


def test_a_new_source_can_be_trained_without_any_weights(monkeypatch, tmp_path):
    monkeypatch.setattr(draft, "WEIGHTS_PATH", tmp_path / "weights.json")
    store = get_store()
    day, games = match_days(store, store.latest_date - timedelta(days=30))[0]
    examples = train.day_examples(store, day, games)
    assert len(examples) == 20 * len(games) and {X.shape[1] for a, X, _ in examples if a == "pick"} == {len(PICK_FEATURES)}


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


def draft_by_hand(model, luck, we_first, lean, gone, earlier):
    """One series drafted the slow and obvious way: ask the model before every pick and ban, and apply the luck of this run."""
    gone, games = set(gone), list(earlier)
    for g in range(len(luck)):
        first = "blue" if we_first == (g % 2 == 0) else "red"  # we are blue all series
        state = DraftState(US, THEM, [], set(gone), first, ban_memory(games))
        for step, (action, side) in enumerate(draft_order(first)):
            weight = model.probabilities(state, action, side) ** model.heat(state, action)
            if lean and side == "blue":
                weight = weight * np.exp(getattr(lean, action)[g])
            state.actions.append((action, side, model.champions[(weight * luck[g, step]).argmax()]))
        games.append({team: [c for a, s, c in state.actions if (a, s) == ("ban", side)]
                      for team, side in ((US, "blue"), (THEM, "red"))})
        roles = {**model.assign_roles(US, state.picks("blue")), **model.assign_roles(THEM, state.picks("red"))}
        yield set(gone), games[-1][US] + games[-1][THEM], roles, [c for *_, c in state.actions]
        gone |= {c for a, _, c in state.actions if a == "pick"}


def fit(model, team, roles):
    """How well these champions fit their roles, the way assign_roles() counts it."""
    at = [(ROLES.index(role), model.cidx[c]) for c, role in roles.items()]
    return sum(np.log(model.role_dist[x] + 0.01) + 0.5 * model.comfort(team)[x] for x in at)


@pytest.mark.parametrize(("games", "leaning", "gone", "earlier"), [
    (5, False, [], []),
    (3, True, ["Azir", "Vi", "Jinx"], [{US: ["Yone", "Vi"], THEM: ["Varus"]}, {US: ["Yone"], THEM: ["Rakan", "Akali"]}])])
def test_the_simulator_drafts_exactly_like_the_model(model, games, leaning, gone, earlier):
    """Same luck, same picks, bans, roles and champions gone as asking the model one action at a time."""
    names, runs = model.champions, 40
    lean = Lean(*np.random.default_rng(2).normal(size=(2, games, len(names)))) if leaning else None
    sim = simulate(model, US, THEM, games, 2 * runs, seed=8, lean=lean, gone=set(gone), past_bans=ban_memory(earlier))
    luck = _luck(8, 0, games, runs, len(names))
    for run in range(2 * runs):  # we pick first in the first half, and the second half meets the same luck picking second
        for g, (locked, bans, roles, _) in enumerate(draft_by_hand(model, luck[:, :, run % runs], run < runs, lean, gone, earlier)):
            assert {names[c] for c in np.flatnonzero(sim.locked[g, run])} == locked
            assert [names[c] for c in sim.bans[:, g, run].ravel()] == bans
            for team, played in zip((US, THEM), sim.played[:, g, run]):
                seats = {names[c]: ROLES[r] for r, c in enumerate(played)}
                asked = {c: roles[c] for c in seats}
                # Two leftover champions can fit two roles equally badly. Then either way round is right.
                assert seats == asked or fit(model, team, seats) == pytest.approx(fit(model, team, asked), abs=1e-6)


@pytest.mark.parametrize("steps", [1, 9, 17, 20])
def test_the_simulator_goes_on_from_a_draft_that_has_started(model, steps):
    """Give it what one simulated run did first, and that run plays out the same way again. Every run keeps what was given."""
    luck, gone = _luck(8, 0, 3, 40, len(model.champions)), {"Azir", "Vi"}
    free = simulate(model, US, THEM, 3, 40, seed=8, gone=gone, first="them")
    for run in (0, 7, 33):
        *_, drafted = next(draft_by_hand(model, luck[:, :, run], False, None, gone, []))
        sim = simulate(model, US, THEM, 3, 40, seed=8, gone=gone, first="them", drafted=drafted[:steps])
        assert (sim.played[:, :, run] == free.played[:, :, run]).all() and (sim.bans[:, :, run] == free.bans[:, :, run]).all()
        given, missed = {model.cidx[c] for c in drafted[:steps]}, simulate(model, US, THEM, 1, 40, first="them", drafted=["", *drafted[1:steps]])
        for other in range(40):
            assert given <= {*sim.played[:, 0, other].ravel(), *sim.bans[:, 0, other].ravel()}
            assert len({*missed.played[:, 0, other].ravel()}) == 10
    with pytest.raises(ValueError):
        simulate(model, US, THEM, 3, 40, drafted=drafted[:steps])


def test_the_simulator_goes_down_a_list(model):
    """It takes the first one that is free, and as many as we want, even if they fit different roles."""
    def favourite(role):
        return max(range(len(model.champions)), key=lambda i: model.presence[i] * (model.role_dist[ROLES.index(role), i] > 0.9))
    three = [favourite(role) for role in ("top", "mid", "bot")]
    top, mid, bot = (model.champions[i] for i in three)

    def play(**want):
        sim = simulate(model, US, THEM, 1, 600, lean=planner.make_lean(model, [0], {0: want}))
        have, banned = ([(drafted[0, 0] == i).any(1) for i in three] for drafted in (sim.played, sim.bans))
        return have, banned, [((sim.played[1, 0] == i) | (sim.bans[1, 0] == i)).any(1) for i in three]
    (a, b, _), banned, (a_gone, b_gone, _) = play(theirs=[top], **{"else": [mid]})
    assert a[~a_gone].mean() > 0.9 and b[a_gone & ~b_gone].mean() > 0.8 and not banned[0].any(), "we don't ban what we mean to pick"
    (both, also, _), _, gone = play(pick=[top, mid])
    assert (both & also)[~(gone[0] | gone[1])].mean() > 0.9 and (a & b)[~(a_gone | b_gone)].mean() < 0.5
    for most in (1, 2):
        _, banned, _ = play(deny=[top, mid, bot], bans=most)
        assert [x.mean() > 0.6 for x in banned] == [True, most > 1, False]


def test_plans_with_one_seed_meet_the_same_luck(model):
    """Fewer runs are the first of the same runs, and a change to game 2 leaves game 1 as it was."""
    a, b = BLOCK + 10, BLOCK + 30
    few, many, other = (simulate(model, US, THEM, 2, runs, seed=seed, first="us").played
                        for runs, seed in ((a, 7), (b, 7), (b, 8)))
    assert (few == many[:, :, :a]).all() and (many != other).any()
    later = planner.make_lean(model, [0, 1], {1: {"ban": ["Vi"]}})
    changed = simulate(model, US, THEM, 2, b, seed=7, first="us", lean=later).played
    assert (changed[:, 0] == many[:, 0]).all() and (changed[:, 1] != many[:, 1]).any()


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
        board, order = p["boards"][f"{t['role']}:lean"], [c["champion"] for c in t["order"]]
        pool = {c["champion"] for c in p["teams"][1]["players"][ROLES.index(t["role"])]["champions"]}
        assert np.shape(board["off"]) == (2, 3, 5) and set(order) <= pool - {"Ahri"}
        assert [c for row in board["take"] for c, _ in row] + board["next"] == order[:6], "one per game, none twice"
        for g, bans in enumerate(board["ban"]):
            assert len(bans) == 3 and not {c for c, _ in bans} & set(order[:g + 1]), "no ban for a champion we take ourselves"
            assert bans[0][0] in pool and {c for c, _ in p["boards"][f"{t['role']}:commit"]["ban"][g]} <= pool


def test_one_of_their_champions_per_game():
    pool = [{"champion": c, "can": c != "N", "comfort": c != "D"} for c in "ANBDC"]  # nobody of ours plays N, and D only a little
    assert [x["champion"] for x in planner.take_order(pool)] == ["A", "B", "C", "D"]
    plan = planner.one_per_game(pool, [1, 2, 3, 4], 5, "commit", {1: {"pick": ["X"], "ban": ["A"]}, 3: {"pick": ["C", "Y"], "ban": []}})
    assert [plan[g]["theirs"] for g in plan] == [["B"], ["A"], ["C"], ["D"]], "around what the coach has planned"
    assert [plan[g]["pick"] for g in plan] == [["X"], [], ["Y"], []] and plan[1]["ban"] == ["A"]
    assert [plan[g]["else"] for g in plan] == [["D"], ["B", "D"], ["D", "A", "B"], ["A", "B"]]
    assert [plan[g]["deny"] for g in plan] == [[], ["N", "B", "D", "C"], ["A", "N", "B", "D"], ["A", "N", "B", "C"]], "from game 3 on"
    assert {want["bans"] for want in plan.values()} == {planner.STRENGTH["commit"]}
    assert planner.one_per_game([], [0], 5)[0]["theirs"] == []


def test_nobody_gets_two_champions_in_one_game(model):
    """What the coach has our player on in a game takes the place of what we'd have them take from the target."""
    def rows(p, role):
        """The target's list, and what we take in each game at either strength."""
        takes = [[take[0][0] if take else None for take in p["boards"][f"{role}:{s}"]["take"]] for s in planner.STRENGTH]
        return [c for t in p["targets"] if t["role"] == role for c in t["order"]], takes
    first = planner.plan(model, US, THEM, runs=60)["targets"][0]
    role, player = first["role"], first["order"][0]["player"]
    r = [model.player_name[p] for p in model.lineup[US].values()].index(player)
    own = next(c["champion"] for c in model.pools(US, set())[r]["champions"] if c["champion"] not in [x["champion"] for x in first["order"]])
    p = planner.plan(model, US, THEM, runs=60, wants={2: {"pick": [own]}})
    order, takes = rows(p, role)
    a, b, c, d, *_ = (x["champion"] for x in order)
    assert {x["player"] for x in order} == {player} and takes == [[a, b, None, c, d]] * 2
    last = planner.plan(model, US, THEM, runs=60, games_played=4, wants={4: {"pick": [own]}})["boards"][f"{role}:lean"]
    assert not last["take"][0] and not last["next"], "nor one in case the other is gone"
    for strength in planner.STRENGTH:
        champion, share = p["boards"][f"{role}:{strength}"]["likely"][0][2][r][0]
        assert champion == own and share > 0.7
    order, takes = rows(planner.plan(model, US, THEM, runs=60, wants={2: {"pick": [own]}}, gone={own}), role)
    assert takes == [[x["champion"] for x in order][:5]] * 2, "what is gone already isn't in the way"


def test_we_take_what_they_fall_back_on_late_and_can_play_ourselves(model):
    p = planner.plan(model, US, THEM, runs=400)
    for t in p["targets"]:
        order = [(not c["comfort"], -c["late"]) for c in t["order"]]
        assert order == sorted(order) and all(c["can"] and c["comfort"] is (c["stage_games"] >= COMFORT_GAMES) for c in t["order"])
    ready = Edits(lineups={US: {"top": "new:Somebody"}})
    unsure = planner.plan(apply_edits(model, ready), US, THEM, runs=40)["targets"]
    theirs = next(t for t in unsure if t["role"] == "top")["order"]
    assert {c["can"] for c in theirs if c["player"] == "Somebody"} == {None}, "we only say we don't know when we don't"


def test_the_order_matters(model):
    """The same plan with their champions from the other end does less. And neither costs our own players much."""
    p, late, usual = planner.plan(model, US, THEM, runs=1000), [2, 3, 4], simulate(model, US, THEM, 5, 1000, seed=11)
    gain = []
    for t in p["targets"]:
        pool = planner.theirs(model, US, THEM, t["role"], usual, late, set())
        plan = planner.one_per_game(pool[::-1], list(range(5)), 5)
        other = simulate(model, US, THEM, 5, 1000, seed=11, lean=planner.make_lean(model, list(range(5)), plan))
        gain.append(t["lean"] - off_comfort(model, THEM, other.played[1])[late][..., ROLES.index(t["role"])].mean())
        assert t["normal"] + 0.05 < t["lean"] < t["commit"]
        assert p["boards"][f"{t['role']}:lean"]["all_us"] < p["boards"]["none"]["all_us"] + 0.05
    assert np.mean(gain) > 0.03


# ---- the checks on real series ------------------------------------------------------------------------
def test_a_missed_ban_does_not_hide_a_game(monkeypatch):
    """What was picked in a game is gone in the next one, also when that game's draft has only 19 actions."""
    store = get_store()
    monkeypatch.setattr(backtest, "RUNS", 40)
    day, games, one = next((day, games, g) for day, games in match_days(store, store.latest_date - timedelta(days=60))
                           for g in games if g.number == 1 and len(store.series[g.series_id].games) > 2)
    rows = backtest.day_series(store, day, games)
    monkeypatch.setattr(one, "draft", one.draft[1:])
    assert not one.complete_draft and {r["game"] for r in rows if r["series"] == one.series_id} >= {1, 2, 3}
    assert backtest.day_series(store, day, [g for g in games if g is not one]) == rows


def test_series_without_the_fearless_rule_are_left_out(monkeypatch):
    """Some cups end in a game where everything is open again. It shows by a champion that is picked twice."""
    store = get_store()
    since = store.latest_date - timedelta(days=60)
    series = next(s for s in store.series.values() if len(s.games) > 2 and s.games[0].started_at > since)
    assert is_fearless(series) and series.games[0] in [g for _, games in match_days(store, since) for g in games]
    monkeypatch.setattr(series.games[2].picks[0], "champion", series.games[0].picks[0].champion)
    assert not is_fearless(series) and not {g.game_id for g in series.games} & {g.game_id for _, games in match_days(store, since) for g in games}


def test_the_simple_guesses_name_what_is_popular():
    """The better one leaves out champions whose usual role is filled: by the team that picks, or by the one it's banned against."""
    store = get_store()
    day, games = match_days(store, store.latest_date - timedelta(days=30))[0]
    rows, m = iter(backtest.day_actions(store, day, games)), DraftModel(store, as_of=day)
    for g in games:
        for step, d in enumerate(g.draft):
            row, state = next(rows), state_from_game(g, step, fearless_locks_before(store, g))
            free = sorted((c for c in m.champions if c not in state.unavailable()), key=lambda c: -m.presence[m.cidx[c]])
            assert row["popular"] == free.index(d.champion) + 1
            team = d.team_id if d.action == "pick" else g.opponent(d.team_id)
            filled = {np.argmax(m.role_dist[:, m.cidx[p.champion]]) for p in g.draft[:step] if (p.action, p.team_id) == ("pick", team)}
            if len(filled) == len(state.picks(g.side_of(team))):  # no two picks for one role, so it's clear which are filled
                fits = [c for c in free if np.argmax(m.role_dist[:, m.cidx[c]]) not in filled]
                assert row["popular_open"] == (fits.index(d.champion) + 1 if d.champion in fits else 999)
    table = backtest.by(backtest.day_actions(store, day, games), lambda r: "all")["all"]
    assert list(table["pick"]) == ["model", "popular", "popular_open"] and table["ban"]["popular"]["n"] == 10 * len(games)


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
