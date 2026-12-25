"""The draft room: what we suggest, what a step does to the rest of the series, and the other team drafting by itself."""
from collections import Counter
from itertools import permutations

import pytest
from fastapi.testclient import TestClient

from fearless import api, lookahead, planner
from fearless.config import ROLES
from fearless.data import DRAFT_ORDER, draft_order
from fearless.draft import DraftState, ban_memory
from fearless.simulate import off_comfort, simulate

NO_BANS = [""] * 6


@pytest.fixture(scope="module")
def model():
    return api.model_for()


@pytest.fixture(scope="module")
def teams():
    meta = api.meta()
    return meta["us"], [t["id"] for t in meta["teams"] if t["id"] != meta["us"]]


def ours(first: str, step: int) -> bool:
    return (DRAFT_ORDER[step][1] == "first") == (first == "us")


def rehearse(model, us, them, seed, choose, games=5):
    """Whole series against the other team as it drafts by itself. `choose` gets the draft so far and says what we do."""
    played = []
    for g in range(games):
        first = "us" if (seed + g) % 2 == 0 else "them"
        side = "blue" if first == "us" else "red"  # we are on blue
        state = DraftState(us, them, [], {c for p in played for c in (*p["us"], *p["them"])}, side,
                           ban_memory({us: p["bans"]["us"], them: p["bans"]["them"]} for p in played))
        for step, (action, turn) in enumerate(draft_order(side)):
            state.actions.append((action, turn, choose(state) if ours(first, step) else lookahead.reply(model, state, seed, g)))
        played.append({"us": state.picks("blue"), "them": state.picks("red"),
                       "bans": {who: [c for a, s, c in state.actions if a == "ban" and s == turn] for who, turn in (("us", "blue"), ("them", "red"))}})
    return played


def test_following_the_first_suggestion_gives_line_ups_we_can_play(model, teams):
    us, others = teams

    def can_play(role, champion):
        return model.role_dist[ROLES.index(role), model.cidx[champion]] > 0.15

    def first(state):
        action, _ = state.next_turn()
        rows, owner = model.advise(state, "blue")["suggested"], us if action == "pick" else state.red
        taken = model.assign_roles(owner, state.picks("blue" if action == "pick" else "red")).values()
        for row in rows:  # not only the first one: every suggestion is for somebody who has no champion yet and could play it
            assert can_play(row["role"], row["champion"]) and row["role"] not in taken, (action, row)
        return rows[0]["champion"]

    off = []
    for them in others[:3]:
        for seed in (0, 1):
            for game in rehearse(model, us, them, seed, first):
                assert any(all(map(can_play, order, game["us"])) for order in permutations(ROLES)), game["us"]
                off += [champion not in comfort(model, us, role) for champion, role in model.assign_roles(us, game["us"]).items()]
    assert len(off) == 150 and sum(off) < 12, f"{sum(off)} of our own 150 picks are off comfort"


def comfort(model, team, role) -> set[str]:
    return {model.champions[i] for i in model.comfort(team)[ROLES.index(role)].nonzero()[0]}


def ahead(model, us, them, role, drafted, begins, champions, first=None, **more):
    """`lookahead.ahead` with the target's champions as the plan lists them. `first` is what the plan knew about the pick order."""
    known = {k: more[k] for k in ("best_of", "games_played", "gone", "wants", "past_bans") if k in more}
    return lookahead.ahead(model, us, them, lookahead.pool(model, us, them, role, first=first, **known), role, drafted, begins, champions, **more)


def test_the_plan_and_the_draft_room_say_the_same(model, teams):
    """The same list, and about the same number for the champion the plan takes in this game."""
    us, others = teams
    for them in others[:3]:
        plan = planner.plan(model, us, them)
        for target in plan["targets"][:2]:
            role, board = target["role"], plan["boards"][f"{target['role']}:lean"]
            listed = [x["champion"] for x in planner.take_order(lookahead.pool(model, us, them, role))]
            assert listed == [x["champion"] for x in target["order"]]
            [[first, _]] = board["take"][0]
            found = ahead(model, us, them, role, NO_BANS, "us", listed[:3])
            assert [o["champion"] for o in found["options"]] == listed[:3] and found["options"][0]["champion"] == first
            assert found["late"] == [3, 4, 5] and found["options"][0]["off"] == pytest.approx(target["lean"], abs=0.05)
            assert all(o["off"] > found["base"] + 0.02 and o["clear"] for o in found["options"]) and found["options"][0]["same"]


