"""Play out whole Fearless series many times with the draft model choosing for both teams.

Each run drafts every game in order: bans and picks are sampled from the model's probabilities, picked champions are
locked for both teams for the rest of the series, and so every later game starts from what is left. Half the runs give
us first pick in the next game and half give it to them, then first pick alternates.

How a champion is drawn: each one has a weight (the model's score, zero once it's gone) and some luck, and the highest
product is chosen. With luck drawn as 1 / exponential, a champion wins exactly as often as its share of the weights.
The luck depends on the seed, the game, the step, the run and the champion, and on nothing else. Two plans simulated
with one seed therefore meet the same luck, and what differs between them is mostly the plan.

The simulator predicts how teams spend their champion pools. It does not predict who wins: in our data, draft
facts added almost nothing to a team-strength rating when predicting results (see winners.py).
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import permutations
from threading import Lock

import numpy as np

from .data import DRAFT_ORDER
from .draft import OPEN_ROLES, SECOND_BANS, SUITS, DraftModel, Scores

INSIST = 3.0  # a planned champion that is still free gets taken at the first chance 95% of the time
BLOCK = 1000  # runs drafted together. Fewer give threads too little to do between steps, more no longer fit the cache
KEEP = 150_000_000  # bytes of luck kept for the next simulation. 1,000 best-of-5 series take 62 million
CLEAR = 3.0  # a difference between two simulations counts from this many standard errors
LEAST = 0.02  # and from this size

ACTIONS = ("pick", "ban")
PERMS = np.array(list(permutations(range(5))))  # PERMS[k][role] = which of the five picks plays that role
# (pick x role, permutation) 1 where that pick plays that role
SEATS = (PERMS[:, :, None] == np.arange(5)).transpose(2, 1, 0).reshape(25, len(PERMS)).astype(np.float32)
# The sets of open roles that are possible after 0 to 5 picks, and the place of each set in its list.
AFTER = [np.flatnonzero(OPEN_ROLES.sum(1) == 5 - picks) for picks in range(6)]
PLACE = np.array([int(np.flatnonzero(AFTER[5 - int(r.sum())] == number)[0]) for number, r in enumerate(OPEN_ROLES)])


@dataclass
class Lean:
    """How a team's drafting changes, per game of the series: arrays of (games, champions)."""
    pick: np.ndarray  # log-odds added to each champion
    ban: np.ndarray
    # Champions in the plan. 1 and 2: we want them, those with a 1 first. 3 and up: a list, of which we want the first ones
    # still free, until we have as many champions with a 2 or more as we want in that game. 0: not in the plan.
    plan_pick: np.ndarray | None = None
    plan_ban: np.ndarray | None = None
    most: np.ndarray | None = None  # (games, 2) how many that is among our picks and our bans. None: one of each


@dataclass
class Runs:
    """Simulated series. Champions are indices into model.champions; the first axis is the team (0 us, 1 them)."""
    played: np.ndarray     # (2, games, runs, 5) the champion each role played
    bans: np.ndarray       # (2, games, runs, 5)
    locked: np.ndarray     # (games, runs, champions) locked before the game started
    we_picked_first: np.ndarray  # (games, runs)


