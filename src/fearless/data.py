"""In-memory view of the draft index. Small enough (2,000 to 6,000 games) to load once and query in Python."""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path

from .config import INDEX_PATH, PUBLIC_INDEX

# Pro draft order for seq 1..20, written in terms of who picks first. Through 2025 that was always blue side.
# Since 2026 ("First Selection") teams choose side and pick order separately, so red can pick first too.
# Reading the first-pick team from the data, 1,678 of the 1,680 complete drafts follow this order exactly.
DRAFT_ORDER: list[tuple[str, str]] = [
    ("ban", "first"), ("ban", "second"), ("ban", "first"), ("ban", "second"), ("ban", "first"), ("ban", "second"),
    ("pick", "first"), ("pick", "second"), ("pick", "second"), ("pick", "first"), ("pick", "first"), ("pick", "second"),
    ("ban", "second"), ("ban", "first"), ("ban", "second"), ("ban", "first"),
    ("pick", "second"), ("pick", "first"), ("pick", "first"), ("pick", "second"),
]


def other(side: str) -> str:
    return "red" if side == "blue" else "blue"


def draft_order(first_side: str = "blue") -> list[tuple[str, str]]:
    """(action, side) for each of the 20 steps when `first_side` has first pick."""
    return [(action, first_side if who == "first" else other(first_side)) for action, who in DRAFT_ORDER]


# In 2025 two leagues went by another name.
RENAMED = {"LTA North": "LCS", "LTA South": "CBLOL"}


def league_of(event: str) -> str:
    return event.split(" - ")[0]


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


@dataclass
class Pick:
    team_id: str
    side: str
    role: str | None
    player_id: str
    player: str
    champion_id: str
    champion: str
    won: bool | None


@dataclass
class DraftAction:
    seq: int
    action: str
    team_id: str
    champion_id: str
    champion: str


@dataclass
class Game:
    game_id: str
    series_id: str
    number: int
    valid: bool
    patch: str
    started_at: datetime
    blue: str
    red: str
    winner: str | None
    event: str = ""
    stage: str = ""
    duration_s: int | None = None
    draft: list[DraftAction] = field(default_factory=list)
    picks: list[Pick] = field(default_factory=list)
    team_stats: dict[str, dict] = field(default_factory=dict)
    objectives: list[tuple] = field(default_factory=list)  # (clock, kind, team_id, player_id, victim_id)
    snapshots: list[tuple] = field(default_factory=list)  # (clock, team_id, net_worth, kills, structures)

    @property
    def league(self) -> str:
        return league_of(self.event)

    @property
    def league_now(self) -> str:
        return RENAMED.get(self.league, self.league)

    def side_of(self, team_id: str) -> str:
        return "blue" if team_id == self.blue else "red"

    def opponent(self, team_id: str) -> str:
        return self.red if team_id == self.blue else self.blue

    @property
    def complete_draft(self) -> bool:
        return len(self.draft) == 20

    @property
    def first_side(self) -> str:
        """The side that has first pick (it also makes the first ban)."""
        return self.side_of(self.draft[0].team_id) if self.draft and self.draft[0].seq == 1 else "blue"

    def gold_diff_at(self, team_id: str, clock: int) -> float | None:
        """Team gold lead at `clock` seconds, linearly interpolated between snapshots."""
        per_clock: dict[int, dict[str, int]] = defaultdict(dict)
        for c, t, nw, _, _ in self.snapshots:
            per_clock[c][t] = nw
        points = sorted((c, v[team_id] - v[self.opponent(team_id)]) for c, v in per_clock.items()
                        if team_id in v and self.opponent(team_id) in v)
        if not points or points[0][0] > clock + 120 or points[-1][0] < clock - 120:
            return None
        before = [p for p in points if p[0] <= clock]
        after = [p for p in points if p[0] >= clock]
        if not before:
            return after[0][1]
        if not after:
            return before[-1][1]
        (c0, v0), (c1, v1) = before[-1], after[0]
        return v0 if c1 == c0 else v0 + (v1 - v0) * (clock - c0) / (c1 - c0)


@dataclass
class Series:
    series_id: str
    event: str
    stage: str
    scheduled: datetime
    format: str | None
    team1: str | None
    team2: str | None
    games: list[Game] = field(default_factory=list)

    @property
    def league(self) -> str:
        return league_of(self.event)

    def wins(self, team_id: str) -> int:
        return sum(g.winner == team_id for g in self.games if g.valid)


