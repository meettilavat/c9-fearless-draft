"""What if they see it coming: the other team has a plan too. And what our own plan costs one of our players."""
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fearless import counter, planner
from fearless.api import app
from fearless.config import ROLES
from fearless.data import get_store
from fearless.draft import get_model
from fearless.simulate import Lean, off_comfort, simulate
from fearless.walk import match_days

US, THEM = "t0", "t1"
client = TestClient(app)


@pytest.fixture(scope="module")
def model():
    return get_model(get_store())


@pytest.fixture(scope="module")
def plan(model):
    return planner.plan(model, US, THEM)


def same(a, b, swapped=False):
    """The very same series? `swapped`: seen from the other team."""
    turn = slice(None, None, -1 if swapped else 1)
    return all((x == y[turn]).all() for x, y in ((a.played, b.played), (a.bans, b.bans))) and (a.locked == b.locked).all()


def comfort_of(model, role):
    return model.comfort(THEM)[ROLES.index(role)]


# ---- both teams can have a plan ----------------------------------------------------------------------
def any_lean(model, games, seed):
    """Every champion a bit more or less likely, some that are wanted, and a list to go down."""
    rng, shape = np.random.default_rng(seed), (games, len(model.champions))
    wanted, banned = (rng.integers(1, 9, shape) * (rng.random(shape) < 0.05) for _ in range(2))
    return Lean(rng.normal(size=shape), rng.normal(size=shape), wanted, banned, rng.integers(0, 4, (games, 2)))


@pytest.mark.parametrize("drafted", [[], ["Azir", "", "Jinx", "Ahri", "Rell", "Yone", "Vi"]])
def test_a_plan_works_the_same_for_both_teams(model, drafted):
    """Swap the teams, their plans and who picks first, and the same series come out."""
    ours, theirs = any_lean(model, 3, 1), any_lean(model, 3, 2)
    here = simulate(model, US, THEM, 3, 200, seed=5, lean=ours, their_lean=theirs, first="us", drafted=drafted)
    there = simulate(model, THEM, US, 3, 200, seed=5, lean=theirs, their_lean=ours, first="them", drafted=drafted)
    assert same(here, there, swapped=True)
    assert not same(here, simulate(model, US, THEM, 3, 200, seed=5, lean=ours, first="us", drafted=drafted))
    for run in range(200):
        picked = here.played[:, :, run].ravel()
        assert len({*picked}) == len(picked), "nobody plays a champion that is gone"


def test_a_plan_with_nothing_in_it_changes_nothing(model):
    nothing = Lean(*np.zeros((2, 5, len(model.champions))))
    plain = simulate(model, US, THEM, runs=200, seed=4)
    assert same(plain, simulate(model, US, THEM, runs=200, seed=4, lean=nothing))
    assert same(plain, simulate(model, US, THEM, runs=200, seed=4, their_lean=nothing))


def test_the_coachs_own_picks_end_up_in_the_plan(model):
    """Even a champion nobody plays, and without giving a second mid laner to another role."""
    mids = [c for c in model.champions if model.role_dist[2, model.cidx[c]] > 0.9]
    rare, top = (choose(mids, key=lambda c: model.presence[model.cidx[c]]) for choose in (min, max))
    lean = planner.make_lean(model, [0, 1], {0: {"pick": [rare]}, 1: {"pick": [rare, top], "ban": ["Vi"]}})
    sim = simulate(model, US, THEM, 2, 300, lean=lean)
    rare, top, vi = (model.cidx[c] for c in (rare, top, "Vi"))
    got_it, again = ((game == rare).any(1) for game in sim.played[0])
    assert got_it.mean() > 0.9 and not (got_it & again).any(), "picked in game 1, so gone in game 2"
    assert (sim.bans[0, 1] == vi).any(1).mean() > 0.6
    both = simulate(model, US, THEM, 1, 300, lean=planner.make_lean(model, [0], {0: {"pick": mids[:2]}})).played[0, 0]
    assert ((both == model.cidx[mids[0]]).any(1) & (both == model.cidx[mids[1]]).any(1)).mean() < 0.1


