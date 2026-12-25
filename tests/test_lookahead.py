"""The draft room: what we suggest, what a step does to the rest of the series, and the other team drafting by itself."""
from collections import Counter
from itertools import permutations

import pytest
from fastapi.testclient import TestClient

from fearless import api, lookahead, planner
from fearless.config import ROLES
from fearless.data import DRAFT_ORDER, draft_order
from fearless.draft import DraftState, ban_memory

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

    for them in others[:3]:
        for seed in (0, 1):
            for game in rehearse(model, us, them, seed, first):
                assert any(all(map(can_play, order, game["us"])) for order in permutations(ROLES)), game["us"]


def pool(model, team, role) -> set[str]:
    return {model.champions[i] for i in model.comfort(team)[ROLES.index(role)].nonzero()[0]}


def test_the_pick_the_plan_names_comes_first_and_then_what_we_take_if_its_gone(model, teams):
    us, others = teams
    for them in others[:3]:
        plan = planner.plan(model, us, them, first="us")
        target = plan["targets"][0]
        ahead = lookahead.ahead(model, us, them, target["role"], NO_BANS, "us")
        first, *rest = ahead["options"]
        assert [first["champion"]] == [c for c, _ in plan["boards"][f"{target['role']}:lean"]["take"][0]] and first["planned"]
        order = [c["champion"] for c in target["order"]]
        assert rest and [o["champion"] for o in rest] == [c for c in order[1:] if c in {o["champion"] for o in rest}]
        assert ahead["late"] == [3, 4, 5] and all(o["off"] > ahead["base"] + 0.02 and o["player"] for o in ahead["options"]) and first["same"]
        assert first["off"] == pytest.approx(target["lean"], abs=0.05), "about what the Plan page says"

        gone = lookahead.ahead(model, us, them, target["role"], [first["champion"], *NO_BANS[1:]], "us")["options"]
        assert gone[0]["champion"] == rest[0]["champion"] and not {"planned": True}.items() <= gone[0].items()


def test_a_pick_is_only_tried_for_a_player_who_still_needs_one(model, teams):
    """However much it would hurt their jungler, we can't play two junglers ourselves."""
    us, others = teams
    tried = 0
    for them in others[:3]:
        for role in ("top", "jungle", "mid"):
            r, theirs = ROLES.index(role), pool(model, them, role)
            ours = next(c for i, c in enumerate(model.champions) if model.role_dist[r, i] > 0.9 and c not in theirs)
            before = lookahead.ahead(model, us, them, role, NO_BANS, "us")["options"]
            two = [c for c in model.champions if c not in theirs | {ours}][:2]
            after = lookahead.ahead(model, us, them, role, [*NO_BANS, ours, *two], "us")["options"]
            assert before[0]["role"] == role and all(o["role"] != role for o in after), (ours, after)
            tried += len(before)
            taken = lookahead.ahead(model, us, them, role, [*NO_BANS, before[0]["champion"], *two], "us")
            assert taken["options"] == [] and "base" not in taken, "one of theirs per game is the plan"
    assert tried > 10


def test_there_is_nothing_to_find_out(model, teams):
    us, (them, *_) = teams
    nothing = {"their turn": (NO_BANS, "them"), "a ban in game 1": ([], "us"), "somebody new was picked": ([*NO_BANS, "Nobody", "Nobody else", "Nobody"], "us"),
               "the draft is over": ([""] * 20, "us")}
    for why, (drafted, first) in nothing.items():
        ahead = lookahead.ahead(model, us, them, "top", drafted, first)
        assert ahead["options"] == [] and "base" not in ahead, why
    assert lookahead.ahead(model, us, them, "top", ["Nobody", *NO_BANS[1:]], "us") == lookahead.ahead(model, us, them, "top", NO_BANS, "us"), \
        "a ban of somebody new changes nothing"


