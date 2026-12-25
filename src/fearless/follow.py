"""Follow a series from its match feed: what the app expects, what happens, and the plan for the next game.

A feed is any iterable of lines in GRID's event format. Two sources are here: a recorded feed (`recorded`), and a series
from the index told in the same format (`played_back`), for the public record and the made-up league. A live connection
would be a third. We had no live access, so all of this has only been tested on recorded feeds.

`Feed` keeps what the lines have said so far, `lay_out` puts a draft on its 20 steps, and `messages` adds the model.
It knows what happened before the day of the series, and works from the lines read so far. The rest of the feed hasn't
been read yet, so it can't leak into an expectation.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator, Callable, Generator, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import partial
from itertools import count, permutations
from pathlib import Path

from starlette import concurrency

from . import planner
from .config import DATA_DIR, ROLES, SOURCE
from .data import DRAFT_ORDER, DraftAction, Store, draft_order, other, parse_time
from .draft import DraftModel, DraftState, ban_memory, get_model
from .meetings import morning

# Nearly all of a feed is fights, items and positions. Only these lines can change a draft, a line-up or the score.
MARKS = ('ed-character"', 'ed-game"', 'won-game"', 'ed-series"', 'ed-feed"')
BAN_PHASES = (range(0, 6), range(12, 16))
LONGEST_BREAK = timedelta(hours=2)  # anything longer isn't a break between two games but another day


# ---- reading a feed ---------------------------------------------------------------------------------------
@dataclass
class FeedGame:
    """One game, as far as the feed has told it."""
    game_id: str
    number: int
    opened: datetime  # when its first pick or ban came in
    sides: dict[str, str] = field(default_factory=dict)            # team id -> blue or red
    drafted: dict[str, DraftAction] = field(default_factory=dict)  # by the feed's own id for the action
    champions: dict[str, str] = field(default_factory=dict)        # player id -> champion, once the game has started
    winner: str | None = None
    ended: datetime | None = None
    seconds: int = 0


class Feed:
    """What a match feed has said about one series so far. Give it the lines in order.

    Picks and bans follow the same rules as in `index.py`: they come from `team-picked-character` and
    `team-banned-character`, and a `!` in front of the verb takes the action with the same id back.
    """

    def __init__(self) -> None:
        self.best_of: int | None = None
        self.names: dict[str, str] = {}                # team id -> name
        self.players: dict[str, dict[str, str]] = {}  # team id -> player id -> name
        self.games: list[FeedGame] = []
        self.over = False

    def take(self, line: str) -> bool:
        """Read one line. True if it may have changed a draft, a line-up or the score."""
        if self.over or not any(mark in line for mark in MARKS):
            return False
        envelope = json.loads(line)
        for event in envelope["events"]:
            self._event(event, parse_time(envelope["occurredAt"]))
        return True

    def score(self, team: str) -> int:
        return sum(g.winner == team for g in self.games)

    def _event(self, e: dict, at: datetime) -> None:
        kind, actor, target, state = e["type"], e.get("actor") or {}, e.get("target") or {}, e.get("seriesState") or {}
        self._names(state)
        if kind.startswith("team-") and kind.endswith("ed-character"):
            for g in (e.get("seriesStateDelta") or {}).get("games", []):
                game = self._game(g["id"], at)
                side = (actor.get("state") or {}).get("side")
                if side in ("blue", "red"):  # it's "none" while a game is being rolled back
                    game.sides = {t: side if t == actor["id"] else other(side) for t in {actor["id"], *self.players}}
                for a in g.get("draftActions", []):
                    if "-!" in kind:
                        game.drafted.pop(a["id"], None)
                        continue
                    champion = a.get("draftable") or {}
                    game.drafted[a["id"]] = DraftAction(int(a["sequenceNumber"]), a["type"], (a.get("drafter") or {}).get("id"),
                                                        champion.get("id"), champion.get("name"))
        elif kind == "series-started-game":
            game = self._game(target["id"], at)
            for team in _teams(state, game.game_id):
                game.sides[team["id"]] = team.get("side") or game.sides[team["id"]]
                game.champions |= {p["id"]: p["character"]["name"] for p in team.get("players", [])
                                   if (p.get("character") or {}).get("name") and p.get("participationStatus", "active") == "active"}
        elif kind == "series-!started-game":
            self._game(target["id"], at).champions.clear()
        elif kind in ("team-won-game", "team-!won-game"):
            self._game(target["id"], at).winner = None if "-!" in kind else actor["id"]
        elif kind == "series-ended-game":
            game = self._game(target["id"], at)
            game.ended, game.seconds = at, _clock(state, game.game_id)
        elif kind in ("tournament-ended-series", "grid-ended-feed"):
            self.over = True

    def _game(self, game_id: str, at: datetime) -> FeedGame:
        """The game with this id. A new id while nobody has won the last game means that one was thrown away."""
        for game in self.games:
            if game.game_id == game_id:
                return game
        if self.games and not self.games[-1].winner:
            self.games.pop()
        self.games.append(FeedGame(game_id, len(self.games) + 1, at))
        return self.games[-1]

    def _names(self, state: dict) -> None:
        length = re.fullmatch(r"best-of-(\d+)", state.get("format") or "")
        if length:
            self.best_of = int(length[1])
        self.names |= {t["id"]: t["name"] for t in state.get("teams", []) if t.get("name")}
        for game in state.get("games", []):
            for team in game.get("teams", []):
                self.players.setdefault(team["id"], {}).update({p["id"]: p["name"] for p in team.get("players", []) if p.get("name")})


def _teams(state: dict, game_id: str) -> list[dict]:
    return next((g.get("teams", []) for g in state.get("games", []) if g["id"] == game_id), [])


def _clock(state: dict, game_id: str) -> int:
    clock = next((g.get("clock") for g in state.get("games", []) if g["id"] == game_id), None) or {}
    return int(clock.get("currentSeconds") or 0)


def lay_out(game: FeedGame) -> tuple[str | None, list[tuple[str, str, str]]]:
    """A draft on its official steps: who picks first, and (action, side, champion) for each step so far.

    Feeds don't mention a missed ban, the next action simply follows. Picks are never missed, so the nth pick takes the
    nth pick step, and each ban takes the next step its team has in that round of bans. A step that was passed over
    becomes a ban of '' (nobody).
    """
    actions = sorted(game.drafted.values(), key=lambda a: a.seq)
    if not actions:
        return None, []
    start = actions[0]
    opener = next((a for a in actions if a.action == "pick" and a.seq <= 7), None)  # the first pick, once it's there
    first = game.sides[opener.team_id] if opener else (
        game.sides[start.team_id] if DRAFT_ORDER[start.seq - 1][1] == "first" else other(game.sides[start.team_id]))
    order = draft_order(first)
    slots: dict[int, tuple[str, str, str]] = {}
    at = start.seq - 1  # some recorded feeds begin after the first ban
    picks = iter([i for i, (action, _) in enumerate(order) if action == "pick" and i >= at])
    for a in actions:
        side = game.sides[a.team_id]
        if a.action == "pick":
            step = next(picks, None)
        else:
            phase = BAN_PHASES[any(s[0] == "pick" for s in slots.values()) or at > 5]
            mine = [i for i in phase if order[i][1] == side and i not in slots]
            step = next((i for i in mine if i >= at), mine[0] if mine else None)
            at = at if step is None else max(at, step)
        if step is not None:
            slots[step] = (a.action, side, a.champion)
    steps = []
    for i in range(max(slots) + 1):
        if i not in slots and order[i][0] == "pick":
            break  # this pick is still to come
        steps.append(slots.get(i, (*order[i], "")))
    return first, steps


# ---- where feeds come from ----------------------------------------------------------------------------------
def recorded(path: Path) -> Iterator[str]:
    """A recorded feed, line by line. The waiting between lines is left out: the page sets the pace."""
    from compression import zstd
    with zstd.open(path, "rt", encoding="utf-8") as f:
        yield from f


def played_back(store: Store, series_id: str) -> Iterator[str]:
    """A series from the index, told the way GRID's feed tells it."""
    series = store.series[series_id]
    games = [g for g in series.games if g.valid]
    serial = count(1)

    def line(at: datetime, kind: str, actor: str, target: str, state: dict | None = None, delta: dict | None = None,
             side: str | None = None) -> str:
        event = {"type": kind, "actor": {"id": actor, "state": {"side": side}}, "target": {"id": target},
                 "seriesState": state, "seriesStateDelta": delta}
        return json.dumps({"seriesId": series_id, "sequenceNumber": next(serial), "occurredAt": at.isoformat(), "events": [event]})

    whole = {"id": series_id, "format": series.format,
             "teams": [{"id": t, "name": store.team_name(t)} for t in dict.fromkeys(t for g in games for t in (g.blue, g.red))]}
    now = series.scheduled
    yield line(now, "tournament-started-series", series.event, series_id, whole)
    for g in games:
        squads = {t: [{"id": p.player_id, "name": p.player} for p in g.picks if p.team_id == t] for t in (g.blue, g.red)}
        lobby = {"games": [{"id": g.game_id, "teams": [{"id": t, "players": five} for t, five in squads.items()]}]}
        for i, a in enumerate(g.draft):
            now = g.started_at - timedelta(seconds=70 + 18 * (len(g.draft) - 1 - i))
            action = {"id": f"draft-action-{a.seq}", "sequenceNumber": a.seq, "type": a.action, "drafter": {"id": a.team_id},
                      "draftable": {"id": a.champion_id, "name": a.champion}}
            yield line(now, f"team-{'picked' if a.action == 'pick' else 'banned'}-character", a.team_id, a.champion_id, lobby,
                       {"games": [{"id": g.game_id, "draftActions": [action]}]}, g.side_of(a.team_id))
        champion = {p.player_id: {"name": p.champion} for p in g.picks}
        teams = [{"id": t, "side": g.side_of(t), "players": [{**p, "character": champion[p["id"]]} for p in five]} for t, five in squads.items()]
        yield line(g.started_at, "series-started-game", series_id, g.game_id, {**whole, "games": [{"id": g.game_id, "teams": teams}]})
        now = g.started_at + timedelta(seconds=g.duration_s or 0)
        if g.winner:
            yield line(now, "team-won-game", g.winner, g.game_id)
        clock = {"currentSeconds": g.duration_s or 0}
        yield line(now, "series-ended-game", series_id, g.game_id, {**whole, "games": [{"id": g.game_id, "clock": clock, "teams": teams}]})
    yield line(now, "tournament-ended-series", series.event, series_id, whole)