# ---- what is left of a plan ------------------------------------------------------------------------
def test_they_open_with_one_of_the_targets_champions():
    """The target can play them all, whatever ours can. Their own team doesn't ban them."""
    pool = [{"champion": c, "can": c != "B", "comfort": False} for c in "ABC"]
    theirs = counter.open_with(pool, [2, 3, 4], 5)
    assert [theirs[g]["theirs"] for g in theirs] == [["A"], ["B"], ["C"]] and theirs[2]["else"] == ["B", "C"]
    assert {want["bans"] for want in theirs.values()} == {0} and not any(want["ban"] for want in theirs.values())


def test_then_the_target_plays_one_for_as_long_as_there_is_one(model):
    usual = simulate(model, US, THEM, runs=1000, seed=11)
    pool = planner.theirs(model, US, THEM, "mid", usual, [2, 3, 4], set())
    lean = planner.make_lean(model, list(range(5)), counter.open_with(pool, [2, 3, 4], 5))
    sim = simulate(model, US, THEM, runs=1000, seed=11, their_lean=lean)
    assert (sim.played[:, :2] == usual.played[:, :2]).all(), "up to then they draft as usual"
    off = off_comfort(model, THEM, sim.played[1])[2:, :, 2].mean()
    assert off < 0.1 < off_comfort(model, THEM, usual.played[1])[2:, :, 2].mean()
    banned = comfort_of(model, "mid")[np.stack([usual.bans[1, 2:], sim.bans[1, 2:]])].mean((1, 2, 3))
    assert banned[1] < banned[0] + 0.02, "and they don't ban them any more than usual"


@pytest.mark.parametrize("strength", list(planner.STRENGTH))
def test_the_answer_is_the_plan_played_against_theirs(model, plan, strength):
    """Everything can be done again by hand: up to the first late game nothing differs from the plan on the page."""
    role, games = plan["targets"][0]["role"], list(range(5))
    usual = simulate(model, US, THEM, runs=planner.RUNS, seed=11)

    def played(x, answer=None):
        pool, now = planner.theirs(model, US, THEM, x, usual, [2, 3, 4], set()), games
        if answer and x != role:  # once we have seen game 3, and without what we took until then
            taken = {c for g in (0, 1, 2) for c in first[g]["theirs"]}
            pool, now = [c for c in pool if c["champion"] not in taken], [3, 4]
        ours = planner.one_per_game(pool, now, 5, strength)
        if now != games:
            ours |= {g: first[g] for g in (0, 1, 2)}
        leans = (planner.make_lean(model, games, x) for x in (ours, answer or {}))
        return ours, simulate(model, US, THEM, runs=planner.RUNS, seed=11, lean=next(leans), their_lean=next(leans))

    def off(sim, x, when):
        return off_comfort(model, THEM, sim.played[1])[when, :, ROLES.index(x)].mean()
    answer = counter.open_with(planner.theirs(model, US, THEM, role, usual, [2, 3, 4], set()), [2, 3, 4], 5)
    (first, plain), (_, met) = played(role), played(role, answer)
    assert (plain.played[:, :2] == met.played[:, :2]).all() and (plain.played[:, 2] != met.played[:, 2]).any()
    found, late = counter.answered(model, US, THEM, role, strength), slice(2, 5)
    assert [plan["targets"][0][strength], found["answered"]] == pytest.approx([off(plain, role, late), off(met, role, late)], abs=0.001)
    after, (_, turned) = found["next"], played(found["next"]["role"], answer)
    assert (met.played[:, :3] == turned.played[:, :3]).all() and (after["from"], found["from"]) == (4, 3)
    assert [after["normal"], after["off"]] == pytest.approx([off(x, after["role"], slice(3, 5)) for x in (usual, turned)], abs=0.001)


