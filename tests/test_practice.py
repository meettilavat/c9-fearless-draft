"""What to practice, and what one pick is worth."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from fearless import planner, practice
from fearless.api import app
from fearless.config import PROJECT_ROOT, ROLES
from fearless.data import Store, get_store
from fearless.draft import get_model
from fearless.rosters import Edits, apply_edits

US, THEM = "t0", "t1"
client = TestClient(app)


def set_runs(patch, n):
    for name in ("RUNS", "SCREEN", "WORTH_RUNS"):
        patch.setattr(practice, name, n)


@pytest.fixture(scope="module", autouse=True)
def fewer_runs():
    with pytest.MonkeyPatch.context() as patch:
        set_runs(patch, 200)
        yield


@pytest.fixture(scope="module")
def model():
    return get_model(get_store())


@pytest.fixture(scope="module")
def report(model, fewer_runs):
    return practice.report(model, US, THEM)


def points(x):
    return round(x * 100)


def names(rows):
    return [row["champion"] for row in rows]


def by_role(report):
    return {p["role"]: p for p in report["players"]}


# ---- what to practice ------------------------------------------------------------------------------
def test_suggestions_are_champions_a_player_could_add(model, report):
    exposure = [p["now"] for p in report["players"]]
    assert exposure == sorted(exposure, reverse=True) and len(exposure) == 5
    for p in report["players"]:
        r, off = ROLES.index(p["role"]), [points(c["off"]) for c in p["learn"]]
        assert len(off) <= practice.TRY and off == sorted(off)
        for c in p["learn"]:
            assert not model.comfort(US)[r, model.cidx[c["champion"]]] and model.role_dist[r, model.cidx[c["champion"]]] > 0.15
            assert c["drop"] >= practice.LEAST and c["off"] < p["now"] and 0 <= c["there"] <= c["free"] <= 1
        assert not p["then"] or (p["then"]["champion"] == names(p["learn"])[1] and p["then"]["off"] < p["learn"][0]["off"])
    assert report["answer"]["role"] == next(p["role"] for p in report["players"] if p["learn"])


def test_adding_the_champion_shows_exactly_what_was_promised(model, report):
    role = report["answer"]["role"]
    before, best = by_role(report)[role], by_role(report)[role]["learn"][0]
    ready = apply_edits(model, Edits(pools={before["player_id"]: {best["champion"]: "ready"}}))
    after = by_role(practice.report(ready, US, THEM))[role]
    assert (after["now"], after["normal"]) == (best["off"], report["answer"]["normal"]) and after["comfort"] == before["comfort"] + 1
    assert best["champion"] not in names(after["learn"])


def test_champions_that_are_gone_or_ruled_out_are_not_suggested(report):
    one, other = [p for p in report["players"] if p["learn"]][:2]
    wont, gone = (p["learn"][0]["champion"] for p in (one, other))
    body = {"us": US, "them": THEM, "played": [{"us": [gone], "them": []}], "edits": {"lineups": {}, "pools": {one["player_id"]: {wont: "off"}}}}
    after = client.post("/api/practice", json=body).json()
    assert wont not in names(by_role(after)[one["role"]]["learn"]) and all(gone not in names(p["learn"]) for p in after["players"])


def test_players_we_know_nothing_about_get_no_numbers(model):
    m = apply_edits(model, Edits(lineups={US: {"bot": "new:Somebody"}}))
    last = practice.report(m, US, THEM, best_of=1)["players"][-1]
    assert (last["player"], last["known"]) == ("Somebody", False) and not {"now", "normal", "learn"} & set(last)
    m = apply_edits(model, Edits(lineups={US: {role: f"new:{role}" for role in ROLES}}))
    r = practice.report(m, US, THEM, best_of=1)
    assert r["answer"] is None and not any(p["known"] for p in r["players"])


@pytest.mark.parametrize(("best_of", "played", "late"), [(1, 0, [1]), (3, 0, [2, 3]), (5, 3, [4, 5]), (3, 2, [3])])
def test_late_games(model, monkeypatch, best_of, played, late):
    set_runs(monkeypatch, 40)
    assert practice.report(model, US, THEM, best_of, played)["late"] == late
    w = practice.worth(model, US, THEM, "mid", best_of=best_of, games_played=played)
    assert (w["late"], w["game"]) == (late, played + 1)


# ---- what a pick is worth --------------------------------------------------------------------------
def test_picks_are_sorted_by_what_they_do(model, monkeypatch):
    set_runs(monkeypatch, 800)
    w = practice.worth(model, US, THEM, "top")
    gains = [points(p["gain"]) for p in w["picks"]]
    assert set(names(w["picks"])) == {model.champions[i] for i in np.flatnonzero(model.comfort(THEM)[0])}
    assert gains == sorted(gains, reverse=True) and w["picks"][0]["clear"] and gains[0] >= 3
    assert all(p["can"] is (p["stage_games"] > 0) and 0 <= p["get"] <= 1 for p in w["picks"])


def test_a_planned_pick_is_compared_like_the_others(model):
    """Our player in that role can only play one of them, so planning one must not make the rest look useless."""
    plain = practice.worth(model, US, THEM, "top")
    first, second, third = names(plain["picks"])[:3]
    assert practice.worth(model, US, THEM, "top", wants={0: {"pick": [first], "ban": []}}) == plain
    left = practice.worth(model, US, THEM, "top", games_played=1, gone={first}, wants={1: {"pick": [], "ban": [second]}})
    assert third in names(left["picks"]) and not {first, second} & set(names(left["picks"]))


def test_we_only_say_we_dont_know_when_we_dont(model):
    new = apply_edits(model, Edits(lineups={US: {"top": "new:Somebody"}}))
    ours = [p for p in practice.worth(new, US, THEM, "top")["picks"] if p["player"] == "Somebody"]
    assert ours and all(p["can"] is None for p in ours)
    never = next(p for p in practice.worth(model, US, THEM, "top")["picks"] if p["can"] is False)
    ready = apply_edits(model, Edits(pools={model.lineup[US]["top"]: {never["champion"]: "ready"}}))
    row = next(p for p in practice.worth(ready, US, THEM, "top")["picks"] if p["champion"] == never["champion"])
    assert row["can"] is True and row["stage_games"] == 0, "a coach's rating is not a stage game"


# ---- noise, the API, and the check on real matches ---------------------------------------------------
def test_small_and_noisy_differences_dont_count():
    noise = np.random.default_rng(1).normal(size=500)
    assert practice.clear(np.full(500, 0.05)) and practice.clear(0.3 + noise)
    assert not any(practice.clear(x) for x in (np.zeros(500), np.full(500, -0.05), np.full(500, 0.01), 0.03 + noise))


def test_answers_are_kept(monkeypatch):
    body = {"us": US, "them": THEM, "best_of": 1, "role": "top"}
    first = {path: client.post(path, json=body).json() for path in ("/api/practice", "/api/worth")}
    monkeypatch.setattr(practice, "report", None)
    monkeypatch.setattr(practice, "worth", None)
    assert all(client.post(path, json=body).json() == answer for path, answer in first.items())


@pytest.mark.parametrize(("path", "change", "status"), [
    ("practice", {"them": US}, 400), ("practice", {"them": "nobody"}, 404),
    ("practice", {"best_of": 1, "played": [{"us": [], "them": []}]}, 400),
    ("worth", {"role": "adc"}, 422), ("worth", {"strength": "hard"}, 422),
    ("worth", {"edits": {"lineups": {THEM: {"top": "new:Somebody"}}, "pools": {}}}, 400),
])
def test_bad_requests_say_what_is_wrong(path, change, status):
    r = client.post(f"/api/{path}", json={"us": US, "them": THEM, "role": "top", **change})
    assert r.status_code == status and r.json()["detail"]


def test_it_also_works_without_threads(monkeypatch):
    def no_threads(*_):
        raise RuntimeError("can't start new thread")  # what the browser demo says
    monkeypatch.setattr(planner, "ThreadPoolExecutor", no_threads)
    assert planner.side_by_side(str, [1, 2]) == ["1", "2"]


def test_the_check_on_stage_runs_on_the_made_up_league():
    found = practice.on_stage(get_store())
    assert set(practice.ON_STAGE) < set(found) and found["pairs"] >= found["players"] > 5 and abs(found["change"]) < 1


@pytest.mark.skipif(not (PROJECT_ROOT / "data" / "index.sqlite").exists(), reason="needs the licensed GRID data")
def test_the_page_quotes_what_real_matches_say():
    found = practice.on_stage(Store(PROJECT_ROOT / "data" / "index.sqlite"))
    assert {k: found[k] for k in practice.ON_STAGE} == practice.ON_STAGE and found["z"] < -3
