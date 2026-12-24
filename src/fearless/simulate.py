"""Play out whole Fearless series many times with the draft model choosing for both teams.

Each run drafts every game in order: bans and picks are sampled from the model's probabilities, picked champions are
locked for both teams for the rest of the series, and so every later game starts from what is left. Half the runs give
us first pick in the next game and half give it to them, then first pick alternates.

The simulator predicts how teams spend their champion pools. It does not predict who wins: in our data, draft
facts added almost nothing to a team-strength rating when predicting results (see winners.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

import numpy as np

from .data import DRAFT_ORDER
from .draft import DraftModel

PERMS = np.array(list(permutations(range(5))))  # PERMS[k][role] = which of the five picks plays that role
INSIST = 3.0  # a planned champion that is still free gets taken at the first chance 95% of the time


@dataclass
class Lean:
    """How our drafting should change, per game of the series: arrays of (games, champions)."""
    pick: np.ndarray  # log-odds added to each champion
    ban: np.ndarray
    plan_pick: np.ndarray | None = None  # True for champions the coach has put in the plan
    plan_ban: np.ndarray | None = None


@dataclass
class Runs:
    """Simulated series. Champions are indices into model.champions; the first axis is the team (0 us, 1 them)."""
    played: np.ndarray     # (2, games, runs, 5) the champion each role played
    bans: np.ndarray       # (2, games, runs, 5)
    locked: np.ndarray     # (games, runs, champions) locked before the game started
    we_picked_first: np.ndarray  # (games, runs)


def simulate(model: DraftModel, us: str, them: str, games: int = 5, runs: int = 400, seed: int = 0,
             lean: Lean | None = None, gone: set[str] | None = None, first: str | None = None) -> Runs:
    """Simulate `games` more games. `gone` are champions already used; `first` fixes who picks first ("us"/"them")."""
    halves = [(runs, first == "us")] if first else [(runs - runs // 2, True), (runs // 2, False)]
    parts = [_play(model, (us, them), games, n, np.random.default_rng([seed, i]), lean, gone or set(), we_first)
             for i, (n, we_first) in enumerate(halves)]
    return Runs(*(np.concatenate([getattr(p, name) for p in parts], axis=axis) for name, axis in
                  (("played", 2), ("bans", 2), ("locked", 1), ("we_picked_first", 1))))


def _play(model: DraftModel, teams: tuple[str, str], games: int, runs: int, rng: np.random.Generator,
          lean: Lean | None, gone: set[str], we_first: bool) -> Runs:
    n = len(model.champions)
    views = [model.view(t) for t in teams]
    scorers = {(t, a): model.scorer(a, views[t], views[1 - t]) for t in (0, 1) for a in ("pick", "ban")}
    fit = [np.log(model.role_dist + 0.01) + 0.5 * model.comfort(t) for t in teams]
    locked = np.zeros((runs, n), bool)
    locked[:, [model.cidx[c] for c in gone if c in model.cidx]] = True
    row = np.arange(runs)
    out = Runs(np.zeros((2, games, runs, 5), int), np.zeros((2, games, runs, 5), int),
               np.zeros((games, runs, n), bool), np.zeros((games, runs), bool))
    for g in range(games):
        first = 0 if we_first == (g % 2 == 0) else 1
        out.locked[g], out.we_picked_first[g] = locked, first == 0
        free = ~locked
        picks = [np.zeros((runs, 0), int), np.zeros((runs, 0), int)]
        open_ = [np.ones((runs, 5)), np.ones((runs, 5))]
        n_bans = [0, 0]
        for step, (action, who) in enumerate(DRAFT_ORDER):
            t = first if who == "first" else 1 - first
            z = scorers[t, action](open_[t], open_[1 - t], step, picks[t].shape[1] == 0)
            if lean and t == 0:
                z = z + getattr(lean, action)[g]
                plan = getattr(lean, f"plan_{action}")
                if plan is not None and plan[g].any():
                    fits = open_[t] @ model.role_dist > 0.15 if action == "pick" else True
                    z = _insist(z, free, plan[g] & fits)
            choice = (np.where(free, z, -np.inf) + rng.gumbel(size=(runs, n))).argmax(1)
            free[row, choice] = False
            if action == "pick":
                locked[row, choice] = True
                picks[t] = np.column_stack([picks[t], choice])
                open_[t] = model.open_mask(picks[t])
            else:
                out.bans[t, g, :, n_bans[t]] = choice
                n_bans[t] += 1
        for t in (0, 1):
            score = fit[t][:, picks[t]]                                   # (roles, runs, picks)
            total = sum(score[r][:, PERMS[:, r]] for r in range(5))       # (runs, permutations)
            best = PERMS[total.argmax(1)]                                 # (runs, roles)
            out.played[t, g] = np.take_along_axis(picks[t], best, axis=1)
    return out


def _insist(z: np.ndarray, free: np.ndarray, plan: np.ndarray) -> np.ndarray:
    """Put planned champions ahead of everything else together, however unpopular they are."""
    top = z.max(1, keepdims=True)
    total = np.log((np.exp(z - top) * free).sum(1, keepdims=True)) + top
    return np.where(plan, np.maximum(z, total + INSIST), z)


def off_comfort(model: DraftModel, team: str, played: np.ndarray) -> np.ndarray:
    """(games, runs, 5) True where the player in that role is on a champion outside their comfort pool."""
    comfort = model.comfort(team)
    return np.stack([~comfort[r][played[..., r]] for r in range(5)], axis=-1)


def comfort_left(model: DraftModel, team: str, locked: np.ndarray) -> np.ndarray:
    """(games, runs, 5) comfort champions each player still has when the game starts."""
    return np.einsum("gnc,rc->gnr", ~locked, model.comfort(team).astype(int))