class Store:
    def __init__(self, path: Path = INDEX_PATH):
        if path == PUBLIC_INDEX:
            from .leaguepedia import refresh
            refresh()  # from the games that ship with the app
        if not path.exists():
            raise FileNotFoundError(f"Index not found at {path}. Run `uv run fearless-index` first.")
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        self.teams = {r["team_id"]: dict(r) for r in db.execute("SELECT * FROM teams")}
        self.champions = {r["champion_id"]: r["name"] for r in db.execute("SELECT * FROM champions")}
        self.series: dict[str, Series] = {}
        for r in db.execute("SELECT * FROM series"):
            self.series[r["series_id"]] = Series(r["series_id"], r["event"], r["stage"], parse_time(r["scheduled_start"]),
                                                 r["format"], r["team1_id"], r["team2_id"])
        self.games: dict[str, Game] = {}
        self._epoch = datetime(2000, 1, 1).astimezone()
        for r in db.execute("SELECT * FROM games ORDER BY started_at"):
            s = self.series.get(r["series_id"])
            g = Game(r["game_id"], r["series_id"], r["game_number"], bool(r["valid"]), r["patch"],
                     parse_time(r["started_at"]) if r["started_at"] else (s.scheduled if s else self._epoch),
                     r["blue_team_id"], r["red_team_id"], r["winner_team_id"] or None,
                     s.event if s else "", s.stage if s else "")
            self.games[g.game_id] = g
            if s:
                s.games.append(g)
        for r in db.execute("SELECT * FROM draft_actions ORDER BY game_id, seq"):
            if g := self.games.get(r["game_id"]):
                g.draft.append(DraftAction(r["seq"], r["action"], r["team_id"], r["champion_id"], r["champion"]))
        for r in db.execute("SELECT * FROM picks"):
            if g := self.games.get(r["game_id"]):
                g.picks.append(Pick(r["team_id"], r["side"], r["role"], r["player_id"], r["player_name"].strip(),
                                    r["champion_id"], r["champion"], None if r["won"] is None else bool(r["won"])))
        for r in db.execute("SELECT * FROM team_games"):
            if g := self.games.get(r["game_id"]):
                g.team_stats[r["team_id"]] = dict(r)
                g.duration_s = r["duration_s"]
        for r in db.execute("SELECT game_id, clock_s, kind, team_id, player_id, victim_id FROM objectives ORDER BY clock_s"):
            if g := self.games.get(r[0]):
                g.objectives.append(tuple(r)[1:])
        for r in db.execute("SELECT game_id, clock_s, team_id, net_worth, kills, structures FROM snapshots"):
            if g := self.games.get(r[0]):
                g.snapshots.append(tuple(r)[1:])
        # (started_at, team_id, role, player_id, player_name, champion, won), oldest first. An index from before 2027 has none.
        there = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'second_division'").fetchone()
        self.second_division = [tuple(r) for r in db.execute("SELECT * FROM second_division")] if there else []
        db.close()
        for s in self.series.values():
            s.games.sort(key=lambda game: (game.number, game.started_at))
        self.games_by_team: dict[str, list[Game]] = defaultdict(list)
        for g in self.games.values():
            if g.valid and g.winner:
                self.games_by_team[g.blue].append(g)
                self.games_by_team[g.red].append(g)

    # ---- lookups -------------------------------------------------------------------------
    def team_name(self, team_id: str | None) -> str:
        return (self.teams.get(team_id) or {}).get("name", "Unknown") if team_id else "TBD"

    @cached_property
    def valid_games(self) -> list[Game]:
        return sorted((g for g in self.games.values() if g.valid and g.winner), key=lambda g: g.started_at)

    @cached_property
    def first_date(self) -> datetime:
        return self.valid_games[0].started_at

    @cached_property
    def latest_date(self) -> datetime:
        return self.valid_games[-1].started_at

    def team_league(self, team_id: str) -> str:
        """The league a team plays in at home: where it played most in the year up to its last game, which may have been at
        Worlds. A team that only came to a cup or two has none."""
        games = self.games_by_team.get(team_id, [])
        year = [g.league_now for g in games if g.started_at > games[-1].started_at - timedelta(days=365)]
        league, played = Counter(year).most_common(1)[0] if year else ("", 0)
        return league if played >= 12 else ""  # fewer than any league has in a season

    def find_team(self, name: str) -> str | None:
        name = name.lower()
        for tid, t in self.teams.items():
            if t["name"].lower() == name:
                return tid
        return None


_STORE: Store | None = None


def get_store() -> Store:
    global _STORE
    if _STORE is None:
        _STORE = Store()
    return _STORE
