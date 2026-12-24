"""Series planner: whose champion pool can we run dry, and what does it cost us?

For one matchup it simulates the rest of the series as both teams would normally draft, then again for every opposing
player we could target. Targeting a player means two things, because in Fearless only picks carry over to later games:

* in every game our picks lean towards champions from that player's comfort pool;
* our bans join in only from game 3 (game 2 in a best of 3), when the pool is thin enough for bans to finish the job.
  Aiming bans at them earlier made no difference in the simulations, so early bans stay with that game's threats.

The result is a board per option: per game and role, how many comfort champions are left, how likely each player is to
be forced off them, and the champions they most likely end up on.
"""
from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .config import ROLES
from .draft import DraftModel
from .simulate import Lean, Runs, off_comfort, simulate

STRENGTH = {"lean": 1.0, "commit": 2.0}  # log-odds added to the target's champions
RUNS = 2000  # simulated series per option. The sampling error of a percentage is then about one point


def late_games(best_of: int) -> list[int]:
    """The game numbers (from 0) where Fearless bites: 3 to 5 in a best of 5, 2 and 3 in a best of 3."""
    return {5: [2, 3, 4], 3: [1, 2]}.get(best_of, [0])


def make_lean(model: DraftModel, them: str, games: list[int], best_of: int, role: str | None = None, strength: str = "lean",
              wants: dict[int, dict[str, list[str]]] | None = None) -> Lean | None:
    """`games` are the game numbers still to play. Combines a targeted player with the coach's own plan."""
    shape = (len(games), len(model.champions))
    lean = Lean(np.zeros(shape), np.zeros(shape), np.zeros(shape, bool), np.zeros(shape, bool))
    if role:
        pool = model.comfort(them)[ROLES.index(role)] * STRENGTH[strength]
        lean.pick[:] += pool
        lean.ban[[g >= late_games(best_of)[0] for g in games]] += pool
    for g, want in (wants or {}).items():
        if g in games:
            for kind, planned in (("pick", lean.plan_pick), ("ban", lean.plan_ban)):
                planned[games.index(g), [model.cidx[c] for c in want.get(kind, []) if c in model.cidx]] = True
    return lean if any(x.any() for x in (lean.pick, lean.ban, lean.plan_pick, lean.plan_ban)) else None


def _r(x, digits: int = 3):
    return np.round(np.asarray(x, dtype=float), digits).tolist()


def _board(model: DraftModel, us: str, them: str, sim: Runs, late: list[int], target: str | None) -> dict:
    """Averages over the simulated series, in the shape the app draws."""
    runs, gone = sim.locked.shape[1], sim.locked.mean(1)  # (games, champions) how often it's gone before the game
    off = [off_comfort(model, t, sim.played[i]).mean(1) for i, t in enumerate((us, them))]
    left = [(1 - gone) @ model.comfort(t).T for t in (us, them)]  # comfort champions each player still has
    known_us = model.view(us).known
    likely = []
    for i in (0, 1):
        likely.append([[_top(model, sim.played[i, g, :, r], 3) for r in range(5)] for g in range(sim.played.shape[1])])
    gone_by = [[{model.champions[c]: _r(gone[:, c], 2) for c in np.flatnonzero(pool)} for pool in model.comfort(t)]
               for t in (us, them)]
    out = {"off": [_r(x) for x in off], "left": [_r(x, 1) for x in left], "likely": likely, "gone_by": gone_by,
           "late_them": _r(off[1][late].mean(0)),
           "late_us": round(float(off[0][late][:, known_us].mean()), 3) if known_us.any() else None,
           "all_us": round(float(off[0][:, known_us].mean()), 3) if known_us.any() else None}
    if target:
        pool = model.comfort(them)[ROLES.index(target)]
        out["take"], out["ban"] = [], []
        for g in range(sim.played.shape[1]):
            out["take"].append([x for x in _top(model, sim.played[0, g].reshape(-1), 40, runs) if pool[model.cidx[x[0]]]][:3])
            bans = [x for x in _top(model, sim.bans[0, g].reshape(-1), 40, runs) if pool[model.cidx[x[0]]]]
            out["ban"].append([[c, p, round(1 - float(gone[g, model.cidx[c]]), 2)] for c, p in bans[:3]] if g in late else [])
    return out


