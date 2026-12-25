"""Draft model: how likely is each available champion to be picked or banned next?

A conditional logit (softmax) over the champions still available. Every champion gets a small vector of
interpretable features and learned weights turn them into probabilities:

* meta     - recency-weighted pick/ban presence across all leagues (short and long memory);
* team     - how often the acting team picks (or bans) the champion;
* player   - how much the players in the open roles play it (share of pool, games);
* target   - for bans: how much the *opponent* and the players in their open roles play it;
* role fit - whether the champion fits a role still to fill;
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

from .config import ROLES
from .data import DRAFT_ORDER, Game, Store, draft_order, other

WEIGHTS_PATH = Path(__file__).with_name("weights.json")
EPS = 1e-3
COMFORT_GAMES = 3  # a champion counts as comfortable once the player has this many stage games on it

PICK_FEATURES = ["meta_short", "meta_long", "meta_pick_short", "team_pick", "team_first_pick",
                 "player_share", "player_games", "role_fit", "opp_threat", "patch_new",
                 "patch_presence", "slot_affinity", "series_own_ban", "series_opp_ban"]
BAN_FEATURES = ["meta_short", "meta_long", "meta_ban_short", "team_ban", "target_team_pick",
                "target_player_share", "target_player_games", "target_role_fit", "banned_vs_target",
                "phase2_target_share", "own_player_share", "patch_presence", "slot_affinity", "series_own_ban",
                "series_opp_ban"]
# Draft slots grouped into phases a champion tends to be drafted in (blind early vs counter late).
SLOT_GROUPS = ("b1", "p1", "p2", "p3", "p4", "b2", "p5", "p6", "p7")
SLOT_OF_STEP = [0] * 6 + [1, 2, 2, 3, 3, 4] + [5] * 4 + [6, 7, 7, 8]
SECOND_BANS = 12  # the step at which the second ban phase starts
# The roles a team still has to fill, as a number from 0 to 31: role r is open while OPEN_ROLES[number][r] is 1.
OPEN_ROLES = np.array([[number >> r & 1 for r in range(5)] for number in range(32)], dtype=float)
ALL_OPEN = 31


def load_weights() -> dict:
    """{"pick": {...}, "ban": {...}, "temperature": {...}} as written by train.py."""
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

    @property
    def step(self) -> int:
        return len(self.actions)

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
    played: np.ndarray  # (5, n) role probability x games
    pick: np.ndarray    # (n,) how often the team picks it
    ban: np.ndarray     # (n,) how often the team bans it
    first: np.ndarray   # (n,) how often it is the team's first pick
    banned_vs: np.ndarray  # (n,) how often opponents ban it against them
    known: np.ndarray   # (5,) False when the data has no stage games for that player in that role


@dataclass(frozen=True)
class Scores:
    """How one team picks (or bans) against another: the log-odds of all n champions, in parts that add up."""
    own_roles: np.ndarray    # (32, n) by the roles the acting team has open, with everything that never changes
    their_roles: np.ndarray  # (2, 32, n) by the roles the other team has open, before and in the second ban phase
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
        self._views: dict[str, TeamView] = {}
        self._scores: dict[tuple[str, str, str], Scores] = {}
        self._build()

    # ---- statistics from past games -----------------------------------------------------------
    def _build(self) -> None:
        meta_short, meta_long, pick_short, ban_short = Counter(), Counter(), Counter(), Counter()
        short_total = long_total = 0.0
        role_counts: dict[str, Counter] = defaultdict(Counter)
        slot_counts: dict[str, np.ndarray] = defaultdict(lambda: np.zeros(len(SLOT_GROUPS)))
        patch_presence: dict[str, Counter] = defaultdict(Counter)
        patch_games: Counter = Counter()
        self.team_pick: dict[str, Counter] = defaultdict(Counter)
        self.team_ban: dict[str, Counter] = defaultdict(Counter)
        self.team_first: dict[str, Counter] = defaultdict(Counter)
        self.banned_vs: dict[str, Counter] = defaultdict(Counter)
        self.team_w: Counter = Counter()
        self.player_pool: dict[str, dict[str, PoolEntry]] = defaultdict(dict)
        self.player_name: dict[str, str] = {}
        self.player_role: dict[str, Counter] = defaultdict(Counter)
        self.player_team: dict[str, str] = {}
        self.lineup: dict[str, dict[str, str]] = {}
        self.latest_patch = ""
        self.meta_wins: Counter = Counter()
        self.meta_games: Counter = Counter()

        for g in self.games:
            age = (self.as_of - g.started_at).total_seconds() / 86400
            ws, wl, wp = 0.5 ** (age / 14), 0.5 ** (age / 60), 0.5 ** (age / 120)
            short_total += ws
            long_total += wl
            self.latest_patch = g.patch
            patch_games[g.patch] += 1
            seen, first_done = set(), set()
            for d in g.draft:
                c = d.champion
                if not c:
                    continue
                if 1 <= d.seq <= 20:
                    slot_counts[c][SLOT_OF_STEP[d.seq - 1]] += wl
                if c not in seen:
                    seen.add(c)
                    patch_presence[g.patch][c] += 1
                    meta_short[c] += ws
                    meta_long[c] += wl
                if d.action == "pick":
                    pick_short[c] += ws
                    self.team_pick[d.team_id][c] += wl
                    if d.team_id not in first_done:
                        first_done.add(d.team_id)
                        self.team_first[d.team_id][c] += wl
                else:
                    ban_short[c] += ws
                    self.team_ban[d.team_id][c] += wl
                    self.banned_vs[g.opponent(d.team_id)][c] += wl
            for t in (g.blue, g.red):
                self.team_w[t] += wl
                roles = {p.role: p.player_id for p in g.picks if p.team_id == t and p.role and "test" not in p.player.lower()}
                if len(roles) == 5:
                    self.lineup[t] = roles
            for p in g.picks:
                if p.role:
                    role_counts[p.champion][p.role] += 1
                    self.player_role[p.player_id][p.role] += 1
                e = self.player_pool[p.player_id].setdefault(p.champion, PoolEntry(p.champion, 0, 0, 0.0))
                e.games += 1
                e.wins += bool(p.won)
                e.weight += wp
                self.player_name[p.player_id] = p.player
                self.player_team[p.player_id] = p.team_id
                self.meta_games[p.champion] += 1
                self.meta_wins[p.champion] += bool(p.won)

        self.champions = sorted(set(meta_long) | set(role_counts))
        self.cidx = {c: i for i, c in enumerate(self.champions)}
        n = len(self.champions)
        self.role_dist: np.ndarray = np.full((5, n), 0.2)  # P(role | champion)
        for c, counts in role_counts.items():
            self.role_dist[:, self.cidx[c]] = [(counts[r] + 0.05) / (counts.total() + 0.25) for r in ROLES]
        self._take_turns()
        short_total, long_total = short_total or 1.0, long_total or 1.0
        self.presence: np.ndarray = self._vec(meta_short) / short_total  # last few weeks
        self.presence_long: np.ndarray = self._vec(meta_long) / long_total
        pn = patch_games[self.latest_patch]
        patch = self._vec(patch_presence[self.latest_patch])
        patch_rate = patch / pn if pn >= 10 else self.presence_long
        slots = np.array([slot_counts[c] for c in self.champions]).reshape(n, len(SLOT_GROUPS))
        slot_total, champ_total = slots.sum(0), slots.sum(1)
        here = slots / np.where(slot_total > 0, slot_total, 1)
        overall = champ_total / (slot_total.sum() or 1)
        affinity = np.log((here + EPS) / (overall[:, None] + EPS))
        affinity[champ_total == 0] = 0
        affinity[:, slot_total == 0] = 0
        self._affinity: np.ndarray = affinity.T[SLOT_OF_STEP]  # (20, n): is the champion drafted early or late?
        self._meta: dict[str, np.ndarray] = {
            "meta_short": np.log(self.presence + EPS),
            "meta_long": np.log(self.presence_long + EPS),
            "meta_pick_short": np.log(self._vec(pick_short) / short_total + EPS),
            "meta_ban_short": np.log(self._vec(ban_short) / short_total + EPS),
            "patch_new": (patch > 0).astype(float),
            "patch_presence": np.log(patch_rate + EPS),
        }

    def _take_turns(self) -> None:
        """For seat(): champions take a role in turn, the one with the clearest role first."""
        order = np.argsort(-self.role_dist.max(0), kind="stable")
        self._turn: np.ndarray = np.argsort(order)
        best = np.where(OPEN_ROLES > 0, self.role_dist.T[order][:, None], -1).argmax(-1)
        # (n by turn, 32) what is open once the champion has taken its best open role
        self._left: np.ndarray = np.arange(32) & ~(1 << best)

    def _vec(self, counts: Mapping[str, float]) -> np.ndarray:
        return np.array([counts.get(c, 0.0) for c in self.champions], dtype=float)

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
        m._meta = {name: np.pad(v, (0, k), constant_values=0 if name == "patch_new" else np.log(EPS)) for name, v in self._meta.items()}
        m.disabled = disabled
        m._views, m._scores = {}, {}
        return m

    def view(self, team: str) -> TeamView:
        if team not in self._views:
            n = len(self.champions)
            games, share = np.zeros((5, n)), np.zeros((5, n))
            for r, role in enumerate(ROLES):
                pid = self.lineup.get(team, {}).get(role) or ""
                pool = self.player_pool.get(pid, {})
                if self.role_swap(pid, role):
                    pool = {}  # what they played in another role says nothing about this one
                total = sum(e.weight for e in pool.values())
                for c, e in pool.items():
                    if (i := self.cidx.get(c)) is not None:
                        games[r, i] = e.games
                        share[r, i] = e.weight / total if total else 0.0
            tw = self.team_w[team] or 1.0
            self._views[team] = TeamView(
                games=games, share=self.role_dist * share, played=self.role_dist * games,
                pick=self._vec(self.team_pick.get(team, {})) / tw, ban=self._vec(self.team_ban.get(team, {})) / tw,
                first=self._vec(self.team_first.get(team, {})) / tw,
                banned_vs=self._vec(self.banned_vs.get(team, {})) / tw,
                known=((games >= COMFORT_GAMES) & (self.role_dist > 0.15)).any(1))
        return self._views[team]

    def role_swap(self, player: str, role: str) -> bool:
        """True for a player with stage games, but none in this role and no pool entered by hand."""
        roles = self.player_role.get(player)
        return bool(roles) and not roles[role] and player not in self.edited

    def comfort(self, team: str) -> np.ndarray:
        """(5, n) True where the player in that role has COMFORT_GAMES or more games on a champion of that role."""
        return (self.view(team).games >= COMFORT_GAMES) & (self.role_dist > 0.15)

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
        return (self.role_dist > 0.15) & np.array([[role not in taken] for role in ROLES])

    # ---- features -------------------------------------------------------------------------------
    # One method per group, by what the columns depend on. Open roles come as (5,) or (m, 5) of 0/1 -> (n,) or (m, n).
    def _fixed(self, action: str, me: TeamView, opp: TeamView) -> dict[str, np.ndarray]:
        meta = self._meta
        if action == "pick":
            return {k: meta[k] for k in ("meta_short", "meta_long", "meta_pick_short", "patch_new", "patch_presence")} | {
                "team_pick": np.log(me.pick + EPS)}
        return {k: meta[k] for k in ("meta_short", "meta_long", "meta_ban_short", "patch_presence")} | {
            "team_ban": np.log(me.ban + EPS), "target_team_pick": np.log(opp.pick + EPS),
            "banned_vs_target": np.log(opp.banned_vs + EPS)}

    def _by_own_roles(self, action: str, me: TeamView, open_: np.ndarray) -> dict[str, np.ndarray]:
        share = np.log(open_ @ me.share + EPS)
        if action == "ban":
            return {"own_player_share": share}
        return {"player_share": share, "player_games": np.log1p(open_ @ me.played),
                "role_fit": np.log(open_ @ self.role_dist + EPS)}

    def _by_their_roles(self, action: str, opp: TeamView, open_: np.ndarray, step: int) -> dict[str, np.ndarray]:
        if action == "pick":
            return {"opp_threat": np.log(open_ @ opp.share + opp.pick / 5 + EPS)}
        share = np.log(open_ @ opp.share + EPS)
        return {"target_player_share": share, "target_player_games": np.log1p(open_ @ opp.played),
                "target_role_fit": np.log(open_ @ self.role_dist + EPS), "phase2_target_share": share * (step >= SECOND_BANS)}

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
                their_roles=np.stack([total(self._by_their_roles(action, opp, OPEN_ROLES, step))
                                      for step in (0, SECOND_BANS)]),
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
        cols |= self._by_their_roles(action, opp, OPEN_ROLES[self._open(state, other(side))], state.step)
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
        logits = logits / self.weights.get("temperature", {}).get(action, 1.0)
        idx = self.candidates(state)
        out = np.zeros(len(self.champions))
        p = np.exp(logits[idx] - logits[idx].max())
        out[idx] = p / p.sum()
        return out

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


def get_model(store: Store, as_of: datetime | None = None) -> DraftModel:
    key = as_of.date().isoformat() if as_of else "latest"
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = DraftModel(store, as_of)
    return _MODEL_CACHE[key]
