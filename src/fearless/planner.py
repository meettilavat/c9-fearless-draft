"""Series planner: whose champion pool can we run dry, and what does it cost us?

For one matchup it simulates the rest of the series as both teams would normally draft, then again for every opposing
player we could target. Targeting a player is a plan that people can follow, because the simulation does just what it says:

* in each game we take one champion from that player's comfort pool that one of ours is comfortable on too. We start with
  those the target would fall back on late in the series, and if one is gone we take the next (see `theirs`);
* from game 3 on (game 2 in a best of 3) we also ban one of their champions per game, or three if we go all in. The pool is
  thin enough by then. Earlier bans at them did less in the simulations: a banned champion is back in the next game, while
  a picked one is gone;
* everything else we draft as usual.

The result is a board per option: per game and role, how many comfort champions are left, how likely each player is to
be forced off them, and the champions they most likely end up on.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .config import ROLES
from .draft import COMFORT_GAMES, DraftModel
from .simulate import Lean, Runs, clear, off_comfort, simulate

Wants = dict[int, dict]  # what we want in each game: {"pick": [...], "ban": [...]}, and more in one_per_game()
STRENGTH = {"lean": 1, "commit": 3}  # how many of our bans go at the target in each late game
RUNS = 2000  # simulated series per option. The sampling error of a percentage is then about one point
PRICE = 0.045  # what a plan costs one of our players is worth saying from this share of the games on. Nobody drops a plan for less


def late_games(best_of: int) -> list[int]:
    """The game numbers (from 0) where Fearless bites: 3 to 5 in a best of 5, 2 and 3 in a best of 3."""
    return {5: [2, 3, 4], 3: [1, 2]}.get(best_of, [0])


def games_left(best_of: int, played: int) -> tuple[list[int], list[int]]:
    """The games still to play (numbers from 0), and which of those are the late ones."""
    games = list(range(played, best_of))
    return games, [i for i, g in enumerate(games) if g in late_games(best_of)] or [len(games) - 1]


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


def theirs(model: DraftModel, us: str, them: str, role: str, usual: Runs, late: list[int], gone: set[str]) -> list[dict]:
    """The target's comfort champions, first those they end up on most late in the series if we draft as usual (`usual`)."""
    r = ROLES.index(role)
    ends_up = np.bincount(usual.played[1][late][..., r].reshape(-1), minlength=len(model.champions)) / usual.played[1][late][..., r].size
    return [{"champion": model.champions[i], "late": _r(ends_up[i]), **who_plays(model, us, i)}
            for i in np.argsort(-ends_up, kind="stable") if model.comfort(them)[r, i] and model.champions[i] not in gone]


def take_order(pool: list[dict]) -> list[dict]:
    """Of the target's champions those one of ours can play, best to take first. Any our player isn't comfortable on come last.

    The order matters. `parts.py` plays best of 5 series between 23 random pairs of teams. Going down this list, with one ban
    per late game, puts the target off comfort 25 points more often than drafting as usual (28 on the licensed matches). With
    the same champions in random order it's 17 points, and from the other end 12. Our own players come out 2 points better.
    """
    return sorted((x for x in pool if x["can"] is not False), key=lambda x: x["can"] is True and not x["comfort"])


def given(model: DraftModel, us: str, wants: Wants, gone: set[str]) -> dict[str, str | None]:
    """Which of our players gets each champion the coach wants."""
    return {c: who_plays(model, us, model.cidx[c])["player"] for want in wants.values() for c in want.get("pick", [])
            if c in model.cidx and c not in gone}


