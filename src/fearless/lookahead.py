"""What does our next step in a draft do to the rest of the series, and what did a finished draft do?

The plan takes one of the target's champions in every game, down a list, and from game 3 on some of our bans go at them too
(see planner.py). While the draft is on, `ahead` puts a number on the next step: how often is the target off comfort late in
the series if we take this champion now, and how often if we take none of theirs in this game? What has been drafted so far
stays, and the rest of the series is played out as planned for each champion, with the same luck. So what differs between
them is mostly the champion.

`review` looks back at a finished draft, in the numbers of the Plan page. `reply` is the other team when it drafts by itself.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from . import planner
from .config import ROLES
from .data import DRAFT_ORDER, draft_order
from .draft import DraftModel, DraftState
from .planner import Wants
from .simulate import Lean, Runs, clear, off_comfort, share, simulate

WORK = 6000    # simulated games behind each figure: 1,200 whole best-of-fives, or the last game 6,000 times
NEVER = -20.0  # log-odds that keep us off a champion

Memory = dict[str, dict[str, float]]  # what both teams banned in the games so far, see ban_memory


def pool(model: DraftModel, us: str, them: str, role: str, best_of: int = 5, games_played: int = 0, gone: set[str] | None = None,
         wants: Wants | None = None, first: str | None = None, past_bans: Memory | None = None) -> list[dict]:
    """The target's champions in the order the plan has them, from the very same simulation. See planner.theirs."""
    games, late = planner.games_left(best_of, games_played)
    lean = planner.make_lean(model, games, wants or {})
    usual = simulate(model, us, them, len(games), planner.RUNS, seed=11, lean=lean, gone=gone, first=first, past_bans=past_bans)
    return planner.theirs(model, us, them, role, usual, late, gone or set())


def ahead(model: DraftModel, us: str, them: str, theirs: list[dict], role: str, drafted: Sequence[str], begins: str, champions: Sequence[str],
          strength: str = "lean", best_of: int = 5, games_played: int = 0, gone: set[str] | None = None, wants: Wants | None = None,
          past_bans: Memory | None = None, rank: bool = False) -> dict:
    """How often is their player in `role` off comfort late if we pick, or ban, one of these champions now?

    `theirs` is that player's `pool`, `drafted` the draft so far, and `begins` says who opened it, "us" or "them". `base` is the
    comparison: none of their champions from here on in this game, and down the list as planned from the next one. An option is
    `clear` if it does more than that and more than the noise, and `same` if it isn't clearly better or worse than the first.

    The options keep the order of `champions`, which is the plan's. That order is from before the draft, so once the champion
    that the plan has for this game is gone, it's worth little. Then `rank` puts the best first, and those that do as well as
    the best stay in the plan's order.

    There is nothing to find out when it isn't our turn, for a champion that suits none of our players who still need one, for
    bans before the late games, which are over by the time it counts, and once a champion was picked that the model has never
    seen. Then `options` is empty and there is no `base`.
    """
    games, late = planner.games_left(best_of, games_played)
    r, now, gone, wants, runs = ROLES.index(role), games[0], gone or set(), wants or {}, WORK // len(games)
    out: dict = {"role": role, "strength": strength, "game": now + 1, "late": [games[i] + 1 for i in late], "runs": runs, "options": []}
    steps = _steps(model, drafted)
    action, who = DRAFT_ORDER[len(steps)] if steps is not None and len(steps) < len(DRAFT_ORDER) else ("", "")
    if not action or (who == "first") != (begins == "us") or (action == "ban" and 0 not in late):
        return out

    state, own = _state(us, them, steps, begins, gone, past_bans, now), wants.get(now, {})
    suits = model.could_play(us, state.picks("blue")).any(0) if action == "pick" else np.ones(len(model.champions), bool)
    tried = [c for c in dict.fromkeys(champions) if c in model.cidx and c not in state.unavailable() and suits[model.cidx[c]]]
    if not tried:
        return out
    comfort = np.flatnonzero(model.comfort(them)[r])
    aimed = {model.champions[i] for i in comfort}
    others = {kind: [c for c in own.get(kind, []) if c not in aimed] for kind in ("pick", "ban")}  # what else the coach wants now
    have, whose = [c for c in state.picks("blue") if c in aimed], planner.given(model, us, wants, gone)

    def play(champion: str | None) -> np.ndarray:
        """How much of the late games the target is off comfort after this step, per simulated series."""
        taken = [*have, champion] if champion and action == "pick" else have
        ours = {**wants, now: {**own, "pick": [*others["pick"], *taken]}} if taken else wants  # as if the coach had planned it
        plan = planner.one_per_game(theirs, games, best_of, strength, ours, whose)
        if not champion:
            none = {"pick": others["pick"], "theirs": [], "else": [], "deny": [x["champion"] for x in theirs] if 0 in late else []}
            this = {**plan[now], **(none if action == "pick" else {"ban": others["ban"], "deny": []})}
            plan = {**planner.one_per_game(theirs, games[1:], best_of, strength, wants, whose), now: this}
        lean = planner.make_lean(model, games, plan) or Lean(*np.zeros((2, len(games), len(model.champions))))
        if not champion:
            getattr(lean, action)[0, comfort] = NEVER
        sim = simulate(model, us, them, len(games), runs, seed=3, lean=lean, gone=gone, first=begins, past_bans=past_bans,
                       drafted=[*steps, *([champion] if champion else [])])
        return off_comfort(model, them, sim.played[1])[late][..., r].mean(0)

    base, *rates = planner.side_by_side(play, [None, *tried])
    order = list(zip(tried, rates))
    if rank:
        best = max(rates, key=np.mean)
        order.sort(key=lambda option: (best - option[1]).mean() if clear(best - option[1]) else 0)
    lead = order[0][1]
    out["options"] = [{"champion": c, "off": share(rate), "clear": clear(rate - base), "same": not clear(rate - lead) and not clear(lead - rate)}
                      for c, rate in order]
    return {**out, "base": share(base)}


