"""Following a series: reading a match feed, and what the app tells while it reads. Every feed in here is made up."""
import asyncio
import json
from compression import zstd
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from fearless import follow, planner
from fearless.api import app
from fearless.config import ROLES
from fearless.data import draft_order, get_store
from fearless.draft import bans_before
from fearless.index import extract_series

client = TestClient(app)
STORE = get_store()
FINAL = max((s for s in STORE.series.values() if s.format == "best-of-5"), key=lambda s: (len(s.games), s.scheduled))
SHORT = next(s for s in STORE.series.values() if s.format == "best-of-3" and len(s.games) == 3 and s.scheduled.year == 2026)


@pytest.fixture
def quick(monkeypatch):
    """Skips the simulations behind the plan. One test below runs them."""
    monkeypatch.setattr(follow.Watch, "_plan", lambda self, played, gone: {"kind": "plan", "game": played + 1, "gone": sorted(gone)})


def told(lines, series_id, **options):
    return [m for _, m in follow.messages(lines, STORE, series_id, **options)]


def read(lines) -> follow.Feed:
    feed = follow.Feed()
    for line in lines:
        feed.take(line)
    return feed


class Script:
    """Writes a feed by hand in GRID's envelope format."""

    def __init__(self, best_of=3):
        self.lines, self.second, self.players = [], 0, {t: [{"id": f"{t}{i}", "name": f"{t.upper()}{i}"} for i in range(5)] for t in "ab"}
        self.whole = {"id": "9", "format": f"best-of-{best_of}", "teams": [{"id": "a", "name": "Aces"}, {"id": "b", "name": "Bees"}]}
        self.event("tournament-started-series", "t", "9", state=self.whole, full=True)

    def event(self, kind, actor, target, state=None, delta=None, full=False, side=None):
        self.second += 10
        self.lines.append(json.dumps({
            "id": "x", "seriesId": "9", "sequenceNumber": len(self.lines) + 1, "occurredAt": f"2026-10-01T18:{self.second // 60:02}:{self.second % 60:02}.000Z",
            "events": [{"type": kind, "actor": {"id": actor, "state": {"side": side}}, "target": {"id": target}, "seriesState": state,
                        "seriesStateDelta": delta, "includesFullState": full}]}))

    def act(self, game, seq, team, champion, undo=False, blue="a"):
        action, _ = draft_order()[seq - 1]
        self.event(f"team-{'!' if undo else ''}{'picked' if action == 'pick' else 'banned'}-character", team, champion,
                   {"id": "9", "games": [{"id": game, "teams": [{"id": t, "players": p} for t, p in self.players.items()]}]},
                   {"id": "9", "games": [{"id": game, "draftActions": [{
                       "id": f"draft-action-{seq}", "sequenceNumber": seq, "type": action, "drafter": {"id": team},
                       "draftable": None if undo else {"id": champion.lower(), "name": champion}}]}]},
                   side="none" if undo else "blue" if team == blue else "red")

    def draft(self, game, champions, first="a", blue="a"):
        """Champions in draft order. None is a missed ban, which a feed doesn't mention: the numbers just go on."""
        seq = 0
        for (action, side), champion in zip(draft_order("blue"), champions):
            if champion:
                seq += 1
                team = first if side == "blue" else "ab".replace(first, "")
                self.act(game, seq, team, champion, blue=blue)
                line = json.loads(self.lines[-1])  # after a missed ban the number no longer says what kind of step it is
                line["events"][0]["type"] = f"team-{'picked' if action == 'pick' else 'banned'}-character"
                line["events"][0]["seriesStateDelta"]["games"][0]["draftActions"][0]["type"] = action
                self.lines[-1] = json.dumps(line)

    def play(self, game, winner, blue="a"):
        squads = [{"id": t, "side": "blue" if t == blue else "red", "players": [{**p, "character": {"name": f"C{p['id']}"}} for p in ps]}
                  for t, ps in self.players.items()]
        state = {**self.whole, "games": [{"id": game, "clock": {"currentSeconds": 1800}, "teams": squads}]}
        self.event("series-started-game", "9", game, state=state, full=True)
        self.event("player-killed-player", "a0", "b0", state=state)
        self.event("team-won-game", winner, game)
        self.event("series-ended-game", "9", game, state=state, full=True)

    def end(self):
        self.event("tournament-ended-series", "t", "9", state=self.whole, full=True)
        return self.lines


TWENTY = [f"X{i}" for i in range(20)]