def one_per_game(pool: list[dict], games: list[int], best_of: int, strength: str = "lean", wants: Wants | None = None,
                 whose: Mapping[str, str | None] | None = None) -> Wants:
    """The plan against one player around what the coach already wants: a pick of theirs in every game, and bans late.

    "theirs" is the pick: the coach's own for this game, or the next in order, none twice. "else" is what we take if it's
    gone: those after it in the order, then those before it, apart from what the coach is saving for another game. "deny"
    is what we ban, the first ones of it that are still there. `whose` says which of our players gets each champion the
    coach wants (see `given`): in that game we don't count on them for another one.
    """
    ours, wants, whose = {x["champion"]: x.get("player") for x in take_order(pool)}, wants or {}, whose or {}
    names, planned = list(ours), {c for g in games for c in wants.get(g, {}).get("pick", [])}
    left, out = [c for c in names if c not in planned], {}
    for g in games:
        pick, ban = (wants.get(g, {}).get(kind, []) for kind in ("pick", "ban"))
        busy = {whose[c] for c in pick if c in whose and c not in ours}
        take = [c for c in pick if c in ours] or [c for c in left if c not in ban and ours[c] not in busy][:1]
        left = [c for c in left if c not in take]
        at = max((names.index(c) + 1 for c in take), default=0)
        out[g] = {"pick": [c for c in pick if c not in ours], "theirs": take, "ban": ban,
                  "else": [c for c in names[at:] + names[:at] if c not in {*take, *ban, *planned} and ours[c] not in busy],
                  "deny": [x["champion"] for x in pool if x["champion"] not in {*take, *pick}] if g >= late_games(best_of)[0] else [],
                  "bans": STRENGTH[strength]}
    return out


def make_lean(model: DraftModel, games: list[int], plan: Wants) -> Lean | None:
    """A plan the way the simulator takes it. `games` are the game numbers still to play."""
    shape = (len(games), len(model.champions))
    lean = Lean(np.zeros(shape), np.zeros(shape), np.zeros(shape, int), np.zeros(shape, int), np.ones((len(games), 2), int))
    for at, want in ((games.index(g), want) for g, want in plan.items() if g in games):
        pick, ban, take, other, deny = ([model.cidx[c] for c in want.get(kind, []) if c in model.cidx]
                                        for kind in ("pick", "ban", "theirs", "else", "deny"))
        for places, wanted, listed in ((lean.plan_pick[at], pick, other), (lean.plan_ban[at], ban, deny)):
            places[listed] = 3 + np.arange(len(listed))
            places[wanted] = 1
        lean.plan_pick[at, take] = 2
        lean.ban[at, pick + take] = -40  # we don't ban what we mean to pick
        lean.most[at, 1] = want.get("bans", 0)
    return lean if lean.plan_pick.any() or lean.plan_ban.any() else None


def _r(x, digits: int = 3):
    return np.round(np.asarray(x, dtype=float), digits).tolist()


def _board(model: DraftModel, us: str, them: str, sim: Runs, late: list[int], plan: list[dict]) -> dict:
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
    took = np.stack([pool[sim.played[0]].sum(-1).mean(-1) for pool in model.comfort(them)], axis=1)
    out = {"off": [_r(x) for x in off], "left": [_r(x, 1) for x in left], "likely": likely, "gone_by": gone_by,
           "took": _r(took, 2),  # (game, role) how many comfort champions of that opponent we pick
           "late_them": _r(off[1][late].mean(0)),
           "late_us": round(float(off[0][late][:, known_us].mean()), 3) if known_us.any() else None,
           "all_us": round(float(off[0][:, known_us].mean()), 3) if known_us.any() else None}
    out["take"], out["ban"], taken = [], [], set()
    for g, want in enumerate(plan):
        out["take"].append([[c, _r(1 - gone[g, model.cidx[c]], 2)] for c in want.get("theirs", [])])  # how often it's still there
        taken |= {*want.get("pick", []), *want.get("theirs", [])}
        bans = [x for x in _top(model, sim.bans[0, g].reshape(-1), 40, runs) if x[0] not in taken]
        aimed = [x for x in bans if x[0] in want.get("deny", [])][:want.get("bans")]
        out["ban"].append([*aimed, *(x for x in bans if x not in aimed)][:3])  # at the target first, then as usual
    out["next"] = [c for c in plan[-1].get("else", []) if c not in taken][:3]  # what follows in the target's list after all that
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