def test_late_bans_go_at_the_target_but_spare_what_we_mean_to_pick(model, teams):
    us, others = teams
    for them in others[:3]:
        role = planner.plan(model, us, them)["targets"][0]["role"]
        r, theirs = ROLES.index(role), sorted(pool(model, them, role))
        assert lookahead.ahead(model, us, them, role, [], "us", games_played=1)["options"] == [], "a ban before the late games"
        late = {"games_played": 2, "gone": {*theirs[::2]}}  # half of what they play is gone, so one ban can make a difference
        target = next(t for t in planner.plan(model, us, them, first="us", **late)["targets"] if t["role"] == role)
        mine = target["order"][0]["champion"]
        ahead = lookahead.ahead(model, us, them, role, [], "us", **late)
        off, champions = [o["off"] for o in ahead["options"]], {o["champion"] for o in ahead["options"]}
        assert champions and champions <= {*theirs[1::2]} - {mine} and off == sorted(off, reverse=True) and off[-1] > ahead["base"] + 0.02
        planned = lookahead.ahead(model, us, them, role, [], "us", wants={2: {"pick": [], "ban": [mine]}}, **late)["options"]
        assert planned[0]["champion"] == mine and planned[0]["planned"], "unless the coach wants it banned"

        played = max((model.cidx[c] for c in theirs[1::2]), key=lambda i: model.role_dist[r, i])
        others_ = [c for c in model.champions if c not in theirs][:5]
        drafted = [*NO_BANS, others_[0], model.champions[played], *others_[1:]]  # they have a champion for the target
        assert model.assign_roles(them, [model.champions[played], *others_[1:3]]).get(model.champions[played]) == role
        after = lookahead.ahead(model, us, them, role, drafted, "them", **late)
        assert DRAFT_ORDER[len(drafted)] == ("ban", "second") and after["options"] == [] and "base" not in after, "too late to ban"


def test_the_other_team_mostly_does_what_we_expect(model, teams):
    us, (them, *_) = teams
    state = DraftState(us, them, first="red")
    replies = [lookahead.reply(model, state, seed, 0) for seed in range(600)]
    assert replies[:50] == [lookahead.reply(model, state, seed, 0) for seed in range(50)]
    p = model.probabilities(state, "ban", "red") ** model.weights["temperature"]["ban"]
    champion, n = Counter(replies).most_common(1)[0]
    assert n / 600 == pytest.approx((p / p.sum())[model.cidx[champion]], abs=0.06) and len(set(replies)) > 10


def test_a_look_back_agrees_with_the_plan_page(model, teams):
    us, (them, *_) = teams
    start = planner.plan(model, us, them)
    role = start["targets"][0]["role"]
    r, theirs = ROLES.index(role), pool(model, them, role)

    def choose(state):
        look = lookahead.ahead(model, us, them, role, [c for _, _, c in state.actions], "us" if state.first == "blue" else "them",
                               games_played=len(state.fearless_locked) // 10, gone=state.fearless_locked, past_bans=state.past_bans)
        return (look["options"] or model.advise(state, "blue")["suggested"])[0]["champion"]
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
        assert all(s["off"] is (s["champion"] not in pool(model, team, s["role"])) for s in seats)
    assert all(back["games"][g]["them"][r]["off"] for g in (2, 3, 4)), "and in this one, the plan worked"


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
    ahead = client.post("/api/lookahead", json=series | {"role": "top", "first": "us", "drafted": NO_BANS})
    assert ahead.status_code == 200 and ahead.json()["late"] == [2, 3] and ahead.json()["options"]
    game = {"us": ahead.json()["options"][0]["champion"], "them": "Nobody"}
    played = [{side: [c] for side, c in game.items()}]
    back = client.post("/api/review", json=series | {"played": played, "role": "top"}).json()
    assert back["target"]["took"] == [game["us"]] and back["target"]["without"] < back["target"]["off"] and back["late"] == [2, 3]
    assert client.post("/api/review", json=series).status_code == 400
    assert client.post("/api/lookahead", json=series | {"role": "top", "first": "us", "played": played * 3}).status_code == 400
    assert client.post("/api/lookahead", json=series | {"role": "top"}).status_code == 422, "who picks first is settled when a draft begins"
