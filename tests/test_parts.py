"""The check of what the plan does, and which part of it does the work."""
import pytest

from fearless import parts, planner, rosters


@pytest.fixture(scope="module")
def model():
    return rosters.live()[0]


@pytest.fixture(scope="module")
def pool(model):
    us, them = list(model.lineup)[:2]
    usual = planner.simulate(model, us, them, 5, 200, seed=1)
    return next(p for role in planner.ROLES if len(p := planner.theirs(model, us, them, role, usual, [2, 3, 4], set())) > 5)


def test_every_variant_changes_only_what_its_name_says(pool):
    plans = parts.variants(pool, list(range(5)), 5)
    lean = plans["lean"]
    assert plans["usual"] == {}
    for g in range(5):
        assert not plans["bans"][g]["theirs"] and not plans["bans"][g]["else"] and plans["bans"][g]["bans"] == lean[g]["bans"]
        assert plans["picks"][g] == {**lean[g], "deny": []}
        assert plans["commit"][g] == {**lean[g], "bans": planner.STRENGTH["commit"]}
        assert bool(plans["early"][g]["deny"]) and bool(lean[g]["deny"]) == (g >= 2)
        assert plans["early"][g]["theirs"] == lean[g]["theirs"]
    everything = [c for g in range(5) for c in lean[g]["theirs"]]
    assert [c for g in range(5) for c in plans["reversed"][g]["theirs"]] != everything
    assert {c for x in plans["random"].values() for c in (*x["theirs"], *x["else"])} == {c for x in lean.values() for c in (*x["theirs"], *x["else"])}


def test_the_plan_does_more_than_its_parts(model, monkeypatch):
    monkeypatch.setattr(parts, "RUNS", 200)
    out = parts.measure(model, pairs=6, workers=1)
    assert out["matchups"] <= 6 and out["targets"] <= 2 * out["matchups"]
    assert out["usual"]["points"] == 0
    assert out["commit"]["points"] > out["lean"]["points"] > max(out["bans"]["points"], out["picks"]["points"]) > 0
    for name in ("lean", "commit"):
        assert out[name]["target"] == pytest.approx(out["usual"]["target"] + out[name]["points"] / 100, abs=0.002)
