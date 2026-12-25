"""Draft model: how likely is each available champion to be picked or banned next?

A conditional logit (softmax) over the champions still available. Every champion gets a small vector of
interpretable features and learned weights turn them into probabilities:

* meta     - when the champion is there to be taken, how often does someone take it? A share of games would sell short
             what is usually gone after game 1. The last days, the team's own league and the latest patch count most;
* team     - how much more often than others with the same chances the acting team picks (or bans) it;
* player   - how much more often than others in their role the players in the open roles play it;
* target   - for bans: the same for the *opponent* and the players in their open roles, and what others ban against them;
* role fit - whether the champion fits a role still to fill;
* timing   - whether it's usually drafted early or late;
* series   - whether either team banned it earlier in this series: teams often repeat a ban;
* Fearless - champions picked earlier in the series are locked for both teams.

`train.py` learns the weights on games before the test window and `backtest.py` checks them. Apart from the bans of
earlier games, a champion's score only depends on the step and on which roles both teams still have to fill. There are
32 sets of open roles, so all scores fit in small tables (`Scores`). One live draft and the thousands of drafts in
`simulate.py` read the same ones.
"""
from __future__ import annotations

import copy
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from .config import ROLES, shipped
from .data import DRAFT_ORDER, Game, Store, draft_order, other

WEIGHTS_PATH: Path = shipped("weights")
EPS = 1e-3
COMFORT_GAMES = 3  # a champion counts as comfortable once the player has this many stage games on it
SUITS = 0.15  # a champion suits a role when more than this share of its games are in it
VOUCHED = 0.2  # and this much of it counts for a role once a coach says that one of the players plays it there

PICK_FEATURES = ["meta_short", "meta_long", "meta_pick_short", "team_habit", "team_first_pick", "player_habit", "role_fit",
                 "slot_affinity", "series_own_ban", "series_opp_ban"]
BAN_FEATURES = ["meta_short", "meta_long", "team_habit", "target_habit", "banned_vs_target", "target_player_habit",
                "target_role_fit", "own_player_habit", "slot_affinity", "series_own_ban", "series_opp_ban"]
# After how many days a game counts half: for what is popular now, for habits of teams, for when champions are drafted,
# and for who plays what. Chosen like OWN_LEAGUE and LATEST_PATCH on games before September 2026.
NOW, LATELY, TIMING, PLAYED = 7, 60, 30, 120
OWN_LEAGUE = 8  # a game between two teams of the team's own league counts this many times for what is popular
LATEST_PATCH = 2  # and a game on the latest patch this many times
# Draft slots grouped into phases a champion tends to be drafted in (blind early vs counter late).
SLOT_GROUPS = ("b1", "p1", "p2", "p3", "p4", "b2", "p5", "p6", "p7")
SLOT_OF_STEP = [0] * 6 + [1, 2, 2, 3, 3, 4] + [5] * 4 + [6, 7, 7, 8]
SECOND_BANS = 12  # the step at which the second ban phase starts
# The roles a team still has to fill, as a number from 0 to 31: role r is open while OPEN_ROLES[number][r] is 1.
OPEN_ROLES = np.array([[number >> r & 1 for r in range(5)] for number in range(32)], dtype=float)
ALL_OPEN = 31
# What became of a champion in one game: 0 it was gone before the draft, 1 to 20 the turn that took it, 21 nobody did.
# TOOK marks the turns on which a team picks (or bans), and HAD says on how many of them the champion was still there.
LEFT = 21
TOOK = {turn: np.array([t == turn for t in (None, *DRAFT_ORDER, None)], dtype=float) for turn in dict.fromkeys(DRAFT_ORDER)}
HAD = {turn: took.cumsum() for turn, took in TOOK.items()}


def load_weights() -> dict:
    """{"pick": {...}, "ban": {...}} as written by train.py, and "temperature" from backtest.py, see DraftModel.heat()."""
    return json.loads(WEIGHTS_PATH.read_text())


@dataclass
class PoolEntry:
    champion: str
    games: int  # what the model counts. More than was really played when a coach rated the champion
    wins: int
    weight: float  # recency-weighted games
    stage: int | None = None  # games really played on stage, when `games` holds a coach's rating

    @property
    def stage_games(self) -> int:
        return self.games if self.stage is None else self.stage


