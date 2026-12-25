"""What does the plan do, and which part of it does the work? The same series, simulated with parts of the plan left out or changed.

The plan (see `planner.py`) takes one of the target's champions per game, going down a list, and aims bans at them late in the
series. Here the two best targets of many random matchups get the plan, only its picks, only its bans, the same list in
random order and from the other end, and the bans from game 1 on. All with the same luck, so the differences are
clearer than each number alone. `fearless-evidence` runs this and stores the averages.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from . import planner
from .config import ROLES
from .draft import DraftModel
from .simulate import off_comfort, simulate

PAIRS = 24   # random matchups
RUNS = 1000  # simulated series per target and variant
_model: DraftModel | None = None  # each worker's own copy


def variants(pool: list[dict], games: list[int], best_of: int) -> dict[str, planner.Wants]:
    """The plan and what we compare it with. `pool` is the target's, in the order of the plan."""
    def plan(strength: str = "lean", order: list[dict] | None = None, picks: bool = True, bans_from: int | None = None) -> planner.Wants:
        out = planner.one_per_game(order or pool, games, best_of, strength)
        for g, want in out.items():
            if not picks:
                want |= {"theirs": [], "else": []}
            if bans_from is not None:
                want["deny"] = [x["champion"] for x in pool if x["champion"] not in want["theirs"]] if g >= bans_from else []
        return out
    mixed = [pool[i] for i in np.random.default_rng(1).permutation(len(pool))]
    return {"usual": {}, "bans": plan(picks=False), "picks": plan(bans_from=best_of), "lean": plan(), "random": plan(order=mixed),
            "reversed": plan(order=pool[::-1]), "commit": plan("commit"), "early": plan(bans_from=0), "commit_early": plan("commit", bans_from=0)}


def one_matchup(job: tuple[str, str, int]) -> list[dict[str, list[float]]]:
    """For the two best targets: how often they and our own players are off comfort late, with each variant."""
    us, them, best_of = job
    m, games, late = _model, list(range(best_of)), planner.late_games(best_of)
    usual, out = simulate(m, us, them, best_of, RUNS, seed=11), []
    for target in planner.plan(m, us, them, best_of, runs=RUNS // 4)["targets"][:2]:
        r = ROLES.index(target["role"])
        pool = planner.theirs(m, us, them, target["role"], usual, late, set())
        row = {}
        for name, plan in variants(pool, games, best_of).items():
            sim = simulate(m, us, them, best_of, RUNS, seed=33, lean=planner.make_lean(m, games, plan))
            ours, theirs = (off_comfort(m, t, sim.played[i])[late].mean((0, 1)) for i, t in enumerate((us, them)))
            row[name] = [float(theirs[r]), float(ours.mean())]
        out.append(row)
    return out


def _start(model: DraftModel) -> None:
    global _model
    _model = model


def measure(model: DraftModel, best_of: int = 5, pairs: int = PAIRS, workers: int = 4) -> dict:
    """Averages over the targets. `points` is the difference to drafting as usual, `error` its standard error."""
    known = [t for t in model.lineup if model.view(t).known.all()]
    rng = np.random.default_rng(5)
    jobs = list(dict.fromkeys((*map(str, rng.choice(known, 2, replace=False)), best_of) for _ in range(pairs)))
    if workers > 1:
        with ProcessPoolExecutor(workers, initializer=_start, initargs=(model,)) as pool:
            rows = [row for part in pool.map(one_matchup, jobs) for row in part]
    else:
        _start(model)
        rows = [row for job in jobs for row in one_matchup(job)]
    out: dict = {"best_of": best_of, "matchups": len(jobs), "targets": len(rows), "runs": RUNS}
    usual = np.array([row["usual"] for row in rows])
    for name in rows[0]:
        now = np.array([row[name] for row in rows])
        points, errors = (now - usual).mean(0) * 100, (now - usual).std(0, ddof=1) / len(rows) ** 0.5 * 100
        out[name] = {"target": round(float(now[:, 0].mean()), 3), "points": round(float(points[0]), 1), "error": round(float(errors[0]), 1),
                     "ours": round(float(points[1]), 1), "ours_error": round(float(errors[1]), 1)}
    return out