def test_once_the_plans_champion_is_gone_the_best_of_the_others_comes_first(model, teams):
    """The plan's list was made before the draft. What is left in this draft says more about what to take next."""
    us, others = teams
    moved = 0
    for them in others[:3]:
        target = planner.plan(model, us, them)["targets"][0]
        gone, *rest = [x["champion"] for x in target["order"]]
        drafted, asked = ["", gone, *NO_BANS[2:]], [rest[-1], *rest[:2]]  # they banned it, and the end of the list comes first
        listed, ranked = (ahead(model, us, them, target["role"], drafted, "us", asked, rank=rank) for rank in (False, True))
        off = {o["champion"]: o["off"] for o in listed["options"]}
        assert [o["champion"] for o in listed["options"]] == asked and {o["champion"]: o["off"] for o in ranked["options"]} == off
        first, *others_ = ranked["options"]
        assert first["same"] and first["off"] > max(off.values()) - 0.02 and ranked["base"] == listed["base"]
        behind = [o["off"] for o in others_ if not o["same"]]
        assert behind == sorted(behind, reverse=True) and not any(o["same"] for o in others_[len(others_) - len(behind):]), ranked
        moved += first["champion"] != asked[0]
    assert moved, "the end of the list isn't the best there is"


def test_a_pick_is_only_tried_for_a_player_who_still_needs_one(model, teams):
    """However much it would hurt their jungler, we can't play two junglers ourselves."""
    us, others = teams
    tried = 0
    for them in others[:3]:
        for role in ("top", "jungle", "mid"):
            r, theirs = ROLES.index(role), comfort(model, them, role)
            only = [c for c in theirs if model.role_dist[r, model.cidx[c]] > 0.9]
            ours = next(c for i, c in enumerate(model.champions) if model.role_dist[r, i] > 0.9 and c not in theirs)
            two = [c for c in model.champions if c not in theirs | {ours}][:2]
            assert len(ahead(model, us, them, role, NO_BANS, "us", only[:2])["options"]) == len(only[:2])
            after = ahead(model, us, them, role, [*NO_BANS, ours, *two], "us", only[:2])
            assert after["options"] == [] and "base" not in after, (ours, after)
            tried += len(only[:2])
    assert tried > 10


def test_there_is_nothing_to_find_out(model, teams):
    us, (them, *_) = teams
    theirs = sorted(comfort(model, them, "top"))[:2]
    nothing = {"their turn": (NO_BANS, "them"), "a ban in game 1": ([], "us"), "somebody new was picked": ([*NO_BANS, "Nobody", "Nobody else", "Nobody"], "us"),
               "they are gone": ([*theirs, *NO_BANS[2:]], "us"), "the draft is over": ([""] * 20, "us")}
    for why, (drafted, begins) in nothing.items():
        found = ahead(model, us, them, "top", drafted, begins, theirs)
        assert found["options"] == [] and "base" not in found, why
    assert ahead(model, us, them, "top", NO_BANS, "us", ["Nobody"])["options"] == []
    assert ahead(model, us, them, "top", ["Nobody", *NO_BANS[1:]], "us", theirs) == ahead(model, us, them, "top", NO_BANS, "us", theirs), \
        "a ban of somebody new changes nothing"


def test_what_a_late_ban_does(model, teams):
    """Once the pool is thin, banning one of theirs helps, and more so if two others follow. The plan says the same."""
    us, others = teams
    for them in others[:3]:
        role, did = planner.plan(model, us, them)["targets"][0]["role"], []
        late = {"games_played": 2, "gone": {*sorted(comfort(model, them, role))[::2]}}
        plan = planner.plan(model, us, them, first="us", **late)
        for strength in planner.STRENGTH:
            [ban, *_] = plan["boards"][f"{role}:{strength}"]["ban"][0]
            found = ahead(model, us, them, role, [], "us", ban[:1], "us", strength=strength, **late)
            [option] = found["options"]
            assert option["clear"] and option["off"] > found["base"] + 0.02
            assert option["off"] == pytest.approx(next(t for t in plan["targets"] if t["role"] == role)[strength], abs=0.03)
            did.append(option["off"] - found["base"])
        assert did[1] > did[0]
        assert ahead(model, us, them, role, [], "us", ban[:1], games_played=1)["options"] == [], "in game 2, it's over before it counts"