def source(store: Store, series_id: str) -> Iterator[str]:
    """The recorded feed if it's on this computer, or else the series from the index."""
    path = DATA_DIR / "lol" / f"events_{series_id}_grid.jsonl.zst"
    return recorded(path) if SOURCE == "grid" and path.exists() else played_back(store, series_id)


# ---- the model next to the feed -------------------------------------------------------------------------------
def usual_lineup(model: DraftModel, players: Iterable[str]) -> dict[str, str]:
    """Who plays which role, going by what these players have played before. Feeds list players without a role."""
    def share(player: str, role: str) -> float:
        roles = model.player_role.get(player)
        return roles[role] / roles.total() if roles else 1 / len(ROLES)
    best = max(permutations(players, len(ROLES)), key=lambda five: sum(share(p, r) for p, r in zip(five, ROLES)), default=())
    return dict(zip(ROLES, best))


class Watch:
    """One series being followed: the model of that morning, and what the page has been told so far."""

    def __init__(self, store: Store, series_id: str, feed: Feed, us: str | None, them: str | None):
        series = store.series.get(series_id)
        opening = feed.games[0]
        teams = sorted(opening.sides, key=lambda t: opening.sides[t])  # blue first
        # Our own team is "us". When we watch the next opponent play someone else, that someone gets our seat.
        self.us = us if us in teams else next(t for t in teams if t != them)
        self.them = next(t for t in teams if t != self.us)
        day = morning(series) if series else opening.opened.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        games = [g for g in series.games if g.valid and g.complete_draft] if series else []
        base = get_model(store, day)
        lineups = {t: {p.role: p.player_id for p in games[0].picks if p.team_id == t and p.role} if games
                   else usual_lineup(base, feed.players.get(t, {})) for t in teams}
        self.model = base.with_rosters(lineups, player_names={p: n for squad in feed.players.values() for p, n in squad.items()
                                                              if p not in base.player_name},
                                       team_names={t: n for t, n in feed.names.items() if t not in store.teams})
        self.about = {"series_id": series_id, "event": series.event if series else "", "stage": series.stage if series else "",
                      "date": day.date().isoformat()}
        self.feed = feed
        self.best_of = feed.best_of or int((series and series.format or "best-of-5")[-1])
        self.game: FeedGame | None = None
        self.first: str | None = None
        self.steps: list[tuple[str, str, str]] = []  # the steps of this draft the page has been told
        self.expecting = -1                          # the step it has been told to expect
        self.told: set[str] = set()                  # what else it knows about this game
        self.planned: tuple | None = None            # the draft and the line-ups the last plan was made from

    # ---- what there is to tell, in order. Each is a function, so that a page that has it already costs nothing ----
    def news(self) -> Iterator[Callable[[], dict]]:
        if not self.feed.games:
            return
        g = self.feed.games[-1]
        first, steps = lay_out(g)
        if first is None and g is self.game:
            first = self.first  # everything so far was taken back
        if first is None:
            return
        if g is not self.game or first != self.first:
            last = self.feed.games[-2].ended if len(self.feed.games) > 1 else None
            wait = g.opened - last if last else None
            self.game, self.first, self.steps, self.expecting, self.told, self.planned = g, first, [], -1, set(), None
            yield partial(self._draft, g, first, wait.total_seconds() if wait and timedelta(0) < wait < LONGEST_BREAK else None)
        same = next((i for i, (a, b) in enumerate(zip(self.steps, steps)) if a != b), min(len(self.steps), len(steps)))
        if same < len(self.steps):
            self.expecting = -1
            yield partial(dict, kind="back", game=g.number, step=same)
        for k in range(same, len(steps)):
            if self.expecting != k:
                yield partial(self._expect, g, first, steps, k)
            yield partial(self._action, g, first, steps, k)
        self.steps = steps
        fives = self._fives(g)
        if any(self.model.lineup.get(t) != five for t, five in fives.items()):  # a substitute: from now on we plan with them
            self.model = self.model.with_rosters(fives, player_names={p: n for squad in self.feed.players.values() for p, n in squad.items()
                                                                      if p not in self.model.player_name})
        if len(steps) < len(DRAFT_ORDER) and not g.champions:
            if self.expecting != len(steps):
                self.expecting = len(steps)
                yield partial(self._expect, g, first, steps, len(steps))
        elif self.planned != (now := (steps, {t: self.model.lineup.get(t) for t in g.sides})) and g.number < self.best_of:
            self.planned = now
            yield partial(self._plan, g.number, self._locked() | {c for a, _, c in steps if a == "pick"})
        if g.champions and "played" not in self.told:
            self.told.add("played")
            yield partial(self._played, g)
        if g.winner and g.ended and "result" not in self.told:
            self.told.add("result")
            yield partial(dict, kind="result", game=g.number, winner=g.winner, score=[self.feed.score(t) for t in (self.us, self.them)],
                          minutes=round(g.seconds / 60))

    def _locked(self) -> set[str]:
        """Champions picked in the games before this one."""
        return {a.champion for g in self.feed.games if g is not self.game for a in g.drafted.values() if a.action == "pick"}

    def _banned(self, games: Iterable[FeedGame]) -> dict[str, dict[str, float]]:
        """What both teams banned in these games, the way the model remembers it: teams often repeat a ban."""
        return ban_memory({t: [a.champion or "" for a in g.drafted.values() if a.action == "ban" and a.team_id == t] for t in g.sides}
                          for g in games)

    def _state(self, g: FeedGame, first: str, steps: list) -> DraftState:
        side = {s: t for t, s in g.sides.items()}
        return DraftState(side["blue"], side["red"], steps, self._locked(), first, self._banned(x for x in self.feed.games if x is not g))

    def start(self) -> dict:
        m = self.model
        return {"kind": "start", **self.about, "best_of": self.best_of, "us": self.us, "them": self.them,
                "teams": {t: {"name": m.team_name(t), "players": planner.players(m, t)} for t in (self.us, self.them)}}

    def over(self) -> dict:
        return {"kind": "over", "score": [self.feed.score(t) for t in (self.us, self.them)]}

    @staticmethod
    def _draft(g: FeedGame, first: str, wait: float | None) -> dict:
        side = {s: t for t, s in g.sides.items()}
        return {"kind": "draft", "game": g.number, "blue": side["blue"], "red": side["red"], "first": first, "wait": wait}

    def _expect(self, g: FeedGame, first: str, steps: list, k: int) -> dict:
        state = self._state(g, first, steps[:k])
        action, side = steps[k][:2] if k < len(steps) else draft_order(first)[k]
        p = self.model.probabilities(state, action, side)
        owner = side if action == "pick" else other(side)  # a ban is about what the other team would play
        return {"kind": "expect", "game": g.number, "step": k, "action": action, "side": side,
                "top": [self.model.describe(i, owner, state, probability=p[i]) for i in (-p).argsort()[:5]]}

    def _action(self, g: FeedGame, first: str, steps: list, k: int) -> dict:
        action, side, champion = steps[k]
        m, state = self.model, self._state(g, first, steps[:k])
        p = m.probabilities(state, action, side)
        i = m.cidx.get(champion)
        out = {"kind": "action", "game": g.number, "step": k, "action": action, "side": side, "champion": champion, "rank": None}
        if i is not None and p[i] > 0:
            owner = side if action == "pick" else other(side)
            out |= {"rank": int((-p).argsort().tolist().index(i)) + 1, "about": m.describe(i, owner, state, probability=p[i])}
        if action == "pick":
            team = next(t for t, s in g.sides.items() if s == side)
            out["roles"] = m.assign_roles(team, [c for a, s, c in steps[:k + 1] if a == "pick" and s == side])
        return out

    def _fives(self, g: FeedGame) -> dict[str, dict[str, str]]:
        """Who plays which role in this game, for each team whose five champions we have been told. A substitute takes the
        role of whoever isn't there."""
        fives = {}
        for team in g.sides:
            on, lineup = [p for p in g.champions if p in self.feed.players.get(team, {})], self.model.lineup.get(team, {})
            if len(on) == len(ROLES) == len(lineup):
                new = iter([p for p in on if p not in lineup.values()])
                fives[team] = {r: p if p in on else next(new) for r, p in lineup.items()}
        return fives

    def _played(self, g: FeedGame) -> dict:
        """Who ended up on what. The same rule as everywhere, see DraftModel.comfort."""
        m, rows = self.model, []
        for team, side in sorted(g.sides.items(), key=lambda of: of[1]):
            lineup = m.lineup.get(team, {})
            on = {p: c for p, c in g.champions.items() if p in self.feed.players.get(team, {})}
            role_of = {p: r for r, p in lineup.items() if p in on}
            role_of |= zip([p for p in on if p not in role_of], [r for r, p in lineup.items() if p not in on])  # substitutes
            for player, role in sorted(role_of.items(), key=lambda of: ROLES.index(of[1])):
                entry = m.player_pool.get(player, {}).get(on[player])
                games = entry.games if entry else 0
                rows.append({"side": side, "role": role, "player": m.player_name.get(player) or self.feed.players[team][player],
                             "champion": on[player], "games_before": games, "off": m.off_comfort(player, role, on[player]),
                             "known": bool(m.view(team).known[ROLES.index(role)])})
        return {"kind": "played", "game": g.number, "players": rows}

    def _plan(self, played: int, gone: set[str]) -> dict:
        """The plan for the next game in short: whom to go after, with what, and who is running out."""
        began = time.perf_counter()
        p = planner.plan(self.model, self.us, self.them, self.best_of, played, gone, past_bans=self._banned(self.feed.games))
        late = [p["games"].index(n) for n in p["late"]]
        ours = p["boards"]["none"]["off"][0]
        return {"kind": "plan", "game": played + 1, "late": p["late"], "targets": p["targets"],
                "players": {t["id"]: {row["role"]: row["player"] for row in t["players"]} for t in p["teams"]},
                "ours": {row["role"]: round(sum(ours[g][r] for g in late) / len(late), 3)
                         for r, row in enumerate(p["teams"][0]["players"]) if row["known"]},
                "seconds": round(time.perf_counter() - began, 1)}