def test_without_an_answer_it_is_the_plan_on_the_page(model, plan, monkeypatch):
    """Whatever the coach has told us: one of our players is on something else in game 3, and some champions are gone."""
    monkeypatch.setattr(planner, "RUNS", 400)
    monkeypatch.setattr(counter, "open_with", lambda *_: {})
    order = plan["targets"][0]["order"]
    listed, player = {c["champion"] for c in order}, order[0]["player"]
    own = next(c["champion"] for p in model.pools(US, set()) if p["player"] == player for c in p["champions"] if c["champion"] not in listed)
    told = {"games_played": 1, "gone": {order[0]["champion"]}, "wants": {2: {"pick": [own], "ban": [order[1]["champion"]]}}, "first": "them"}
    for target in planner.plan(model, US, THEM, **told)["targets"]:
        for strength in planner.STRENGTH:
            assert counter.answered(model, US, THEM, target["role"], strength, **told)["answered"] == pytest.approx(target[strength], abs=0.0011)


def test_the_answer_undoes_the_plan_and_somebody_else_is_open(model, plan, monkeypatch):
    monkeypatch.setattr(planner, "RUNS", 600)
    for target in plan["targets"]:
        for strength in planner.STRENGTH:
            found = counter.answered(model, US, THEM, target["role"], strength)
            after = found["next"]
            assert found["answered"] < target[strength] - 0.1 and after["role"] != target["role"] and after["off"] > after["normal"] + 0.05


@pytest.mark.parametrize(("best_of", "played", "start"), [(1, 0, 1), (3, 0, 2), (3, 2, 3), (5, 0, 3), (5, 1, 3), (5, 3, 4), (5, 4, 5)])
def test_the_game_they_start_in(model, monkeypatch, best_of, played, start):
    monkeypatch.setattr(planner, "RUNS", 200)
    found = counter.answered(model, US, THEM, "mid", "commit", best_of=best_of, games_played=played)
    assert found["from"] == start and (found["next"] or {}).get("from") == (start + 1 if start < best_of else None)


def test_nobody_can_open_with_champions_that_are_gone(model):
    """And the player who has lost them all can't be the next one to go after either: there is nothing left to gain."""
    gone = {model.champions[i] for i in np.flatnonzero(comfort_of(model, "bot"))}
    assert counter.answered(model, US, THEM, "bot", games_played=2, gone=gone)["answered"] == 1
    assert counter.answered(model, US, THEM, "mid", games_played=2, gone=gone)["next"]["role"] != "bot"


def test_the_coachs_plan_counts_here_too(model, monkeypatch):
    """Three of our bans come before their first pick. If the target has only three champions left, they can't open with one."""
    monkeypatch.setattr(planner, "RUNS", 400)
    last, gone = np.split(np.flatnonzero(comfort_of(model, "bot")), [3])
    last, gone = [model.champions[i] for i in last], {model.champions[i] for i in gone}
    wants = {g: {"pick": [], "ban": last} for g in (2, 3, 4)}
    plain, planned = (counter.answered(model, US, THEM, "bot", games_played=2, gone=gone, wants=x)["answered"] for x in (None, wants))
    assert plain < 0.8 and planned > 0.9


@pytest.mark.parametrize("work", [lambda m: planner.plan(m, US, THEM, best_of=3), lambda m: counter.answered(m, US, THEM, "top")])
def test_it_does_not_need_threads(model, monkeypatch, work):
    """The browser demo runs where no thread can start."""
    monkeypatch.setattr(planner, "RUNS", 60)
    with_threads = work(model)

    def refuse(thread):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr("threading.Thread.start", refuse)
    assert work(model) == with_threads


def test_the_api_keeps_answers(monkeypatch):
    body = {"us": US, "them": THEM, "best_of": 3, "role": "bot", "strength": "commit",
            "played": [{"us": ["Azir", "Vi"], "them": ["Jinx"], "bans": {"us": ["Yone"], "them": []}}]}
    first = client.post("/api/counter", json=body).json()
    assert first["from"] == 2 and first["next"]["from"] == 3
    monkeypatch.setattr(counter, "answered", None)
    assert client.post("/api/counter", json=body).json() == first


