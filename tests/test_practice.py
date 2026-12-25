"""What to practice."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from fearless import planner, practice
from fearless.api import app
from fearless.config import ROLES
from fearless.data import get_store
from fearless.draft import get_model
from fearless.rosters import Edits, apply_edits
from fearless.simulate import LEAST

US, THEM = "t0", "t1"
client = TestClient(app)


def set_runs(patch, n):
    for name in ("RUNS", "SCREEN"):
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
            assert c["drop"] >= LEAST and c["off"] < p["now"] and 0 <= c["there"] <= c["free"] <= 1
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


def test_they_go_after_us_the_way_we_go_after_them(model, monkeypatch):
    set_runs(monkeypatch, 1000)
    exposed = {p["role"]: p["now"] for p in practice.report(model, US, THEM)["players"]}
    for t in planner.plan(model, THEM, US, runs=1000)["targets"]:
        assert exposed[t["role"]] == pytest.approx(t["lean"], abs=0.06), "the Plan page of the other team says the same"


# ---- noise, the API, and the check on real matches ---------------------------------------------------
def test_small_and_noisy_differences_dont_count():
    noise = np.random.default_rng(1).normal(size=500)
    assert practice.clear(np.full(500, 0.05)) and practice.clear(0.3 + noise)
    assert not any(practice.clear(x) for x in (np.zeros(500), np.full(500, -0.05), np.full(500, 0.01), 0.03 + noise))


def test_answers_are_kept(monkeypatch):
    body = {"us": US, "them": THEM, "best_of": 1}
    first = client.post("/api/practice", json=body).json()
    monkeypatch.setattr(practice, "report", None)
    assert client.post("/api/practice", json=body).json() == first


@pytest.mark.parametrize(("change", "status"), [
    ({"them": US}, 400), ({"them": "nobody"}, 404), ({"best_of": 9}, 422), ({"best_of": 1, "played": [{"us": [], "them": []}]}, 400)])
def test_bad_requests_say_what_is_wrong(change, status):
    r = client.post("/api/practice", json={"us": US, "them": THEM, **change})
    assert r.status_code == status and r.json()["detail"]


def test_it_also_works_without_threads(monkeypatch):
    def no_threads(*_):
        raise RuntimeError("can't start new thread")  # what the browser demo says
    monkeypatch.setattr(planner, "ThreadPoolExecutor", no_threads)
    assert planner.side_by_side(str, [1, 2]) == ["1", "2"]