def _tell(lines: Iterable[str], store: Store, series_id: str, us: str | None, them: str | None) -> Iterator[Callable[[], dict] | None]:
    feed, watch = Feed(), None
    for line in lines:
        if not line.strip():
            yield None
        if not feed.take(line):
            continue
        if watch is None:
            if not feed.games or len(feed.games[0].sides) < 2:
                continue
            watch = Watch(store, series_id, feed, us, them)
            yield watch.start
        yield from watch.news()
        if feed.over:
            break
    if watch:
        yield watch.over


def messages(lines: Iterable[str], store: Store, series_id: str, us: str | None = None, them: str | None = None,
             after: int = 0) -> Generator[tuple[int, dict | None]]:
    """Everything worth showing, numbered. `after` is the last one the page has, so it can pick up where it stopped.

    A source that has to wait can hand over an empty line now and then. It becomes (number, None), which keeps the
    connection open and lets the stream notice that nobody is watching any more.
    """
    number = 0
    try:
        for make in _tell(lines, store, series_id, us, them):
            if make is None:
                yield number, None
                continue
            number += 1
            if number > after:
                yield number, make()
    finally:
        if hasattr(lines, "close"):
            lines.close()


async def stream(told: Generator[tuple[int, dict | None]]) -> AsyncIterator[str]:
    """The messages as server-sent events. Closing it, or a browser leaving, closes the feed as well."""
    try:
        while item := await concurrency.run_in_threadpool(next, told, None):
            number, message = item
            yield f"id: {number}\ndata: {json.dumps(message, separators=(',', ':'))}\n\n" if message else ": still here\n\n"
    finally:
        told.close()