# ---- reading a feed ----------------------------------------------------------------------------------
def test_every_series_of_the_league_reads_back_exactly():
    for s in STORE.series.values():
        feed = read(follow.played_back(STORE, s.series_id))
        assert [g.game_id for g in feed.games] == [g.game_id for g in s.games] and f"best-of-{feed.best_of}" == s.format and feed.over
        for ours, real in zip(feed.games, s.games):
            assert ours.sides == {real.blue: "blue", real.red: "red"} and ours.winner == real.winner and ours.seconds == real.duration_s
            assert follow.lay_out(ours) == (real.first_side, [(d.action, real.side_of(d.team_id), d.champion) for d in real.draft])
            assert ours.champions == {p.player_id: p.champion for p in real.picks}
        assert all(feed.score(t) == s.wins(t) for t in (s.team1, s.team2))


def test_same_rules_as_the_indexer(tmp_path):
    script = Script()
    script.draft("g1", TWENTY[:12])
    script.act("g1", 12, "b", "X11", undo=True)
    script.act("g1", 12, "b", "Better")
    path = tmp_path / "events_9_grid.jsonl.zst"
    with zstd.open(path, "wt", encoding="utf-8") as f:
        f.writelines(line + "\n" for line in script.lines)
    game = read(follow.recorded(path)).games[0]
    ours = [(game.game_id, a.seq, a.action, a.team_id, a.champion_id, a.champion) for a in game.drafted.values()]
    assert sorted(ours) == sorted(extract_series(str(path))["drafts"]) and "Better" in {a.champion for a in game.drafted.values()}


def test_a_draft_that_is_thrown_away_starts_over():
    script = Script()
    script.draft("g1", TWENTY[:9])
    for seq in range(9, 1, -1):  # GRID takes back everything but the first ban, then opens a new game
        script.act("g1", seq, "a", "", undo=True)
    script.draft("g2", TWENTY, first="b")
    script.play("g2", "b")
    feed = read(script.end())
    assert [(g.game_id, g.number, g.winner) for g in feed.games] == [("g2", 1, "b")]
    assert follow.lay_out(feed.games[0])[0] == "red"


def test_nothing_after_the_end_counts():
    script = Script()
    script.draft("g1", TWENTY)
    script.play("g1", "a")
    lines = [*script.end(), *Script().lines]
    script.lines = []
    script.draft("other day", TWENTY[:3])
    feed = read([*lines, *script.lines])
    assert [g.game_id for g in feed.games] == ["g1"]


@pytest.mark.parametrize("missed", [[5], [0], [12], [13, 15], [12, 14], [2, 13]])
@pytest.mark.parametrize("first", ["a", "b"])
def test_missed_bans_leave_their_step_empty(missed, first):
    script = Script()
    script.draft("g1", [None if i in missed else c for i, c in enumerate(TWENTY)], first=first)
    who, steps = follow.lay_out(read(script.lines).games[0])
    if 0 in missed:  # the other team's ban comes first, so for a while it looks as if they had first pick
        assert [c for _, _, c in steps if c] == [c for i, c in enumerate(TWENTY) if i not in missed]
    assert who == ("blue" if first == "a" else "red")
    assert [s[:2] for s in steps] == draft_order(who) and {i for i, s in enumerate(steps) if not s[2]} == set(missed)


def test_a_feed_that_begins_after_the_first_bans():
    script = Script()
    for seq in range(3, 9):
        script.act("g1", seq, "b" if draft_order()[seq - 1][1] == "blue" else "a", f"X{seq}")
    first, steps = follow.lay_out(read(script.lines).games[0])
    assert first == "red" and [c for _, _, c in steps] == ["", "", "X3", "X4", "X5", "X6", "X7", "X8"]


def test_bans_that_come_in_out_of_order():
    script = Script()
    for seq, team in enumerate("baabab", 1):
        script.act("g1", seq, team, f"X{seq}")
    script.act("g1", 7, "a", "Pick")  # only now is it clear that Aces pick first
    first, steps = follow.lay_out(read(script.lines).games[0])
    assert first == "blue" and [s[:2] for s in steps] == draft_order("blue")[:7]
    assert sorted(c for _, side, c in steps[:6] if side == "blue") == ["X2", "X3", "X5"] and steps[6][2] == "Pick"


# ---- the model next to it -------------------------------------------------------------------------------
def test_the_story_is_the_replay_told_forwards(quick):
    replay = client.get(f"/api/series/{FINAL.series_id}").json()
    story = told(follow.source(STORE, FINAL.series_id), FINAL.series_id)
    for g in replay["games"]:
        mine = [m for m in story if m.get("game") == g["number"]]
        acts, asks = [m for m in mine if m["kind"] == "action"], [m for m in mine if m["kind"] == "expect"]
        assert [(m["action"], m["side"], m["champion"], m["rank"]) for m in acts] == [(s["action"], s["side"], s["champion"], s["rank"]) for s in g["steps"]]
        assert [[t["champion"] for t in m["top"]] for m in asks] == [[t["champion"] for t in s["top"]] for s in g["steps"]]
        played = next(m for m in mine if m["kind"] == "played")["players"]
        key = lambda p: (p["side"], p["role"], p["player"], p["champion"], p["games_before"], p["off"])
        assert sorted(map(key, played)) == sorted(map(key, g["played"]))
        assert [(p["side"], p["role"]) for p in played] == [(side, role) for side in ("blue", "red") for role in ROLES]
    assert story[0]["kind"] == "start" and story[-1] == {"kind": "over", "score": [FINAL.wins(story[0]["us"]), FINAL.wins(story[0]["them"])]}