@pytest.mark.parametrize(("change", "status"), [
    ({"them": US}, 400), ({"them": "nobody"}, 404), ({"best_of": 1, "played": [{"us": [], "them": []}]}, 400), ({"role": "adc"}, 422),
    ({"edits": {"lineups": {THEM: {"top": "new:Somebody"}}, "pools": {}}}, 400)])
def test_bad_requests_say_what_is_wrong(change, status):
    r = client.post("/api/counter", json={"us": US, "them": THEM, "role": "top", **change})
    assert r.status_code == status and r.json()["detail"]


# ---- the study behind the choice of answer and reply -------------------------------------------------
def test_the_study_tries_every_answer(model):
    found = counter.study(model, [(US, THEM)], 5, runs=300)
    late, more, ends_early, every, _, second, exposed = (dict(zip(found, column)) for column in zip(*(mean for mean, _ in found.values())))
    usual = late["we draft normally"]
    assert len(more) == 28 and more == pytest.approx({name: off - usual for name, off in late.items()})
    assert ends_early["we draft normally"] < usual, "the last game is the hardest on a pool, and it's the one that gets played least"
    for ours in ("we lean in", "we go all in"):
        met = f"{ours}, they open"
        assert late[ours] > usual > late[f"{met} every late game with one"], "that one takes away more than we had gained"
        assert late[ours] > late[f"{met} with one from the second late game on"] > late[f"{met} every late game with one"]
        assert late[f"{ours}, they ban the champion we are about to take"] > late[ours] - 0.1, "a ban lasts one game"
        assert every[f"{ours}, they keep off their champions before the late games"] > every[ours], "saving them costs more games than it saves"
        assert second[f"{met} with one and we go after the second target"] > second[f"{met} every late game with one"] + 0.05
        assert exposed[f"{ours}, they do the same to us"] > exposed[ours] + 0.1


def test_how_often_a_game_gets_played():
    def series(best_of, winners):
        return SimpleNamespace(format=f"best-of-{best_of}", games=[SimpleNamespace(valid=True, winner=w) for w in winners])
    five = [series(5, "aaa"), series(5, "abaa"), series(5, "ababb")]
    store = SimpleNamespace(series=dict(enumerate([*five, series(5, "ab"), series(3, "aa")])))  # the fourth one isn't over
    assert counter.needed(store, 5) == pytest.approx([1, 1, 1, 2 / 3, 1 / 3])
    assert counter.needed(store, 3) == pytest.approx([1, 1, 0])


def test_seven_plans_against_one_team_count_as_one():
    by_team = np.random.default_rng(5).normal(size=(8, 1))
    error = counter._error(np.repeat(by_team, 7, axis=0), [f"t{i}" for i in range(8) for _ in range(7)])
    assert error == pytest.approx(by_team.std(ddof=1) / np.sqrt(8))


def test_the_stage_check_finds_a_players_own_champions(monkeypatch):
    """Whose comfort champion was the first pick, and who counts as short of champions?"""
    store, rows = get_store(), {}
    day, games = next((day, games) for day, games in match_days(store, store.latest_date - timedelta(days=60)) if any(g.number > 2 for g in games))
    for lost in (0, 1, 99):
        monkeypatch.setattr(counter, "LOST", lost)
        rows[lost] = counter._own_champions(store, day, games)
        assert all(0 <= likely <= 1 and (likely > 0 or not did) for *_, did, likely in rows[lost])
    shares = [np.mean([short for _, _, short, _, _ in rows[lost]]) for lost in (0, 1, 99)]
    assert shares[0] == 1 > shares[1] > shares[2] == 0, "more losses are rarer"
    later = [g for g in games if g.number > 1]
    assert 0 < len(rows[1]) <= 2 * 2 * 5 * len(later), "first picks and bans, two teams, five players, and nobody has lost any before game 1"
    model = get_model(store, day)
    for g in later:
        for team in (g.blue, g.red):
            champion = next(d.champion for d in g.draft if d.team_id == team and d.action == "pick")
            mine = {p.role: p.player_id for p in g.picks if p.team_id == team and p.role}
            fits = model.with_rosters({team: mine}).comfort(team)[:, model.cidx[champion]]
            assert sum(did for s, action, _, did, _ in rows[99] if (s, action) == (g.series_id, "pick")) >= fits.sum()