def _top(model: DraftModel, champs: np.ndarray, k: int, runs: int | None = None) -> list[list]:
    """[[champion, share of runs], ...] most frequent first."""
    counts = np.bincount(champs, minlength=len(model.champions))
    return [[model.champions[c], round(float(counts[c] / (runs or len(champs))), 3)]
            for c in np.argsort(-counts, kind="stable")[:k] if counts[c]]


def _first_pick(model: DraftModel, sim: Runs) -> dict:
    """Champions we end up with clearly more often in the next game when we pick first, and when we pick second."""
    first = sim.we_picked_first[0]

    def rate(runs: np.ndarray) -> np.ndarray:
        """The share of these runs in which we end up with each champion."""
        return np.bincount(sim.played[0, 0][runs].reshape(-1), minlength=len(model.champions)) / max(1, runs.sum())
    a, b = rate(first), rate(~first)
    gap = a - b
    z = gap / np.sqrt((a * (1 - a) + b * (1 - b)) / (len(first) / 2) + 1e-9)

    def rows(sign: int) -> list[list]:
        order = np.argsort(-sign * gap)[:4]
        return [[model.champions[c], round(float(a[c]), 3), round(float(b[c]), 3)] for c in order if sign * z[c] >= 3]
    return {"gain_first": rows(1), "gain_second": rows(-1)}


def players(model: DraftModel, team: str) -> list[dict]:
    known = model.view(team).known
    out = []
    for r, p in enumerate(model.pools(team, set())):
        swap = bool(p["player_id"]) and model.role_swap(p["player_id"], p["role"])
        out.append({**p, "known": bool(known[r]), "role_swap": swap, "edited": p["player_id"] in model.edited})
    return out


def side_by_side(work: Callable, jobs: list) -> list:
    """Do all jobs, three at a time, or one after the other where threads can't start (the demo that runs in the browser)."""
    try:
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(work, jobs))
    except RuntimeError:
        return [work(job) for job in jobs]


def plan(model: DraftModel, us: str, them: str, best_of: int = 5, games_played: int = 0, gone: set[str] | None = None,
         wants: dict[int, dict[str, list[str]]] | None = None, first: str | None = None, runs: int | None = None,
         past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """Boards for drafting normally and for targeting each opposing player whose pool we know.

    All options are simulated with the same luck, so the differences between them are clearer than each number alone.
    """
    runs = runs or RUNS
    games = list(range(games_played, best_of))
    late = [i for i, g in enumerate(games) if g in late_games(best_of)] or [len(games) - 1]
    known = model.view(them).known
    options = [(None, "lean")] + [(role, s) for r, role in enumerate(ROLES) if known[r] for s in STRENGTH]

    def run(option) -> tuple[dict, dict | None]:
        role, strength = option
        lean = make_lean(model, them, games, best_of, role, strength, wants)
        sim = simulate(model, us, them, len(games), runs, seed=11, lean=lean, gone=gone, first=first, past_bans=past_bans)
        return _board(model, us, them, sim, late, role), None if role or first else _first_pick(model, sim)

    results = side_by_side(run, options)
    boards = {f"{role}:{s}" if role else "none": board for (role, s), (board, _) in zip(options, results)}
    normal = boards["none"]
    targets = []
    for r, role in enumerate(ROLES):
        if not known[r]:
            continue
        rows = {s: boards[f"{role}:{s}"] for s in STRENGTH}
        targets.append({"role": role, "normal": normal["late_them"][r],
                        **{s: b["late_them"][r] for s, b in rows.items()},
                        "cost": {s: round((b["all_us"] or 0) - (normal["all_us"] or 0), 3) for s, b in rows.items()}})
    # Best target first: who does our drafting change most? Between similar gains, the more exposed player.
    targets.sort(key=lambda t: -(t["lean"] - t["normal"] + 0.1 * t["lean"]))
    return {"games": [g + 1 for g in games], "late": [games[i] + 1 for i in late], "runs": runs, "best_of": best_of,
            "teams": [{"id": t, "name": model.team_name(t), "players": players(model, t)} for t in (us, them)],
            "targets": targets, "boards": boards, "first_pick": results[0][1]}