def test_every_expectation_comes_before_its_step(quick):
    asked, misses = None, 0
    for m in told(follow.source(STORE, FINAL.series_id), FINAL.series_id):
        if m["kind"] == "expect":
            asked = m
        if m["kind"] == "action":
            assert (asked["game"], asked["step"]) == (m["game"], m["step"]) and m["about"]["champion"] == m["champion"]
            if m["rank"] <= 5:
                assert m["about"] == asked["top"][m["rank"] - 1]
            else:
                misses += 1
                assert m["about"]["probability"] <= asked["top"][4]["probability"]
    assert misses


def test_nothing_is_known_before_it_happens(quick):
    lines = list(follow.source(STORE, FINAL.series_id))
    story = told(lines, FINAL.series_id)
    for cut in range(1, len(lines), 7):
        so_far = [m for m in told(lines[:cut], FINAL.series_id) if m["kind"] != "over"]
        assert so_far == story[:len(so_far)]


def test_a_dropped_connection_picks_up_where_it_stopped(quick):
    story = list(follow.messages(follow.source(STORE, FINAL.series_id), STORE, FINAL.series_id))
    assert [n for n, _ in story] == list(range(1, len(story) + 1))
    for after in (1, 40, 47, len(story) - 1, len(story)):
        assert list(follow.messages(follow.source(STORE, FINAL.series_id), STORE, FINAL.series_id, after=after)) == story[after:]


def test_whose_side_we_are_on(quick):
    a, b = SHORT.team1, SHORT.team2
    stranger = next(t for t in STORE.teams if t not in (a, b))
    start = lambda **who: (lambda m: (m["us"], m["them"]))(told(follow.source(STORE, SHORT.series_id), SHORT.series_id, **who)[0])
    assert start(us=b) == (b, a) and start(us=a, them=stranger) == (a, b)
    assert start(us=stranger, them=a) == (b, a) and start(us=stranger, them=b) == (a, b)  # scouting the next opponent
    assert set(start(us=stranger)) == {a, b}


def test_the_plan_is_ready_when_a_draft_ends():
    story = told(follow.source(STORE, SHORT.series_id), SHORT.series_id, us=SHORT.team1)
    kinds = [(m["kind"], m["game"]) for m in story if m["kind"] in ("plan", "played", "result")]
    assert kinds == [("plan", 2), ("played", 1), ("result", 1), ("plan", 3), ("played", 2), ("result", 2), ("played", 3), ("result", 3)]
    plan = next(m for m in story if m["kind"] == "plan")
    watch = follow.Watch(STORE, SHORT.series_id, read(follow.source(STORE, SHORT.series_id)), SHORT.team1, None)
    gone = {d.champion for d in SHORT.games[0].draft if d.action == "pick"}
    full = planner.plan(watch.model, SHORT.team1, SHORT.team2, 3, 1, gone, past_bans=bans_before(STORE, SHORT.games[1]))
    assert plan["targets"] == full["targets"] and plan["late"] == [2, 3] and set(plan["ours"]) <= set(ROLES)
    assert full["targets"][0]["order"] and not gone & {c["champion"] for t in plan["targets"] for c in t["order"]}


def test_a_series_that_begins_early_knows_nothing_of_its_own_day(monkeypatch):
    """Some series are scheduled for midnight and begin before it. The model must not have seen their first game."""
    midnight = max(SHORT.games[0].started_at + timedelta(hours=1), SHORT.scheduled).replace(hour=0, minute=0, second=0) + timedelta(days=1)
    monkeypatch.setattr(STORE.series[SHORT.series_id], "scheduled", midnight)
    watch = follow.Watch(STORE, SHORT.series_id, read(follow.source(STORE, SHORT.series_id)), SHORT.team1, None)
    assert max(g.started_at for g in watch.model.games) < SHORT.games[0].started_at