def test_the_stage_check_adds_up(monkeypatch):
    rng, series = np.random.default_rng(3), np.arange(6000) // 6
    likely, short = rng.uniform(0.1, 0.5, 6000), rng.random(6000) < 0.3
    did = rng.random(6000) < likely + 0.2 * short  # players who are short get theirs 20 points more often
    rows = [(s, action, bool(x), bool(d), p) for action in ("pick", "ban") for s, x, d, p in zip(series, short, did, likely)]
    monkeypatch.setattr(counter, "map_days", lambda *_, **__: rows)
    found = counter.on_stage()
    more, other = (found[f"first pick, {who}"] for who in ("short", "others"))
    assert more["n"] == short.sum() and more["did"] - more["expected"] == pytest.approx(0.2, abs=4 * more["error"])
    assert abs(other["did"] - other["expected"]) < 4 * other["error"] < 0.05


# ---- what a plan costs our own players -----------------------------------------------------------------
def test_one_player_paying_is_not_hidden_by_another_one_gaining():
    """The average over the five doesn't move here, and that is all the app used to show."""
    normal, now = np.zeros((2, 5, 1000, 5), bool)
    normal[:, :80, 4], now[:2, :200, 1] = True, True  # the support is on comfort more often, the jungler pays in games 1 and 2
    assert normal.mean() == now.mean()
    assert planner._price(normal, now, list(range(5)), [2, 3, 4]) == {"role": "jungle", "more": 0.08, "most_in": [1, 2]}
    now[:, :200, 1] = True
    assert planner._price(normal, now, list(range(5)), [2, 3, 4]) == {"role": "jungle", "more": 0.2, "most_in": []}
    assert planner._price(normal, now, [3, 4], [0, 1])["most_in"] == [], "no early game is left"
    now[:] = normal
    now[:, :40, 0] = True
    assert planner._price(normal, now, list(range(5)), [2, 3, 4]) is None, "four points more often are no reason to change a plan"
    now = np.zeros((5, 20, 5), bool)
    now[:, 0, 0] = True
    assert planner._price(np.zeros((5, 20, 5), bool), now, list(range(5)), [2, 3, 4]) is None, "one series in twenty could be luck"


def test_the_plan_names_who_pays(model, monkeypatch):
    monkeypatch.setattr(planner, "PRICE", 0.02)  # in the made-up league, nobody pays as much as we'd mention
    plan, seen = planner.plan(model, US, THEM, best_of=3), set()
    for target in plan["targets"]:
        for strength, price in target["cost"].items():
            more = np.subtract(plan["boards"][f"{target['role']}:{strength}"]["off"][0], plan["boards"]["none"]["off"][0])  # (games, our five)
            seen.add(price is None)
            if price:
                paid = more[:, ROLES.index(price["role"])]
                assert price["more"] == pytest.approx(paid.mean(), abs=0.001) and paid.mean() > more.mean(0).max() - 0.001
                assert not price["most_in"] or (price["most_in"] == [1] and paid[0] > paid[1:].mean())
            else:
                assert more.mean(0).max() < 0.03
    assert False in seen


def test_turning_to_somebody_else_starts_with_their_best_champion():
    """We only go after them from game 4 on, so games 1 to 3 of their plan aren't lost on the way."""
    pool = [{"champion": c, "can": True, "comfort": True, "player": p} for c, p in zip("ABCDE", ("Ann", "Bo", "Cy", "Di", "Ed"))]
    first = {g: {"pick": [], "theirs": [c]} for g, c in enumerate("AXYZW")}
    turned = counter.turn_to(pool, first, 2, list(range(5)), 5)
    assert [turned[g]["theirs"] for g in range(5)] == [["A"], ["X"], ["Y"], ["B"], ["C"]]