def simulate(model: DraftModel, us: str, them: str, games: int = 5, runs: int = 400, seed: int = 0,
             lean: Lean | None = None, gone: set[str] | None = None, first: str | None = None,
             past_bans: dict[str, dict[str, float]] | None = None, drafted: Sequence[str] = (),
             their_lean: Lean | None = None) -> Runs:
    """Simulate `games` more games.

    `lean` changes how we draft and `their_lean` how they do. Without one, a team drafts the way it usually does. `gone`
    are champions already used, `past_bans` what both teams banned in the games so far (see ban_memory), and `first` fixes
    who picks first in the next game ("us"/"them"). `drafted` is what has been banned and picked in the next game so far,
    in draft order, with "" for a missed ban: every run then goes on from there. It needs `first`.
    """
    if drafted and not first:
        raise ValueError("A draft that has started needs to know who picks first")
    # Without `first`, half the runs start with us and half with them. Both halves meet the same luck, which saves memory.
    halves = [(runs, first == "us")] if first else [(runs - runs // 2, True), (runs // 2, False)]
    series = _Series(model, (us, them), games, (lean, their_lean), gone or set(), past_bans or {}, drafted)
    parts = [series.play(_luck(seed, start // BLOCK, games, min(BLOCK, n - start), series.n), we_first)
             for n, we_first in halves for start in range(0, n, BLOCK)]
    return Runs(*(np.concatenate([getattr(p, name) for p in parts], axis=axis) for name, axis in
                  (("played", 2), ("bans", 2), ("locked", 1), ("we_picked_first", 1))))


# ---- luck -----------------------------------------------------------------------------------------
_KEPT: OrderedDict[tuple[int, ...], np.ndarray] = OrderedDict()
_DRAWING = Lock()


def _luck(seed: int, block: int, games: int, runs: int, champions: int) -> np.ndarray:
    """(games, 20, runs, champions) luck, kept for the next simulation with the same seed."""
    key, size = (seed, block, games, runs, champions), 4 * games * len(DRAFT_ORDER) * runs * champions
    with _DRAWING:  # one thread draws, the others wait for the result
        if key not in _KEPT:
            while _KEPT and size + sum(luck.nbytes for luck in _KEPT.values()) > KEEP:
                _KEPT.popitem(last=False)  # the one that was used longest ago
            _KEPT[key] = _draw(*key)
        _KEPT.move_to_end(key)
        return _KEPT[key]


def _draw(seed: int, block: int, games: int, runs: int, champions: int) -> np.ndarray:
    # Every step has its own stream and fills up run by run, so fewer runs are simply the first of the same runs.
    out = np.empty((games, len(DRAFT_ORDER), runs, champions), np.float32)
    for game, step in np.ndindex(out.shape[:2]):
        stream = np.random.Generator(np.random.SFC64([seed, block, game, step]))
        stream.standard_exponential(dtype=np.float32, out=out[game, step])
    out += 1e-10  # single precision can draw an exact zero
    return np.reciprocal(out, out=out)


# ---- drafts ---------------------------------------------------------------------------------------
def _odds(z: np.ndarray) -> np.ndarray:
    """Log-odds as weights of at most 1, in single precision."""
    return np.exp(z - z.max(-1, keepdims=True)).astype(np.float32)


class _Series:
    """What every run of one simulation looks up. Preparing it takes a few milliseconds."""

    def __init__(self, model: DraftModel, teams: tuple[str, str], games: int, leans: tuple[Lean | None, Lean | None],
                 gone: set[str], past_bans: dict[str, dict[str, float]], drafted: Sequence[str] = ()):
        # A missed ban counts as a ban of the champion teams use least, which changes nothing.
        self.drafted = [model.cidx[c] if c else int(model.presence_long.argmin()) for c in drafted]
        self.model, self.games, self.n, self.leans = model, games, len(model.champions), leans
        self.there = 1 - np.isin(model.champions, list(gone)).astype(np.float32)  # (n,) 0 for champions that are gone
        self.past = np.array([[past_bans.get(t, {}).get(c, 0.0) for c in model.champions] for t in teams])  # see ban_memory
        self.fit = [(np.log(model.role_dist + 0.01) + 0.5 * model.comfort(t)).T.astype(np.float32) for t in teams]
        self.fits = OPEN_ROLES @ model.role_dist > SUITS  # (32, n) does the champion fit one of the open roles?
        scores = [[model.scores(a, teams[t], teams[1 - t]) for a in ACTIONS] for t in (0, 1)]
        self.tables = [self._tables(dict(zip(ACTIONS, scores[t]))) for t in (0, 1)]
        # Log-odds for a champion that team s banned in the last game, when team t acts: [t, action, s].
        self.ban_weight = np.array([[(x.own_ban, x.their_ban)[::1 if t == 0 else -1] for x in scores[t]] for t in (0, 1)])
        # What a team's lean multiplies the weights with: (action, game, n)
        self.bonus = [np.exp(np.clip([x.pick, x.ban], -40, 40)).astype(np.float32) if x else None for x in leans]

    def _tables(self, scores: dict[str, Scores]) -> list[np.ndarray]:
        """For each step, when this team acts: all champions' weights for every set of open roles the two teams can have."""
        parts = {a: [_odds(z) for z in (s.own_roles, s.their_roles, s.moment, s.moment + s.opening)]
                 for a, s in scores.items()}
        made, out = {"first": 0, "second": 0}, []
        for step, (action, who) in enumerate(DRAFT_ORDER):
            own, theirs = made[who], made["second" if who == "first" else "first"]
            own_roles, their_roles, moment, opening = parts[action]
            table = own_roles[AFTER[own]][:, None] * their_roles[int(step >= SECOND_BANS), AFTER[theirs]]
            out.append((table * (moment if own else opening)[step]).reshape(-1, self.n))
            made[who] += action == "pick"
        return out

    def play(self, luck: np.ndarray, we_first: bool) -> Runs:
        """Draft all games of the series, all runs side by side."""
        runs, row = luck.shape[2], np.arange(luck.shape[2])
        rows, weight = row[:, None], np.empty((runs, self.n), np.float32)
        picks, bans = np.zeros((2, 2, self.games, runs, 5), int)
        locked, leads = np.zeros((self.games, runs, self.n), bool), np.zeros((self.games, runs), bool)
        unpicked = np.tile(self.there, (runs, 1))  # (run, champion) 0 once it has been picked in this series, else 1
        # What the bans of earlier games are worth: (team, action, run, champion).
        memory = np.exp(self.ban_weight @ self.past).astype(np.float32)[:, :, None].repeat(runs, axis=2)
        banned = (self.past > 0)[:, None].repeat(runs, axis=1)  # (team, run, champion) banned by that team so far
        last = [np.tile(np.flatnonzero(x == 1), (runs, 1)) for x in self.past]  # its bans in the last game
        for g in range(self.games):
            remembers = g > 0 or self.past.any()
            first = 0 if we_first == (g % 2 == 0) else 1
            locked[g], leads[g] = unpicked == 0, first == 0
            free = unpicked.copy()  # 0 once it has been picked or banned in this game
            place = [np.zeros(runs, int), np.zeros(runs, int)]  # which roles each team has open, as a place in AFTER
            made, seated = {"pick": [0, 0], "ban": [0, 0]}, ([], [])
            for step, (action, who) in enumerate(DRAFT_ORDER):
                t = first if who == "first" else 1 - first
                table, a, k = self.tables[t][step], ACTIONS.index(action), made[action][t]
                lean, bonus = self.leans[t], self.bonus[t]
                if bonus is not None:
                    table = table * bonus[a, g]
                table.take(place[t] * len(AFTER[made["pick"][1 - t]]) + place[1 - t], axis=0, out=weight, mode="clip")
                weight *= free
                if remembers:
                    weight *= memory[t, a]
                if lean:
                    self._insist(weight, lean, action, g, AFTER[made["pick"][t]][place[t]], (picks if action == "pick" else bans)[t, g, :, :k])
                weight *= luck[g, step]
                choice = weight.view(np.int32).argmax(1)  # the same order when read as whole numbers, and faster
                if g == 0 and step < len(self.drafted):
                    choice = np.full(runs, self.drafted[step])
                free[row, choice] = 0
                (picks if action == "pick" else bans)[t, g, :, k] = choice
                made[action][t] += 1
                if action == "pick":
                    place[t] = PLACE[self.model.seat(seated[t], choice)]
            if g + 1 == self.games:
                break
            for s in (0, 1):
                unpicked[rows, picks[s, g]] = 0
                before, now = rows * self.n + last[s], rows * self.n + bans[s, g]  # places in a flat (run, champion) array
                again = banned[s].take(now)
                for worth, full in zip(memory.reshape(4, -1), np.exp(self.ban_weight[:, :, s]).astype(np.float32).ravel()):
                    worth[before] *= full ** -0.5  # they were banned in the last game, and now that's one game longer ago
                    worth[now] *= np.where(again, full ** 0.5, full)
                banned[s, rows, bans[s, g]], last[s] = True, bans[s, g]
        return Runs(np.stack([_seat(self.fit[t], picks[t]) for t in (0, 1)]), bans, locked, leads)

    def _insist(self, weight: np.ndarray, lean: Lean, action: str, game: int, open_: np.ndarray, chosen: np.ndarray) -> None:
        """Put planned champions ahead of everything else together, however unpopular they are.

        `chosen` is what the team has picked or banned in this game so far: (runs, k).
        """
        plan = getattr(lean, f"plan_{action}")
        champions = np.flatnonzero(plan[game]) if plan is not None else []
        if len(champions):
            now = weight[:, champions]
            can = now > 0 if action == "ban" else (now > 0) & self.fits[open_][:, champions]
            place = plan[game].astype(int)
            most = 1 if lean.most is None else lean.most[game, ACTIONS.index(action)]
            can &= (place[champions] < 3) | ((place[chosen] > 1).sum(1, keepdims=True) < most)
            turn = np.where(can, place[champions], self.n + 3)
            can &= turn == turn.min(1, keepdims=True)
            weight[:, champions] = np.where(can, np.maximum(now, weight.sum(1, keepdims=True) * np.exp(INSIST)), now)


def _seat(fit: np.ndarray, picks: np.ndarray) -> np.ndarray:
    """Who plays what: (..., 5) picks in draft order -> (..., 5) by role, the assignment with the best total `fit` (n, 5)."""
    best = PERMS[(fit[picks].reshape(-1, 25) @ SEATS).argmax(1)].reshape(picks.shape)
    return np.take_along_axis(picks, best, axis=-1)


# ---- what came out ----------------------------------------------------------------------------------
def off_comfort(model: DraftModel, team: str, played: np.ndarray) -> np.ndarray:
    """(games, runs, 5) True where the player in that role is on a champion outside their comfort pool."""
    comfort = model.comfort(team)
    return np.stack([~comfort[r][played[..., r]] for r in range(5)], axis=-1)


def clear(difference: np.ndarray) -> bool:
    """Is the average difference between two paired simulations positive, big enough to matter and not just noise?"""
    mean = difference.mean()
    return bool(mean >= LEAST and mean >= CLEAR * difference.std() / np.sqrt(len(difference)))


def share(x: float | np.ndarray) -> float:
    """The average of these, to a tenth of a percentage point."""
    return round(float(np.mean(x)), 3)


def comfort_left(model: DraftModel, team: str, locked: np.ndarray) -> np.ndarray:
    """(games, runs, 5) comfort champions each player still has when the game starts."""
    return np.einsum("gnc,rc->gnr", ~locked, model.comfort(team).astype(int))