def review(model: DraftModel, us: str, them: str, drafted: Sequence[Mapping[str, Sequence[str]]], role: str | None = None,
           strength: str = "lean", best_of: int = 5, gone: set[str] | None = None, wants: Wants | None = None, first: str | None = None,
           past_bans: Memory | None = None) -> dict:
    """What the last of these drafts did to the target. Once every game is drafted: what happens if we draft as usual.

    `drafted` has the picks of every game so far as {"us": [...], "them": [...]}. The rest is as the plan for the next game gets
    it: what is gone by now, the bans of all games so far, and who picks first. `off` is therefore what the Plan page says from
    here on: how often the target will be off comfort late. `without` is the same if the champions we took from them in this
    draft were still there.
    """
    gone, wants = gone or {c for g in drafted for picks in g.values() for c in picks}, wants or {}
    out: dict = {"games": [{side: _seats(model, team, g[side]) for side, team in (("us", us), ("them", them))} for g in drafted],
                 "late": [g + 1 for g in planner.late_games(best_of)], "target": None, "usual": None}

    def play(games: list[int], plan: Wants, **so_far) -> Runs:
        return simulate(model, us, them, len(games), planner.RUNS, seed=11, lean=planner.make_lean(model, games, plan), **so_far)

    if role:
        r = ROLES.index(role)
        champions = [model.champions[i] for i in np.flatnonzero(model.comfort(them)[r])]
        took = [c for c in drafted[-1]["us"] if c in champions]
        out["target"] = {"role": role, "of": len(champions), "left": sum(c not in gone for c in champions), "took": took, "off": None, "without": None}
        if len(drafted) < best_of:
            games, late = planner.games_left(best_of, len(drafted))

            def off(there: set[str]) -> np.ndarray:
                so_far = {"gone": there, "first": first, "past_bans": past_bans}
                theirs = pool(model, us, them, role, best_of, len(drafted), wants=wants, **so_far)
                sim = play(games, planner.one_per_game(theirs, games, best_of, strength, wants, planner.given(model, us, wants, there)), **so_far)
                return off_comfort(model, them, sim.played[1])[late][..., r]
            now, *before = [off(there) for there in ([gone, gone - {*took}] if took else [gone])]
            out["target"] |= {"off": _rate(now), "without": _rate(before[0]) if took else None, "clear": bool(took) and clear(now.mean(0) - before[0].mean(0))}
    if len(drafted) == best_of:
        out["usual"] = _late(model, us, them, play(list(range(best_of)), wants, gone=set(model.disabled)), best_of)
    return out


def reply(model: DraftModel, state: DraftState, seed: int, game: int) -> str:
    """What the team whose turn it is does now, drawn like in the simulator: mostly what we expect, but not always.

    The luck only depends on the seed, the game, the step and the champion. So the same draft gets the same answer, and
    after an undo they do something else only if we do.
    """
    action, side = state.next_turn()
    weight = model.probabilities(state, action, side) ** model.heat(state, action)
    luck = np.random.Generator(np.random.SFC64([seed, game, state.step])).standard_exponential(len(weight))
    return model.champions[int((weight / luck).argmax())]


# ---- small helpers -----------------------------------------------------------------------------------
def _rate(off: np.ndarray) -> float:
    """How often in these (games, series), rounded in the same way as on the Plan page. `share` puts a half on the other side."""
    return planner._r(off.mean(1).mean(0))


def _late(model: DraftModel, us: str, them: str, sim: Runs, best_of: int) -> dict:
    """How often each of their players, and our own on average, is off comfort late in these series."""
    ours, theirs = (off_comfort(model, t, sim.played[i])[planner.late_games(best_of)] for i, t in enumerate((us, them)))
    known = model.view(us).known
    return {"us": share(ours[..., known]) if known.any() else None,
            "them": [_rate(theirs[..., r]) if k else None for r, k in enumerate(model.view(them).known)]}


def _steps(model: DraftModel, drafted: Sequence[str]) -> list[str] | None:
    """The draft as the simulator knows it. Banning a champion the model has never seen changes nothing, so it counts as a
    missed ban. After such a pick there is no going on."""
    steps = [c if c in model.cidx else "" for c in drafted]
    return None if any(not c and action == "pick" for c, (action, _) in zip(steps, DRAFT_ORDER)) else steps


def _state(us: str, them: str, steps: list[str], first: str, gone: set[str], past_bans: dict[str, dict[str, float]] | None,
           earlier: int) -> DraftState:
    """The same draft as the model knows it, with us on blue. Which side it is changes nothing."""
    side = "blue" if first == "us" else "red"
    return DraftState(us, them, [(*turn, c) for turn, c in zip(draft_order(side), steps)], gone, side, past_bans or {}, earlier)


def _seats(model: DraftModel, team: str, picks: Sequence[str]) -> list[dict]:
    """Who played what in a game, and whether that was off comfort (None: we don't know what they can play)."""
    seated = {role: c for c, role in model.assign_roles(team, list(picks)).items()}
    others = iter([c for c in picks if c not in seated.values()])  # champions the model has never seen take the roles left
    comfort, known, out = model.comfort(team), model.view(team).known, []
    for r, role in enumerate(ROLES):
        champion = seated.get(role) or next(others, None)
        off = champion not in model.cidx or not comfort[r, model.cidx[champion]]
        out.append({"role": role, "player": model.player_name.get(model.lineup[team].get(role) or ""), "champion": champion,
                    "off": bool(off) if known[r] else None})
    return out