@dataclass
class DraftState:
    """A draft in progress. `actions` are (action, side, champion) in draft order; `first` is the side picking first."""
    blue: str
    red: str
    actions: list[tuple[str, str, str]] = field(default_factory=list)
    fearless_locked: set[str] = field(default_factory=set)  # picked in earlier games of the series
    first: str = "blue"
    past_bans: dict[str, dict[str, float]] = field(default_factory=dict)  # see ban_memory()
    earlier: int | None = None  # games of this series before this one. Disabled champions are locked too, so counting can mislead

    @property
    def step(self) -> int:
        return len(self.actions)

    @property
    def stage(self) -> int:
        """0 in the first game of a series, 1 in the second and 2 in every later one: ten champions are gone per game."""
        return min(round(len(self.fearless_locked) / 10) if self.earlier is None else self.earlier, 2)

    @property
    def done(self) -> bool:
        return self.step >= len(DRAFT_ORDER)

    def next_turn(self) -> tuple[str, str] | None:
        return None if self.done else draft_order(self.first)[self.step]

    def team_for(self, side: str) -> str:
        return self.blue if side == "blue" else self.red

    def picks(self, side: str) -> list[str]:
        return [c for a, s, c in self.actions if a == "pick" and s == side]

    def unavailable(self) -> set[str]:
        return {c for _, _, c in self.actions if c} | self.fearless_locked


@dataclass
class TeamView:
    """One team and its line-up as arrays over champions (n) and roles (5)."""
    games: np.ndarray   # (5, n) stage games of the player in each role on each champion
    share: np.ndarray   # (5, n) role probability x share of the player's recent pool
    pick: np.ndarray    # (n,) in how many of its games the team picks it
    first: np.ndarray   # (n,) how often it is the team's first pick
    known: np.ndarray   # (5,) False when the data has no stage games for that player in that role
    league: str         # where the team plays most of its games, "" for a team without any
    # Habits: how many times more often than others with the same chances
    plays: np.ndarray   # (5, n) role probability x how much more the player plays it than others in that role
    picks: np.ndarray   # (n,) log of how much more the team picks it
    bans: np.ndarray    # (n,) log of how much more the team bans it
    banned: np.ndarray  # (n,) log of how much more others ban it against them


@dataclass(frozen=True)
class Scores:
    """How one team picks (or bans) against another: the log-odds of all n champions, in parts that add up."""
    own_roles: np.ndarray    # (32, n) by the roles the acting team has open, with everything that never changes
    their_roles: np.ndarray  # (2, 32, n) by the roles the other team has open, before and in the second ban phase.
    #                          No feature tells those two apart any more
    moment: np.ndarray       # (20, n) by step: is the champion drafted early or late?
    opening: np.ndarray      # (n,) added for a team's first pick
    own_ban: float           # added for a champion the acting team banned in the last game (see ban_memory)
    their_ban: float         # the same for the other team's bans

    def at(self, own: int | np.ndarray, theirs: int | np.ndarray, step: int, first_pick: bool) -> np.ndarray:
        """Unnormalised log-probabilities for these open roles (numbers as in OPEN_ROLES), without the ban memory."""
        z = self.own_roles[own] + self.their_roles[int(step >= SECOND_BANS), theirs] + self.moment[step]
        return z + self.opening if first_pick else z


def ban_memory(games: Iterable[Mapping[str, Iterable[str]]]) -> dict[str, dict[str, float]]:
    """What each team banned earlier in a series: 1 for the last game, 0.5 for the ones before it.

    `games` are the games played so far, oldest first, each as {team: champions it banned}.
    """
    memory: dict[str, dict[str, float]] = defaultdict(dict)
    for game in games:
        for bans in memory.values():
            bans.update(dict.fromkeys(bans, 0.5))
        for team, bans in game.items():
            memory[team].update(dict.fromkeys(filter(None, bans), 1.0))
    return dict(memory)


