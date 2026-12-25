"""The HTTP API the web app talks to."""
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fearless import api, backtest, cli, draft as draft_module
from fearless.api import app
from fearless.config import RESULTS_PATH, ROLES
from fearless.data import get_store
from fearless.draft import WEIGHTS_PATH, DraftState

client = TestClient(app)


@pytest.fixture(scope="module")
def meta():
    return client.get("/api/meta").json()


def draft(meta, **body):
    return client.post("/api/draft", json={"us": meta["us"], "them": meta["them"], **body})


def test_meta_has_what_the_app_needs(meta):
    assert meta["data"]["demo"] is True and len(meta["teams"]) == 10 and meta["us"] != meta["them"]
    assert all(set(t["lineup"]) == set(ROLES) for t in meta["teams"]) and len(meta["draft_order"]) == 20
    assert 0 < meta["season"]["first_wins"] < meta["season"]["games"]


def test_player_page(meta):
    pid = meta["teams"][0]["lineup"]["top"]["id"]
    p = client.get(f"/api/players/{pid}").json()
    assert p["usual"] == "top" and p["stage_games"] == sum(c["games"] for c in p["champions"]) > 0
    assert client.get("/api/players/new:Nobody").json()["champions"] == []


@pytest.mark.parametrize(("us_side", "first_side"), [("blue", "blue"), ("blue", "red"), ("red", "blue"), ("red", "red")])
def test_a_whole_draft_in_every_side_and_order(meta, us_side, first_side):
    actions, order = [], [(a["action"], a["who"]) for a in meta["draft_order"]]
    for step, (action, who) in enumerate(order):
        r = draft(meta, us_side=us_side, first_side=first_side, actions=actions, locked=["Azir"]).json()
        side = first_side if who == "first" else {"blue": "red", "red": "blue"}[first_side]
        assert r["turn"] == {"seq": step + 1, "action": action, "side": side, "ours": side == us_side}
        choice = (r["suggested"] if side == us_side else r["predicted"])[0]
        assert choice["champion"] not in {"Azir", *(a["champion"] for a in actions)}
        actions.append({"action": action, "side": side, "champion": choice["champion"]})
    done = draft(meta, us_side=us_side, first_side=first_side, actions=actions).json()
    assert done["turn"] is None and all(sorted(done["roles"][s].values()) == sorted(ROLES) for s in ("blue", "red"))
    assert sum(c["gone"] for row in done["pools"]["us"] for c in row["champions"]) > 0


def test_planned_champions_come_first_with_their_reasons(meta):
    usual = [a["champion"] for a in draft(meta, us_side="blue").json()["suggested"]]
    free = [c["name"] for c in meta["champions"] if c["name"] not in usual][:2]
    r = draft(meta, us_side="blue", planned=[*free, "Azir", "Brand New Champion", free[0]], locked=["Azir"]).json()
    names = [a["champion"] for a in r["suggested"]]
    assert names[:2] == free and len(names) == len(set(names)) == len(usual) + 2 and not {"Azir", "Brand New Champion"} & set(names)
    assert all(a["player"] and a["ours"] is not None and a["theirs"] is not None for a in r["suggested"])
    theirs = draft(meta, us_side="red", planned=free).json()
    assert theirs["suggested"] == [] and len(theirs["predicted"]) == 6, "pins are ours, they say nothing about the opponent"


def test_missed_bans_and_unknown_champions_are_accepted(meta):
    actions = [{"action": "ban", "side": "blue", "champion": ""}, {"action": "ban", "side": "red", "champion": "Brand New Champion"}]
    r = draft(meta, actions=actions)
    assert r.status_code == 200 and r.json()["turn"]["seq"] == 3


def test_plan_after_a_played_game(meta):
    first = client.post("/api/plan", json={"us": meta["us"], "them": meta["them"], "best_of": 3}).json()
    picks = [c for c, _ in (first["boards"]["none"]["likely"][0][0][r][0] for r in range(5))]
    other = [next(c for c, _ in first["boards"]["none"]["likely"][1][0][r] if c not in picks) for r in range(5)]
    p = client.post("/api/plan", json={"us": meta["us"], "them": meta["them"], "best_of": 3, "played": [{"us": picks, "them": other}],
                                       "wants": {"2": {"pick": [], "ban": ["Ahri"]}}, "first": "them"}).json()
    assert p["games"] == [2, 3] and p["first_pick"] is None and set(p["played"][0]["us"].values()) == set(picks)
    gone = {c for game in p["boards"]["none"]["likely"][0] for role in game for c, _ in role}
    assert not gone & {*picks, *other}