def _price(normal: np.ndarray, now: np.ndarray, games: list[int], late: list[int]) -> dict | None:
    """Who of ours pays most for a plan: how much more often they are off comfort, and in which games most of all.

    Both arrays say who of our five is off comfort: (games, runs, 5). An average over the five would hide the price, because
    the others usually gain more than that. None if it's little or could be noise.
    """
    more = now.astype(np.float32) - normal
    r = int(more.mean((0, 1)).argmax())
    if more[..., r].mean() < PRICE or not clear(more[..., r].mean(0)):
        return None
    early = late[0] > 0 and clear(more[:late[0], :, r].mean(0) - more[late, :, r].mean(0))
    return {"role": ROLES[r], "more": round(float(more[..., r].mean()), 3), "most_in": [g + 1 for g in games[:late[0]]] if early else []}


def players(model: DraftModel, team: str) -> list[dict]:
    known = model.view(team).known
    out = []
    for r, p in enumerate(model.pools(team, set())):
        swap = bool(p["player_id"]) and model.role_swap(p["player_id"], p["role"])
        out.append({**p, "known": bool(known[r]), "stage_games": sum(e.stage_games for e in model.pool(p["player_id"])),
                    "role_swap": swap, "edited": p["player_id"] in model.edited})
    return out


def side_by_side(work: Callable, jobs: list) -> list:
    """Do all jobs, three at a time, or one after the other where threads can't start (the demo that runs in the browser)."""
    try:
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(work, jobs))
    except RuntimeError:
        return [work(job) for job in jobs]


def plan(model: DraftModel, us: str, them: str, best_of: int = 5, games_played: int = 0, gone: set[str] | None = None,
         wants: Wants | None = None, first: str | None = None, runs: int | None = None,
         past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """Boards for drafting normally and for targeting each opposing player whose pool we know.

    All options are simulated with the same luck, so the differences between them are clearer than each number alone.
    """
    runs, wants, gone = runs or RUNS, wants or {}, gone or set()
    games, late = games_left(best_of, games_played)
    known = model.view(them).known

    def play(plan: Wants) -> tuple[Runs, dict]:
        sim = simulate(model, us, them, len(games), runs, seed=11, lean=make_lean(model, games, plan), gone=gone, first=first, past_bans=past_bans)
        return sim, _board(model, us, them, sim, late, [plan.get(g, {}) for g in games])

    usual, normal = play(wants)
    before, whose = off_comfort(model, us, usual.played[0]), given(model, us, wants, gone)
    pools = {role: theirs(model, us, them, role, usual, late, gone) for r, role in enumerate(ROLES) if known[r]}

    def go_after(option: tuple[str, str]) -> tuple[dict, dict | None]:
        role, strength = option
        sim, board = play(one_per_game(pools[role], games, best_of, strength, wants, whose))
        return board, _price(before, off_comfort(model, us, sim.played[0]), games, late)
    options = [(role, strength) for role in pools for strength in STRENGTH]
    played = dict(zip(options, side_by_side(go_after, options)))
    boards = {"none": normal, **{f"{role}:{strength}": board for (role, strength), (board, _) in played.items()}}
    targets = []
    for r, role in enumerate(ROLES):
        if not known[r]:
            continue
        rows = {s: boards[f"{role}:{s}"] for s in STRENGTH}
        targets.append({"role": role, "order": take_order(pools[role]), "normal": normal["late_them"][r],
                        **{s: b["late_them"][r] for s, b in rows.items()},
                        "cost": {s: played[role, s][1] for s in STRENGTH}})
    # Best target first: who does our drafting change most? Between similar gains, the more exposed player.
    targets.sort(key=lambda t: -(t["lean"] - t["normal"] + 0.1 * t["lean"]))
    return {"games": [g + 1 for g in games], "late": [games[i] + 1 for i in late], "runs": runs, "best_of": best_of, "bans": STRENGTH,
            "teams": [{"id": t, "name": model.team_name(t), "players": players(model, t)} for t in (us, them)],
            "targets": targets, "boards": boards, "first_pick": None if first else _first_pick(model, usual)}