class DraftModel:
    def __init__(self, store: Store, as_of: datetime | None = None, weights: dict | None = None):
        self.store = store
        self.as_of = as_of or (store.latest_date + timedelta(days=1))
        self.games = [g for g in store.valid_games if g.started_at < self.as_of]
        self.weights = weights or load_weights()
        self.names: dict[str, str] = {}  # display names of teams that are not in the data
        self.edited: set[str] = set()  # players whose champion pool was entered or changed by hand
        self.disabled: frozenset[str] = frozenset()  # champions nobody can pick or ban at the moment
        self._meta: dict[str, dict[str, np.ndarray]] = {}  # by league, see _popular()
        self._views: dict[str, TeamView] = {}
        self._scores: dict[tuple[str, str, str], Scores] = {}
        self._build()

    # ---- statistics from past games -----------------------------------------------------------
    def _build(self) -> None:
        fates: list[tuple[int, int, str]] = []  # (game, what became of it, champion), see TOOK
        gone: dict[str, set[str]] = defaultdict(set)  # by series
        plays: dict[str, Counter] = defaultdict(Counter)
        leagues: dict[str, Counter] = defaultdict(Counter)
        self.team_pick: dict[str, Counter] = defaultdict(Counter)
        self.team_w: Counter = Counter()
        self.player_pool: dict[str, dict[str, PoolEntry]] = defaultdict(dict)
        self.player_name: dict[str, str] = {}
        self.player_role: dict[str, Counter] = defaultdict(Counter)
        self.player_team: dict[str, str] = {}
        self.lineup: dict[str, dict[str, str]] = {}
        self.meta_wins: Counter = Counter()
        self.meta_games: Counter = Counter()
        self._age: np.ndarray = np.array([(self.as_of - g.started_at).total_seconds() / 86400 for g in self.games])

        for i, (g, lately, played) in enumerate(zip(self.games, self._recent(LATELY).tolist(), self._recent(PLAYED).tolist())):
            fates += [(i, 0, c) for c in gone[g.series_id]]
            for d in g.draft:
                if d.champion:
                    fates.append((i, d.seq, d.champion))
                    if d.action == "pick":
                        gone[g.series_id].add(d.champion)
                        self.team_pick[d.team_id][d.champion] += lately
            for t in (g.blue, g.red):
                self.team_w[t] += lately
                leagues[t][g.league_now] += 1
                roles = {p.role: p.player_id for p in g.picks if p.team_id == t and p.role and "test" not in p.player.lower()}
                if len(roles) == 5:
                    self.lineup[t] = roles
            for p in g.picks:
                if p.role:
                    plays[p.champion][p.role] += played
                    self.player_role[p.player_id][p.role] += 1
                e = self.player_pool[p.player_id].setdefault(p.champion, PoolEntry(p.champion, 0, 0, 0.0))
                e.games += 1
                e.wins += bool(p.won)
                e.weight += played
                self.player_name[p.player_id] = p.player
                self.player_team[p.player_id] = p.team_id
                self.meta_games[p.champion] += 1
                self.meta_wins[p.champion] += bool(p.won)

        self.champions = sorted({c for *_, c in fates} | set(plays))
        self.cidx = {c: i for i, c in enumerate(self.champions)}
        n = len(self.champions)
        self._fate: np.ndarray = np.full((len(self.games), n), LEFT, np.int16)
        if fates:
            game, fate, champion = zip(*fates)
            self._fate[game, [self.cidx[c] for c in champion]] = fate
        # A few drafts miss an action and number on as if it hadn't been there. Only complete ones say who took what when.
        self._complete: np.ndarray = np.array([g.complete_draft for g in self.games], dtype=float)
        self._teams: np.ndarray = np.array([(g.blue, g.red) for g in self.games], dtype=object).reshape(-1, 2)
        self._first: np.ndarray = np.array([getattr(g, g.first_side) for g in self.games], dtype=object)
        self._patch: np.ndarray = np.array([g.patch for g in self.games], dtype=object)
        self.latest_patch: str = self.games[-1].patch if self.games else ""
        self.league: dict[str, str] = {t: c.most_common(1)[0][0] for t, c in leagues.items()}  # each team's own
        self._home: np.ndarray = np.array([[self.league[t] for t in pair] for pair in self._teams], dtype=object).reshape(-1, 2)

        role_plays = np.array([[plays[c][role] for c in self.champions] for role in ROLES], dtype=float)
        self.role_dist: np.ndarray = (role_plays + 0.05) / (role_plays.sum(0) + 0.25)  # P(role | champion)
        self._role_share: np.ndarray = role_plays / np.maximum(role_plays.sum(1, keepdims=True), 1e-9)  # P(champion | role)
        self._take_turns()
        self.presence: np.ndarray = self._presence(14)  # last few weeks
        self.presence_long: np.ndarray = self._presence(LATELY)
        slots = self._fates(self._recent(TIMING))[:, 1:LEFT] @ (np.array(SLOT_OF_STEP)[:, None] == np.arange(len(SLOT_GROUPS)))
        slot_total, champ_total = slots.sum(0), slots.sum(1)
        here = slots / np.where(slot_total > 0, slot_total, 1)
        overall = champ_total / (slot_total.sum() or 1)
        affinity = np.log((here + EPS) / (overall[:, None] + EPS))
        affinity[champ_total == 0] = 0
        affinity[:, slot_total == 0] = 0
        self._affinity: np.ndarray = affinity.T[SLOT_OF_STEP]  # (20, n): is the champion drafted early or late?

    def _take_turns(self) -> None:
        """For seat(): champions take a role in turn, the one with the clearest role first."""
        order = np.argsort(-self.role_dist.max(0), kind="stable")
        self._turn: np.ndarray = np.argsort(order)
        best = np.where(OPEN_ROLES > 0, self.role_dist.T[order][:, None], -1).argmax(-1)
        # (n by turn, 32) what is open once the champion has taken its best open role
        self._left: np.ndarray = np.arange(32) & ~(1 << best)

    def _vec(self, counts: Mapping[str, float]) -> np.ndarray:
        return np.array([counts.get(c, 0.0) for c in self.champions], dtype=float)

    def _recent(self, days: float) -> np.ndarray:
        """(games,) 1 for a game just played, half that for every `days` days it's older."""
        return 0.5 ** (self._age / days)

    def _presence(self, days: float) -> np.ndarray:
        """(n,) share of games in which a champion was picked or banned."""
        weight = self._recent(days) * np.array([bool(g.draft) for g in self.games])
        return weight @ ((self._fate > 0) & (self._fate < LEFT)) / (weight.sum() or 1.0)

    def _fates(self, weight: np.ndarray, games: np.ndarray | slice = slice(None)) -> np.ndarray:
        """(n, 22) in how many games (weighted) each champion was gone, went on each turn and was left over, see TOOK."""
        n = len(self.champions)
        cells = self._fate[games] + (LEFT + 1) * np.arange(n)
        return np.bincount(cells.ravel(), np.repeat(weight * self._complete[games], n), (LEFT + 1) * n).reshape(n, -1)

    def _popular(self, league: str) -> dict[str, np.ndarray]:
        """How often champions get taken when they're there to be taken, as it looks from one league.

        Per turn, over 7 and 60 days, on a log scale, and as plain rates for `_habits`.
        """
        if league not in self._meta:
            near = 1 + (OWN_LEAGUE - 1) * (self._home == league).mean(1)
            near = near * np.where(self._patch == self.latest_patch, LATEST_PATCH, 1)
            now, lately = (self._fates(self._recent(days) * near) for days in (NOW, LATELY))

            def rate(fates: np.ndarray, *actions: str) -> np.ndarray:
                took, had = (fates @ sum(x[a, who] for a in actions for who in ("first", "second")) for x in (TOOK, HAD))
                return took / np.maximum(had, 1e-9)
            self._meta[league] = {
                "meta_short": np.log(20 * rate(now, "pick", "ban") + EPS), "meta_long": np.log(20 * rate(lately, "pick", "ban") + EPS),
                "meta_pick_short": np.log(20 * rate(now, "pick") + EPS), "pick": rate(lately, "pick"), "ban": rate(lately, "ban")}
        return self._meta[league]

    def _habits(self, team: str, league: str) -> dict[str, np.ndarray]:
        """How much more a team picks and bans each champion than others would with the same chances, and others against it.

        As the log of (times + 1) / (expected times + 1), so one odd pick isn't a habit yet.
        """
        games = np.flatnonzero((self._teams == team).any(1))
        lately, leads, usual = self._recent(LATELY)[games], self._first[games] == team, self._popular(league)
        fates = {"first": self._fates(lately * leads, games), "second": self._fates(lately * ~leads, games)}

        def habit(action: str, turns: dict[str, str]) -> np.ndarray:
            times, chances = (sum(fates[order] @ x[action, who] for order, who in turns.items()) for x in (TOOK, HAD))
            return np.log((times + 1) / (chances * usual[action] + 1))
        own, others = {"first": "first", "second": "second"}, {"first": "second", "second": "first"}
        opening = sum(fates[who][:, TOOK["pick", who].argmax()] for who in own)
        return {"picks": habit("pick", own), "bans": habit("ban", own), "banned": habit("ban", others),
                "first": opening / (lately.sum() or 1.0)}

    # ---- rosters --------------------------------------------------------------------------------
    def with_rosters(self, lineups: dict[str, dict[str, str]], pools: dict[str, dict[str, PoolEntry]] | None = None,
                     player_names: dict[str, str] | None = None, team_names: dict[str, str] | None = None) -> DraftModel:
        """A light copy with other line-ups and champion pools (new signings, coach edits)."""
        m = copy.copy(self)
        m.lineup = {**self.lineup, **{t: {**self.lineup.get(t, {}), **lu} for t, lu in lineups.items()}}
        m.player_pool = {**self.player_pool, **(pools or {})}
        m.player_name = {**self.player_name, **(player_names or {})}
        m.names = {**self.names, **(team_names or {})}
        m.edited = self.edited | set(pools or {})
        m._views, m._scores = {}, {}
        return m

    def with_champions(self, new: Mapping[str, Iterable[str]], disabled: Iterable[str] = ()) -> DraftModel:
        """A light copy that also knows champions nobody has brought to stage, and never picks or bans the disabled ones.

        `new` gives the roles of each new champion: those of the players who have it. Its other features say what we know,
        which is that no team has used it. So teams rarely go for it by themselves, and a coach who wants it has to plan it.
        """
        roles = {c: set(r) for c, r in new.items() if c not in self.cidx}
        disabled = self.disabled.union(disabled)
        if not roles and disabled == self.disabled:
            return self
        m, k = copy.copy(self), len(roles)
        m.champions = [*self.champions, *roles]
        m.cidx = {c: i for i, c in enumerate(m.champions)}
        plays = np.array([[role in r for r in roles.values()] for role in ROLES], dtype=float)
        m.role_dist = np.hstack([self.role_dist, plays / plays.sum(0)])
        m._take_turns()
        m.presence = np.pad(self.presence, (0, k))
        # A missed ban in a simulated draft counts as a ban of the rarest champion, and that mustn't be one of these.
        m.presence_long = np.pad(self.presence_long, (0, k), constant_values=self.presence_long.min())
        m._affinity = np.pad(self._affinity, ((0, 0), (0, k)))
        m._fate = np.pad(self._fate, ((0, 0), (0, k)), constant_values=LEFT)  # it was there in every game, and nobody took it
        m._role_share = np.pad(self._role_share, ((0, 0), (0, k)))
        m.disabled = disabled
        m._meta, m._views, m._scores = {}, {}, {}
        return m

    def with_roles(self, played: Iterable[tuple[str, str]]) -> DraftModel:
        """A light copy in which these champions suit these roles, because a coach says one of the players plays them there."""
        new: dict[str, set[int]] = {}
        for champion, role in played:
            r = ROLES.index(role)
            if self.role_dist[r, self.cidx[champion]] <= SUITS:
                new.setdefault(champion, set()).add(r)
        if not new:
            return self
        m = copy.copy(self)
        m.role_dist = self.role_dist.copy()
        for champion, roles in new.items():
            share = m.role_dist[:, self.cidx[champion]]  # a view, so this changes the table
            share *= (1 - VOUCHED * len(roles)) / (1 - share[list(roles)].sum())
            share[list(roles)] = VOUCHED
        m._take_turns()
        m._views, m._scores = {}, {}
        return m

    def view(self, team: str) -> TeamView:
        if team not in self._views:
            games, recent = np.zeros((2, 5, len(self.champions)))
            for r, role in enumerate(ROLES):
                pid = self.lineup.get(team, {}).get(role) or ""
                if self.role_swap(pid, role):
                    continue  # what they played in another role says nothing about this one
                for c, e in self.player_pool.get(pid, {}).items():
                    if (i := self.cidx.get(c)) is not None:
                        games[r, i], recent[r, i] = e.games, e.weight
            total, league = recent.sum(1, keepdims=True), self.league.get(team, "")
            self._views[team] = TeamView(
                games=games, share=self.role_dist * recent / np.where(total > 0, total, 1),
                pick=self._vec(self.team_pick.get(team, {})) / (self.team_w[team] or 1.0),
                known=((games >= COMFORT_GAMES) & (self.role_dist > SUITS)).any(1), league=league,
                plays=self.role_dist * (recent + 1) / (total * self._role_share + 1), **self._habits(team, league))
        return self._views[team]

    def role_swap(self, player: str, role: str) -> bool:
        """True for a player with stage games, but none in this role and no pool entered by hand."""
        roles = self.player_role.get(player)
        return bool(roles) and not roles[role] and player not in self.edited

    def comfort(self, team: str) -> np.ndarray:
        """(5, n) True where the player in that role has COMFORT_GAMES or more games on a champion of that role."""
        return (self.view(team).games >= COMFORT_GAMES) & (self.role_dist > SUITS)

    def off_comfort(self, player: str, role: str, champion: str) -> bool:
        """Was that player off comfort on this champion? The same rule as in `comfort`, for a match that was really played."""
        entry, i = self.player_pool.get(player, {}).get(champion), self.cidx.get(champion)
        return entry is None or i is None or entry.games < COMFORT_GAMES or bool(self.role_dist[ROLES.index(role), i] <= SUITS)

    def pool(self, player: str | None) -> list[PoolEntry]:
        return sorted(self.player_pool.get(player or "", {}).values(), key=lambda e: (-e.weight, -e.games))

    def team_name(self, team: str | None) -> str:
        return self.names.get(team or "") or self.store.team_name(team)

    # ---- roles ----------------------------------------------------------------------------------
    def seat(self, seated: list[np.ndarray], champion: np.ndarray) -> np.ndarray:
        """Add the next pick of many drafts to `seated` and return which roles are still open, as numbers into OPEN_ROLES.

        The champion with the clearest role takes it first, then the next one, and so on. So a new pick can move the
        ones before it, and `seated` keeps all picks so far in the order in which they take their roles.
        """
        turn, open_ = self._turn[champion], ALL_OPEN
        for i, other_turn in enumerate(seated):
            seated[i], turn = np.minimum(other_turn, turn), np.maximum(other_turn, turn)
        seated.append(turn)
        for turn in seated:
            open_ = self._left[turn, open_]
        return open_

    def assign_roles(self, team: str, picks: list[str]) -> dict[str, str]:
        """Most likely role for each pick, one role each, favouring players who already play the champion."""
        idx = [self.cidx[c] for c in picks if c in self.cidx]
        if not idx:
            return {}
        score = np.log(self.role_dist[:, idx] + 0.01) + 0.5 * self.comfort(team)[:, idx]
        best = max(_perms(len(idx)), key=lambda p: sum(score[r, j] for j, r in enumerate(p)))
        return {self.champions[i]: ROLES[r] for i, r in zip(idx, best)}

    def could_play(self, team: str, picks: list[str]) -> np.ndarray:
        """(5, n) True where a champion suits a role that still needs one, with the picks so far where `assign_roles` puts them."""
        taken = self.assign_roles(team, picks).values()
        return (self.role_dist > SUITS) & np.array([[role not in taken] for role in ROLES])

    # ---- features -------------------------------------------------------------------------------
    # One method per group, by what the columns depend on. Open roles come as (5,) or (m, 5) of 0/1 -> (n,) or (m, n).
    def _fixed(self, action: str, me: TeamView, opp: TeamView) -> dict[str, np.ndarray]:
        meta = self._popular(me.league or opp.league)  # a new team plays in the league of its opponent
        cols = {k: meta[k] for k in ("meta_short", "meta_long")}
        if action == "pick":
            return cols | {"meta_pick_short": meta["meta_pick_short"], "team_habit": me.picks}
        return cols | {"team_habit": me.bans, "target_habit": opp.picks, "banned_vs_target": opp.banned}

    def _by_own_roles(self, action: str, me: TeamView, open_: np.ndarray) -> dict[str, np.ndarray]:
        fit, habit = self._fit(me, open_)
        return {"role_fit": fit, "player_habit": habit} if action == "pick" else {"own_player_habit": habit}

    def _by_their_roles(self, action: str, opp: TeamView, open_: np.ndarray) -> dict[str, np.ndarray]:
        if action == "pick":
            return {}
        fit, habit = self._fit(opp, open_)
        return {"target_role_fit": fit, "target_player_habit": habit}

    def _fit(self, team: TeamView, open_: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Does the champion fit an open role, and how much more do the players there play it than others in their role?"""
        fit = np.log(open_ @ self.role_dist + EPS)
        return fit, np.log(open_ @ team.plays + EPS) - fit

    def _opening(self, action: str, me: TeamView) -> dict[str, np.ndarray]:
        return {"team_first_pick": np.log(me.first + EPS)} if action == "pick" else {}

    def scores(self, action: str, team: str, against: str) -> Scores:
        """Features times weights for every set of open roles and every step."""
        key = action, team, against
        found = self._scores.get(key)
        if found is None:
            w, me, opp, nothing = self.weights[action], self.view(team), self.view(against), np.zeros(len(self.champions))

            def total(columns: dict[str, np.ndarray]) -> np.ndarray:
                return sum((w[k] * v for k, v in columns.items()), nothing)
            if len(self._scores) > 100:
                self._scores.clear()
            own_roles = total(self._fixed(action, me, opp)) + total(self._by_own_roles(action, me, OPEN_ROLES))
            own_roles[:, [self.cidx[c] for c in self.disabled if c in self.cidx]] = -np.inf  # never picked, never banned
            found = self._scores[key] = Scores(
                own_roles=own_roles,
                their_roles=np.broadcast_to(total(self._by_their_roles(action, opp, OPEN_ROLES)), (2, 32, len(nothing))),
                moment=w["slot_affinity"] * self._affinity, opening=total(self._opening(action, me)),
                own_ban=w["series_own_ban"], their_ban=w["series_opp_ban"])
        return found

    def _open(self, state: DraftState, side: str) -> int:
        """Which roles this side still has to fill, as a number into OPEN_ROLES."""
        seated, open_ = [], ALL_OPEN
        for c in state.picks(side):
            if c in self.cidx:
                open_ = self.seat(seated, np.array(self.cidx[c]))
        return int(open_)

    def candidates(self, state: DraftState) -> np.ndarray:
        blocked = state.unavailable()
        return np.array([i for i, c in enumerate(self.champions) if c not in blocked])

    def features(self, state: DraftState) -> tuple[str, list[str], np.ndarray]:
        """The full feature matrix for the next action, one row per available champion (used for training)."""
        action, side = state.next_turn()
        team, against = state.team_for(side), state.team_for(other(side))
        me, opp, n = self.view(team), self.view(against), len(self.champions)
        cols = self._fixed(action, me, opp) | {"slot_affinity": self._affinity[state.step]}
        cols |= self._by_own_roles(action, me, OPEN_ROLES[self._open(state, side)])
        cols |= self._by_their_roles(action, opp, OPEN_ROLES[self._open(state, other(side))])
        cols |= {k: v * (not state.picks(side)) for k, v in self._opening(action, me).items()}
        cols |= {"series_own_ban": self._vec(state.past_bans.get(team, {})),
                 "series_opp_ban": self._vec(state.past_bans.get(against, {}))}
        idx = self.candidates(state)
        X = np.column_stack([cols[k] for k in (PICK_FEATURES if action == "pick" else BAN_FEATURES)])[idx]
        return action, [self.champions[i] for i in idx], X

    # ---- predictions ----------------------------------------------------------------------------
    def probabilities(self, state: DraftState, action: str, side: str) -> np.ndarray:
        """P(the team on `side` would pick or ban each champion now), as an array over all champions."""
        team, against = state.team_for(side), state.team_for(other(side))
        scores, step = self.scores(action, team, against), min(state.step, len(DRAFT_ORDER) - 1)
        logits = scores.at(self._open(state, side), self._open(state, other(side)), step, not state.picks(side))
        for bans, weight in ((state.past_bans.get(team), scores.own_ban), (state.past_bans.get(against), scores.their_ban)):
            if bans:
                logits = logits + weight * self._vec(bans)
        logits = logits / self.heat(state, action)
        idx = self.candidates(state)
        out = np.zeros(len(self.champions))
        p = np.exp(logits[idx] - logits[idx].max())
        out[idx] = p / p.sum()
        return out

    def heat(self, state: DraftState, action: str) -> float:
        """Above 1 it softens the percentages, below 1 it sharpens them. The first game of a series is the easiest to read."""
        return self.weights.get("temperature", {}).get(action, (1.0, 1.0, 1.0))[state.stage]

    def predict(self, state: DraftState, top: int = 10) -> list[tuple[str, float]]:
        if state.done:
            return []
        p = self.probabilities(state, *state.next_turn())
        return [(self.champions[i], float(p[i])) for i in np.argsort(-p)[:top] if p[i] > 0]

    # ---- live draft help --------------------------------------------------------------------------
    def advise(self, state: DraftState, us_side: str, top: int = 6, planned: tuple[str, ...] = ()) -> dict:
        """What the opponent is likely to do and what is worth taking for us.

        On our turn only champions count that suit a role that still needs one: ours for a pick, theirs for a ban. They are
        ordered by how much we want one (`ours`) and how much they do (`theirs`). A pick both gives us the champion and takes
        it from them, so the two add up, as long as our player is comfortable on it. Nobody picks a champion they can't
        play to keep it from the others. A ban takes it from both teams, so ours counts against it. Champions the coach
        already put in the plan come first.
        """
        them_side = other(us_side)
        turn = state.next_turn()
        action, side = turn or (None, None)
        phase = action or "pick"
        ours = self.probabilities(state, "pick", us_side)
        theirs = self.probabilities(state, "pick", them_side)
        out: dict = {"turn": None if not turn else {"seq": state.step + 1, "action": action, "side": side,
                                                    "ours": side == us_side}}
        if turn and side == them_side:
            p = self.probabilities(state, action, them_side)
            owner = them_side if action == "pick" else us_side
            out["predicted"] = [self.describe(i, owner, state, probability=p[i]) for i in np.argsort(-p)[:top]]
            out["suggested"] = []
        else:
            owner = us_side if phase == "pick" else them_side
            us, could = state.team_for(us_side), self.could_play(state.team_for(owner), state.picks(owner))
            knows = (could & (self.comfort(us) | ~self.view(us).known[:, None])).any(0)
            value = ours + theirs * knows if phase == "pick" else theirs - ours
            fits, gone = could.any(0), state.unavailable()
            suits = [i for i in np.argsort(-value) if fits[i] and self.champions[i] not in gone]
            first = [self.cidx[c] for c in dict.fromkeys(planned) if self.cidx.get(c) in suits]
            order = first + [i for i in suits if i not in first][:top]
            out["suggested"] = [self.describe(i, owner, state, ours=ours[i], theirs=theirs[i]) for i in order] if turn else []
            out["predicted"] = [self.describe(i, them_side, state, probability=theirs[i])
                                for i in np.argsort(-theirs)[:top] if theirs[i] > 0]
        return out

    def describe(self, i: int, owner_side: str, state: DraftState, **numbers: float) -> dict:
        """A champion with the facts a coach would ask for: who would play it, and how it has been doing."""
        c, team = self.champions[i], state.team_for(owner_side)
        view, could = self.view(team), self.could_play(team, state.picks(owner_side))[:, i]
        fit = self.role_dist[:, i] * (0.2 + (view.games[:, i] >= COMFORT_GAMES) + view.share[:, i])
        role = ROLES[int((fit * could if could.any() else fit).argmax())]
        player = self.lineup.get(team, {}).get(role)
        e = self.player_pool.get(player or "", {}).get(c)
        return {"champion": c, "role": role, "player": self.player_name.get(player or ""),
                "player_games": e.stage_games if e else 0, "player_wins": e.wins if e else 0,
                "added": bool(e) and not e.stage_games,  # the coach says they can play it
                "team_rate": round(float(view.pick[i]), 3), "presence": round(float(self.presence[i]), 3),
                **{k: round(float(v), 4) for k, v in numbers.items()}}

    def pools(self, team: str, locked: set[str]) -> list[dict]:
        """Per player: comfort champions still available and already gone in this series."""
        comfort, out = self.comfort(team), []
        for r, role in enumerate(ROLES):
            pid = self.lineup.get(team, {}).get(role)
            entries = [e for e in self.pool(pid) if e.champion in self.cidx and comfort[r, self.cidx[e.champion]]]
            out.append({"role": role, "player_id": pid, "player": self.player_name.get(pid or ""),
                        "champions": [{"champion": e.champion, "games": e.stage_games, "wins": e.wins,
                                       "gone": e.champion in locked} for e in entries]})
        return out


def _perms(k: int) -> list[tuple[int, ...]]:
    from itertools import permutations
    return list(permutations(range(5), k))


def state_from_game(g: Game, upto: int, fearless_locked: set[str] | None = None,
                    past_bans: dict[str, dict[str, float]] | None = None) -> DraftState:
    """The draft of a real game after its first `upto` actions."""
    return DraftState(g.blue, g.red, [(d.action, g.side_of(d.team_id), d.champion) for d in g.draft[:upto]],
                      set(fearless_locked or ()), g.first_side, past_bans or {})


def fearless_locks_before(store: Store, g: Game) -> set[str]:
    """Champions picked in earlier games of the same series (hard Fearless)."""
    series = store.series.get(g.series_id)
    if not series:
        return set()
    return {d.champion for prev in series.games if prev.number < g.number for d in prev.draft if d.action == "pick"}


def bans_before(store: Store, g: Game) -> dict[str, dict[str, float]]:
    """What both teams banned in earlier games of the same series, as ban_memory()."""
    series = store.series.get(g.series_id)
    earlier = [prev for prev in series.games if prev.number < g.number] if series else []
    return ban_memory({team: [d.champion for d in prev.draft if d.action == "ban" and d.team_id == team]
                       for team in (prev.blue, prev.red)} for prev in earlier)


_MODEL_CACHE: dict[str, DraftModel] = {}
KEPT_DAYS = 20


def get_model(store: Store, as_of: datetime | None = None) -> DraftModel:
    key = as_of.date().isoformat() if as_of else "latest"
    if key not in _MODEL_CACHE:
        model = _MODEL_CACHE[key] = DraftModel(store, as_of)
        # Every past series somebody opens needs the model of its morning. Keep the last few, and today's for good.
        for old in [k for k in list(_MODEL_CACHE) if k != "latest"][:-KEPT_DAYS]:
            _MODEL_CACHE.pop(old, None)
        return model
    return _MODEL_CACHE[key]