def test_bad_requests_say_what_is_wrong(meta):
    us, them = meta["us"], meta["them"]
    assert client.post("/api/plan", json={"us": us, "them": us}).status_code == 400
    assert client.post("/api/plan", json={"us": us, "them": them, "best_of": 1, "played": [{"us": [], "them": []}]}).status_code == 400
    assert client.post("/api/plan", json={"us": us, "them": "nobody"}).status_code == 404
    assert client.post("/api/scout", json={"team": "nobody"}).status_code == 404
    assert client.get("/api/series/nope").status_code == 404 and client.get("/api/nope").status_code == 404


def test_scouting_report_only_calls_out_clear_differences(meta):
    r = client.post("/api/scout", json={"team": meta["them"]}).json()
    assert r["games"] > 10 and len(r["players"]) == 5 and r["draft"]["games"] == r["games"]
    assert all(s["z"] >= 3 for s in r["standouts"] if s["kind"] != "player")
    assert r["record"]["wins"] + r["record"]["losses"] == r["games"]
    assert client.post("/api/scout", json={"team": meta["them"], "last": 10}).json()["games"] == 10


def test_replay_knows_only_earlier_days(meta):
    rows = client.get("/api/series", params={"team": meta["us"], "limit": 5}).json()
    assert len(rows) == 5 and all(r["teams"][0] == next(t["name"] for t in meta["teams"] if t["id"] == meta["us"]) for r in rows)
    r = client.get(f"/api/series/{rows[0]['series_id']}").json()
    assert r["actions"] == 20 * len(r["games"]) and 0 <= r["top1"] <= r["top5"] <= r["actions"]
    for g in r["games"]:
        assert {p["champion"] for p in g["played"]} == {s["champion"] for s in g["steps"] if s["action"] == "pick"}
        for p in g["played"]:  # champions are listed under the team that picked them
            assert (p["side"], p["champion"]) in {(s["side"], s["champion"]) for s in g["steps"]}


def test_the_first_day_in_the_data_is_left_out():
    """Nothing was known before it, so there's nothing to compare the matches of that day with."""
    first = min(get_store().series.values(), key=lambda s: s.scheduled)
    us, them = first.games[0].blue, first.games[0].red
    assert first.series_id not in [r["series_id"] for r in client.get("/api/series?limit=1000").json()]
    assert client.get(f"/api/series/{first.series_id}").status_code == client.get(f"/api/follow/{first.series_id}").status_code == 404
    r = client.get(f"/api/meetings?us={us}&them={them}&season={first.scheduled.year}")
    assert r.status_code == 200 and first.series_id not in [m["series_id"] for m in r.json()["meetings"]]


def test_backtest_on_made_up_data_leaves_the_published_results_alone(monkeypatch, capsys):
    before = WEIGHTS_PATH.read_bytes(), RESULTS_PATH.read_bytes()
    monkeypatch.setattr("sys.argv", ["fearless-backtest", "--start", "2026-07-01"])
    backtest.main()
    assert "made up" in capsys.readouterr().out and before == (WEIGHTS_PATH.read_bytes(), RESULTS_PATH.read_bytes())


def test_published_results_back_up_what_the_proof_page_says():
    """The headings on that page are written by hand. If a new backtest no longer supports them, this fails."""
    licensed = client.get("/api/proof").json()
    for p in (licensed, licensed["public"]):
        off = [b["adjusted"] for b in p["drain"]["bins"]]
        assert off == sorted(off) and off[-1] > 1.5 * off[0] and p["drain"]["z"] > 3, "draining a pool pushes players off comfort"
        assert all(abs(b["said"] - b["happened"]) < 0.1 for b in p["series"]["reliability"]), "the forecasts hold up"
        assert p["series"]["high_third"] > 3 * p["series"]["low_third"], "it knows who is safe"
        for kind in ("pick", "ban"):
            model, popular = p["actions"][kind]["model"], p["actions"][kind]["popular_open"]
            assert model["top5"] > 0.5, "it sees more than half of all picks and bans coming"
            assert model["top5"] > popular["top5"] + 0.03, "the most popular champions for the open roles do worse"
        strength, with_draft = p["winners"]["strength"], p["winners"]["strength_and_draft"]
        assert abs(with_draft["accuracy"] - strength["accuracy"]) < 0.02, "it can't tell you who wins"