def test_a_correction_goes_back_a_step(quick):
    lines = list(follow.source(STORE, FINAL.series_id))
    drafted = [i for i, line in enumerate(lines) if "ed-character" in line][:9]
    wrong = lines[drafted[8]]
    undo = wrong.replace("team-picked-character", "team-!picked-character")
    right = wrong.replace(json.loads(wrong)["events"][0]["target"]["id"], "c0").replace(STORE.games[FINAL.games[0].game_id].draft[8].champion, "Aatrox")
    story = told([*lines[:drafted[8] + 1], undo, right], FINAL.series_id)
    tail = [(m["kind"], m.get("step"), m.get("champion")) for m in story[-7:-1]]
    assert tail == [("action", 8, FINAL.games[0].draft[8].champion), ("expect", 9, None), ("back", 8, None), ("expect", 8, None),
                    ("action", 8, "Aatrox"), ("expect", 9, None)]


def test_line_ups_without_the_index(quick):
    """A series nobody has indexed yet: the feed names the players, and their history says who plays where."""
    feed = [line.replace(f'"{SHORT.series_id}"', '"not indexed"') for line in follow.source(STORE, SHORT.series_id)]
    story, known = told(feed, "not indexed", us=SHORT.team1), told(follow.source(STORE, SHORT.series_id), SHORT.series_id, us=SHORT.team1)
    assert story[0]["teams"] == known[0]["teams"] and story[0]["best_of"] == 3
    assert [m["rank"] for m in story if m["kind"] == "action"] == [m["rank"] for m in known if m["kind"] == "action"]


# ---- the connection ----------------------------------------------------------------------------------------
def test_server_sent_events(quick):
    r = client.get(f"/api/follow/{SHORT.series_id}", params={"us": SHORT.team2})
    blocks = [dict(line.split(": ", 1) for line in block.split("\n")) for block in r.text.strip().split("\n\n")]
    assert r.headers["content-type"].startswith("text/event-stream") and [int(b["id"]) for b in blocks] == list(range(1, len(blocks) + 1))
    story = [json.loads(b["data"]) for b in blocks]
    assert story[0]["us"] == SHORT.team2 and story[-1]["kind"] == "over"
    rest = client.get(f"/api/follow/{SHORT.series_id}", params={"us": SHORT.team2, "after": 10}).text
    assert r.text.endswith(rest) and rest.startswith("id: 11\n")
    assert client.get("/api/follow/nope").status_code == 404 and client.get(f"/api/follow/{SHORT.series_id}?after=-1").status_code == 422


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_a_browser_that_leaves_closes_the_feed(quick, monkeypatch, version):
    """Both ways a server can learn that nobody is reading: it's told, or sending fails."""
    state = {"lines": 0, "closed": False}

    def endless(store, series_id):
        try:
            for line in follow.played_back(store, series_id):
                state["lines"] += 1
                yield line
                yield "\n"  # a live source with nothing new to say
        finally:
            state["closed"] = True

    monkeypatch.setattr(follow, "source", endless)

    async def visit():
        sent, gone = [], asyncio.Event()

        async def receive():
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if len(sent) >= 12:
                gone.set()
                if version == "2.4":
                    raise OSError("nobody there")
            sent.append(message)
            await asyncio.sleep(0)

        path = f"/api/follow/{FINAL.series_id}"
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": version}, "http_version": "1.1", "method": "GET", "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": b"", "headers": [], "server": ("test", 80), "client": ("test", 1)}
        try:
            await app(scope, receive, send)
        except Exception:  # noqa: BLE001  the server swallows a client that has left
            pass
        return sent

    sent = asyncio.run(visit())
    assert state["closed"] and state["lines"] < 40, "it stopped reading soon after the browser left"
    assert any(m.get("body") == b": still here\n\n" for m in sent)


def test_the_next_plan_is_for_whoever_plays(monkeypatch):
    """A substitute comes in for game 1. The plan from the end of the draft couldn't know, so there is another one."""
    monkeypatch.setattr(planner, "RUNS", 200)
    team = SHORT.team2
    out = next(p for p in SHORT.games[0].picks if p.team_id == team and p.role == "mid")
    lines = list(follow.source(STORE, SHORT.series_id))
    at = next(i for i, line in enumerate(lines) if "series-started-game" in line)  # not before: that's when the feed says it
    lines[:] = [*lines[:at], *(line.replace(f'"id": "{out.player_id}", "name": "{out.player}"', '"id": "sub", "name": "Sub"') for line in lines[at:])]
    story = told(lines, SHORT.series_id, us=SHORT.team1)
    first, second = [m for m in story if m["kind"] == "plan" and m["game"] == 2]
    assert (first["players"][team]["mid"], second["players"][team]["mid"]) == (out.player, "Sub")
    assert "mid" in {t["role"] for t in first["targets"]} and "mid" not in {t["role"] for t in second["targets"]}
    row = next(p for m in story if m["kind"] == "played" for p in m["players"] if p["player"] == "Sub")
    assert row["role"] == "mid" and not row["known"]
