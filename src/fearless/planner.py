"""Series planner: whose champion pool can we run dry, and what does it cost us?

For one matchup it simulates the rest of the series as both teams would normally draft, then again for every opposing
player we could target. Targeting a player means three things, because in Fearless only picks carry over to later games:

* in each game we take one champion from that player's comfort pool that one of ours is comfortable on too, starting with
  those they would fall back on late in the series, and if it is gone the next one (see `take_order`);
* our other picks lean towards their pool;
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
from .draft import COMFORT_GAMES, DraftModel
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
    lean = Lean(np.zeros(shape), np.zeros(shape), np.zeros(shape, int), np.zeros(shape, int))
    if role:
        pool = model.comfort(them)[ROLES.index(role)] * STRENGTH[strength]
        lean.pick[:] += pool
        lean.ban[[g >= late_games(best_of)[0] for g in games]] += pool
    for g, want in (wants or {}).items():
        if g in games:
            at, known = games.index(g), {kind: [model.cidx[c] for c in champions if c in model.cidx] for kind, champions in want.items()}
            lean.plan_ban[at, known.get("ban", [])] = lean.plan_pick[at, known.get("pick", [])] = 1
            lean.plan_pick[at, known.get("theirs", [])] = 2
            lean.plan_pick[at, known.get("else", [])] = 3 + np.arange(len(known.get("else", [])))
            lean.ban[at, known.get("pick", []) + known.get("theirs", [])] = -40  # we don't ban what we mean to pick
    return lean if any(x.any() for x in (lean.pick, lean.ban, lean.plan_pick, lean.plan_ban)) else None


def who_plays(model: DraftModel, team: str, i: int) -> dict:
    """Who of this team would play champion `i`, with how many stage games, and is it a comfort champion of theirs?

    `can` is None if we don't know what that player plays, and False if we do and it isn't this.
    """
    view = model.view(team)
    r = int((model.role_dist[:, i] * (0.2 + (view.games[:, i] >= COMFORT_GAMES) + view.share[:, i])).argmax())
    player = model.lineup.get(team, {}).get(ROLES[r]) or ""
    entry = model.player_pool.get(player, {}).get(model.champions[i])
    return {"player": model.player_name.get(player), "stage_games": entry.stage_games if entry else 0,
            "can": bool(view.games[r, i]) if view.known[r] else None, "comfort": bool(model.comfort(team)[r, i])}


def take_order(model: DraftModel, us: str, them: str, role: str, normal: Runs, late: list[int], gone: set[str]) -> list[dict]:
    """The target's champions that one of ours can play, best to take first: what they end up on late if we draft normally.

    Champions our own player isn't comfortable on come after the others. In simulated best of 5 series between 23 random pairs
    of teams, going down this list left the target off comfort 11 points more often than leaning in alone, and our own
    players 1 point less often. In random order the target lost 5 points more, and from the other end 1.
    """
    r = ROLES.index(role)
    ends_up = np.bincount(normal.played[1][late][..., r].reshape(-1), minlength=len(model.champions)) / normal.played[1][late][..., r].size
    theirs = [i for i in np.argsort(-ends_up, kind="stable") if model.comfort(them)[r, i] and model.champions[i] not in gone]
    order = [{"champion": model.champions[i], "late": _r(ends_up[i]), **who_plays(model, us, i)} for i in theirs]
    return sorted((x for x in order if x["can"] is not False), key=lambda x: x["can"] is True and not x["comfort"])


def one_per_game(order: list[dict], games: list[int], wants: dict[int, dict[str, list[str]]]) -> dict[int, dict[str, list[str]]]:
    """The coach's own plan, plus one champion of the target for each game, never the same one twice.

    "theirs" is that champion: the one the coach chose for this game, or the next in order. "else" is what we take if it's
    gone: those after it in the order, then those before it, apart from what the coach is saving for another game.
    """
    names = [x["champion"] for x in order]
    planned = {c for g in games for c in wants.get(g, {}).get("pick", [])}
    left, out = [c for c in names if c not in planned], {}
    for g in games:
        pick, ban = (wants.get(g, {}).get(kind, []) for kind in ("pick", "ban"))
        theirs = [c for c in pick if c in names] or [c for c in left if c not in ban][:1]
        left = [c for c in left if c not in theirs]
        at = max((names.index(c) + 1 for c in theirs), default=0)
        out[g] = {"pick": [c for c in pick if c not in names], "theirs": theirs, "ban": ban,
                  "else": [c for c in names[at:] + names[:at] if c not in {*theirs, *ban, *planned}]}
    return out


def _r(x, digits: int = 3):
    return np.round(np.asarray(x, dtype=float), digits).tolist()


def _board(model: DraftModel, us: str, them: str, sim: Runs, late: list[int], target: str | None, plan: list[dict[str, list[str]]]) -> dict:
    """Averages over the simulated series, in the shape the app draws. `plan` is what we mean to do, per game."""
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
    pool = model.comfort(them)[ROLES.index(target)] if target else np.zeros(len(model.champions), bool)
    out["take"], out["ban"], taken = [], [], set()
    for g, want in enumerate(plan):
        out["take"].append([[c, _r(1 - gone[g, model.cidx[c]], 2)] for c in want.get("theirs", [])])  # how often it's still there
        taken |= {*want.get("pick", []), *want.get("theirs", [])}
        aimed = bool(target) and g in late  # earlier bans go at that game's threats, as usual
        out["ban"].append([x for x in _top(model, sim.bans[0, g].reshape(-1), 40, runs)
                           if x[0] not in taken and (pool[model.cidx[x[0]]] or not aimed)][:3])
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
    known, wants = model.view(them).known, wants or {}

    def play(role: str | None, strength: str, plan: dict[int, dict[str, list[str]]]) -> Runs:
        lean = make_lean(model, them, games, best_of, role, strength, plan)
        return simulate(model, us, them, len(games), runs, seed=11, lean=lean, gone=gone, first=first, past_bans=past_bans)

    def draw(sim: Runs, role: str | None, plan: dict[int, dict[str, list[str]]]) -> dict:
        return _board(model, us, them, sim, late, role, [plan.get(g, {}) for g in games])

    usual = play(None, "lean", wants)
    orders = {role: take_order(model, us, them, role, usual, late, gone or set()) for r, role in enumerate(ROLES) if known[r]}
    plans = {role: one_per_game(order, games, wants) for role, order in orders.items()}
    options = [(role, s) for role in orders for s in STRENGTH]
    boards = {"none": draw(usual, None, wants)}
    for (role, s), board in zip(options, side_by_side(lambda o: draw(play(*o, plans[o[0]]), o[0], plans[o[0]]), options)):
        boards[f"{role}:{s}"] = board
    normal = boards["none"]
    targets = []
    for r, role in enumerate(ROLES):
        if not known[r]:
            continue
        rows = {s: boards[f"{role}:{s}"] for s in STRENGTH}
        targets.append({"role": role, "order": orders[role], "normal": normal["late_them"][r],
                        **{s: b["late_them"][r] for s, b in rows.items()},
                        "cost": {s: round((b["all_us"] or 0) - (normal["all_us"] or 0), 3) for s, b in rows.items()}})
    # Best target first: who does our drafting change most? Between similar gains, the more exposed player.
    targets.sort(key=lambda t: -(t["lean"] - t["normal"] + 0.1 * t["lean"]))
    return {"games": [g + 1 for g in games], "late": [games[i] + 1 for i in late], "runs": runs, "best_of": best_of,
            "teams": [{"id": t, "name": model.team_name(t), "players": players(model, t)} for t in (us, them)],
            "targets": targets, "boards": boards, "first_pick": None if first else _first_pick(model, usual)}