def test_the_web_app_never_serves_files_outside_its_folder():
    for path in ("/..%2f..%2fpyproject.toml", "/%2e%2e/%2e%2e/pyproject.toml", "/..%5c..%5cpyproject.toml"):
        assert "[project]" not in client.get(path).text
    assert "index.html" in api.PAGES


def test_an_address_never_makes_the_server_look_at_another_computer(monkeypatch):
    """On Windows, //host/share is a path, and asking whether it exists sends the user's sign-in to that host."""
    looked = []
    monkeypatch.setattr(Path, "is_file", lambda self: looked.append(self))
    monkeypatch.setattr(Path, "resolve", lambda self: looked.append(self))
    for path in ("//example.invalid/share/x", "/%5c%5cexample.invalid%5cshare%5cx", "/C:/Windows/win.ini"):
        assert client.get("http://testserver" + path).text == (api.WEB_DIST / "index.html").read_text(encoding="utf-8")
    assert not looked


def test_a_past_series_doesnt_keep_its_model_for_ever(monkeypatch):
    monkeypatch.setattr(draft_module, "DraftModel", lambda store, day: (store, day))
    monkeypatch.setattr(draft_module, "_MODEL_CACHE", {})
    draft_module.get_model("store")
    for day in range(1, 29):
        draft_module.get_model("store", datetime(2026, 2, day))
    kept = list(draft_module._MODEL_CACHE)
    assert kept[0] == "latest" and kept[-1] == "2026-02-28" and len(kept) == draft_module.KEPT_DAYS + 1


def test_disabled_champions_dont_make_it_a_later_game(meta):
    """Ten of them are as many as one game takes out, but it's still the first game."""
    names = [c["name"] for c in meta["champions"][:10]]
    body = {"first_side": "red", "edits": {"disabled": names}}
    m = api.model_for(api.Edits(disabled=names))
    first = DraftState(meta["us"], meta["them"], [], set(names), "red", earlier=0)
    assert first.stage == 0 and DraftState(meta["us"], meta["them"], [], set(names)).stage == 1
    expected = dict(m.predict(first, top=5))
    assert {a["champion"]: a["probability"] for a in draft(meta, **body).json()["predicted"][:5]} == pytest.approx(expected, abs=0.001)


def test_only_five_champions_a_team(meta):
    game = {"us": ["Ahri"] * 6, "them": []}
    assert client.post("/api/plan", json={"us": meta["us"], "them": meta["them"], "played": [game]}).status_code == 422


def test_a_player_page_has_every_role_they_have_played():
    m, _ = api.rosters.live()
    pid = next(iter(m.player_role))
    assert client.get(f"/api/players/{pid}").json()["roles"] == [r for r in ROLES if m.player_role[pid][r]]


def test_a_replay_says_nothing_about_a_substitute(monkeypatch):
    """What it said that morning was about the five who began the series."""
    s = get_store()
    series = next(x for x in reversed(s.series.values()) if len(x.games) > 1 and api.drafts_of(s, x))
    second = series.games[1]
    changed = [replace(p, player_id="sub", player="Sub") if i == 0 else p for i, p in enumerate(second.picks)]
    monkeypatch.setattr(second, "picks", changed)
    games = client.get(f"/api/series/{series.series_id}").json()["games"]
    said = {(g["number"], p["player"]): p["said"] for g in games for p in g["played"]}
    assert said[2, "Sub"] is None and sum(x is not None for (n, _), x in said.items() if n == 2) == 9


def test_a_kept_plan_is_only_for_the_same_question(meta):
    """Who picks first is part of it."""
    ask = {"us": meta["us"], "them": meta["them"], "best_of": 1}
    ours, theirs, again = (client.post("/api/plan", json=ask | {"first": first}).json() for first in ("us", "them", "us"))
    assert ours == again and ours["boards"] != theirs["boards"]


def test_on_this_computer_the_app_only_answers_to_its_own_names(monkeypatch, capsys):
    """A page on the web can point a name of its own to 127.0.0.1. The browser would let it read what comes back."""
    started = []
    monkeypatch.setattr("uvicorn.run", lambda app, **where: started.append(app))
    cli.serve("127.0.0.1", 8000)
    cli.serve("0.0.0.0", 8000)
    here, everywhere = started
    names = {"localhost": 200, "127.0.0.1:8000": 200, "rebound.example": 400}
    assert {n: TestClient(here).get("/api/proof", headers={"host": n}).status_code for n in names} == names
    assert TestClient(everywhere).get("/api/proof", headers={"host": "pc-of-the-coach"}).status_code == 200