def test_the_coachs_own_plan_counts(model, teams):
    """What the coach wants for a later game is still there then, and the rest goes down the list around it."""
    us, (them, *_) = teams
    target = planner.plan(model, us, them)["targets"][0]
    first, second, *_, last = [x["champion"] for x in target["order"]]
    wants = {1: {"pick": [first], "ban": []}}
    plain, planned = (ahead(model, us, them, target["role"], NO_BANS, "us", [first, second, last], wants=w) for w in ({}, wants))
    assert plain != planned and [o["champion"] for o in planned["options"]] == [first, second, last]
    assert planned["options"][1]["off"] == pytest.approx(plain["options"][1]["off"], abs=0.04)


def test_the_rest_of_the_series_goes_as_planned(model, teams):
    """The look-ahead plays out the planner's own recipe. In game 2 the coach has our player on something else, so they don't
    take one of the target's champions there."""
    us, (them, *_) = teams
    target = planner.plan(model, us, them)["targets"][0]
    role, player, listed = target["role"], target["order"][0]["player"], [x["champion"] for x in target["order"]]
    own = next(c["champion"] for p in model.pools(us, set()) if p["player"] == player for c in p["champions"] if c["champion"] not in listed)
    wants, games = {1: {"pick": [own], "ban": []}}, list(range(5))
    [option] = ahead(model, us, them, role, NO_BANS, "us", listed[:1], wants=wants)["options"]
    theirs = lookahead.pool(model, us, them, role, wants=wants)
    recipe = planner.one_per_game(theirs, games, 5, "lean", {0: {"pick": listed[:1]}, **wants}, planner.given(model, us, wants, set()))
    assert recipe[1]["pick"] == [own] and not recipe[1]["theirs"] and recipe[2]["theirs"]
    sim = simulate(model, us, them, 5, lookahead.WORK // 5, seed=3, lean=planner.make_lean(model, games, recipe), first="us", drafted=[*NO_BANS, listed[0]])
    assert option["off"] == round(off_comfort(model, them, sim.played[1])[[2, 3, 4]][..., ROLES.index(role)].mean(), 3)


def test_the_other_team_mostly_does_what_we_expect(model, teams):
    us, (them, *_) = teams
    state = DraftState(us, them, first="red")
    replies = [lookahead.reply(model, state, seed, 0) for seed in range(600)]
    assert replies[:50] == [lookahead.reply(model, state, seed, 0) for seed in range(50)]
    assert replies[:50] != [lookahead.reply(model, state, seed, 1) for seed in range(50)], "every game has its own luck"
    p = model.probabilities(state, "ban", "red") ** model.heat(state, "ban")
    champion, n = Counter(replies).most_common(1)[0]
    assert n / 600 == pytest.approx((p / p.sum())[model.cidx[champion]], abs=0.06) and len(set(replies)) > 10


def test_a_look_back_agrees_with_the_plan_page(model, teams):
    us, (them, *_) = teams
    start = planner.plan(model, us, them)
    role = start["targets"][0]["role"]
    r, theirs, lists = ROLES.index(role), comfort(model, them, role), {}

    def choose(state):
        """The first champion on the plan's list that somebody of ours could play, and else what suits this game."""
        action, n = state.next_turn()[0], len(state.fearless_locked) // 10
        if n not in lists:
            lists[n] = planner.take_order(lookahead.pool(model, us, them, role, games_played=n, gone=state.fearless_locked))
        wanted = [c["champion"] for c in lists[n]] if action == "pick" and not theirs & set(state.picks("blue")) else []
        return model.advise(state, "blue", planned=tuple(wanted))["suggested"][0]["champion"]
    played = rehearse(model, us, them, 3, choose)
    for n in range(1, 6):
        games = played[:n]
        so_far = {"past_bans": ban_memory({us: g["bans"]["us"], them: g["bans"]["them"]} for g in games)}
        back = lookahead.review(model, us, them, games, role, **so_far)
        gone = {c for g in games for c in (*g["us"], *g["them"])}
        target = back["target"]
        assert target["left"] == len(theirs - gone) and target["of"] == len(theirs) and target["took"] == [c for c in games[-1]["us"] if c in theirs]
        if n < 5:
            now = next(t for t in planner.plan(model, us, them, games_played=n, gone=gone, **so_far)["targets"] if t["role"] == role)
            assert target["off"] == now["lean"] and back["usual"] is None
            assert target["without"] is None if not target["took"] else target["without"] < target["off"]
    assert target["off"] is None and back["usual"]["them"] == start["boards"]["none"]["late_them"] and back["late"] == [3, 4, 5]
    for seats, team in ((back["games"][4]["us"], us), (back["games"][4]["them"], them)):
        assert [s["role"] for s in seats] == list(ROLES)
        assert all(s["off"] is (s["champion"] not in comfort(model, team, s["role"])) for s in seats)
    assert sum(back["games"][g]["them"][r]["off"] for g in (2, 3, 4)) >= 2, "and in this one, the plan worked"


def test_somebody_new_takes_the_role_thats_left(model, teams):
    us, (them, *_) = teams
    picks = [next(c for i, c in enumerate(model.champions) if model.role_dist[r, i] > 0.9) for r in range(4)]
    seats = lookahead.review(model, us, them, [{"us": ["Somebody", *picks], "them": picks}], None)["games"][0]
    assert [s["champion"] for s in seats["us"]] == [*picks, "Somebody"] and seats["us"][4]["off"]
    assert seats["them"][4]["champion"] is None


def test_the_draft_room_asks_over_the_api(teams):
    us, (them, *_) = teams
    client = TestClient(api.app)
    draft = {"us": us, "them": them, "us_side": "blue", "first_side": "red"}
    assert "reply" not in client.post("/api/draft", json=draft).json()
    said = client.post("/api/draft", json=draft | {"seed": 7}).json()
    assert said["reply"] == client.post("/api/draft", json=draft | {"seed": 7}).json()["reply"] not in ("", None)
    ours = client.post("/api/draft", json=draft | {"seed": 7, "actions": [{"action": "ban", "side": "red", "champion": said["reply"]}]}).json()
    assert ours["turn"]["ours"] and "reply" not in ours

    series = {"us": us, "them": them, "best_of": 3}
    aim = client.post("/api/plan", json=series).json()["targets"][0]
    names = [x["champion"] for x in aim["order"]][:3]
    question = series | {"role": aim["role"], "begins": "us", "drafted": NO_BANS, "champions": names}
    found = client.post("/api/lookahead", json=question)
    assert found.status_code == 200 and found.json()["late"] == [2, 3] and [o["champion"] for o in found.json()["options"]] == names
    game = {"us": names[0], "them": "Nobody"}
    played = [{side: [c] for side, c in game.items()}]
    back = client.post("/api/review", json=series | {"played": played, "role": aim["role"]}).json()
    assert back["target"]["took"] == names[:1] and back["target"]["without"] < back["target"]["off"] and back["late"] == [2, 3]
    disabled = {"edits": {"disabled": names[:1]}}
    assert [o["champion"] for o in client.post("/api/lookahead", json=question | disabled).json()["options"]] == names[1:]
    played_without = [{"us": names[1:2], "them": []}]
    back = client.post("/api/review", json=series | disabled | {"played": played_without, "role": aim["role"]}).json()["target"]
    assert back["took"] == names[1:2] and back["left"] == back["of"] - 2, "one is picked, and one is disabled"
    assert client.post("/api/review", json=series).status_code == 400
    assert client.post("/api/lookahead", json=question | {"played": played * 3}).status_code == 400
    assert client.post("/api/lookahead", json=question | {"begins": None}).status_code == 422, "who picks first is settled when a draft begins"
