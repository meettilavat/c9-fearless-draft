"""What does our next step in a draft do to the rest of the series, and what did a finished draft do?

The plan takes one of the target's champions in every game, down a list (see planner.py). While the draft is on, `ahead` puts
a number on that: how often is the target off comfort late in the series if we take this one now, and how often if we take
none of theirs? What has been drafted so far stays, and the rest of the series is played out for every champion we could
take, with the same luck. So what differs between them is mostly the champion.

`review` looks back at a finished draft, in the numbers of the Plan page. `reply` is the other team when it drafts by itself.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from . import planner
from .config import ROLES
from .data import DRAFT_ORDER, draft_order
from .draft import DraftModel, DraftState
from .practice import _games, _r, clear
from .simulate import Runs, off_comfort, simulate

WORK = 6000    # simulated games behind each figure: 1,200 whole best-of-fives, or the last game 6,000 times
TRY = 5        # champions we try
NEVER = -20.0  # log-odds that keep us off a champion

Wants = dict[int, dict[str, list[str]]]  # the coach's own plan: game number, from 0 -> {"pick": [...], "ban": [...]}


def ahead(model: DraftModel, us: str, them: str, role: str, drafted: Sequence[str], first: str, strength: str = "lean",
          best_of: int = 5, games_played: int = 0, gone: set[str] | None = None, wants: Wants | None = None,
          past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """How often is their player in `role` off comfort late if we pick, or ban, one of their champions now?

    `base` is the same if we don't: with none of their champions in this game, or without this ban. Picks come in the order of
    the plan's list, this game's champion first and then what we take if it's gone. Bans come in the order of what they do,
    without the champion we mean to pick. What makes no difference we can measure is left out, unless it's `planned`. `same`
    says that the first one isn't clearly better or worse than this one.

    There is nothing to find out, and `options` stays empty, when it isn't our turn, once we have one of theirs in this game,
    when a champion was picked that the model has never seen, and for bans before the late games. Those are over by the time
    it counts.
    """
    games, late = _games(best_of, games_played)
    r, now, gone, wants, runs = ROLES.index(role), games[0], gone or set(), wants or {}, WORK // len(games)
    out: dict = {"role": role, "strength": strength, "game": now + 1, "late": [games[i] + 1 for i in late], "runs": runs, "options": []}
    steps, theirs = _steps(model, drafted), [c for c, x in zip(model.champions, model.comfort(them)[r]) if x]
    action, who = DRAFT_ORDER[len(steps)] if steps is not None and len(steps) < len(DRAFT_ORDER) else ("", "")
    if not action or not theirs or (who == "first") != (first == "us") or (action == "ban" and 0 not in late):
        return out

    state, own, so_far = _state(us, them, steps, first, gone, past_bans), wants.get(now, {}), {"gone": gone, "first": first, "past_bans": past_bans}
    have = any(c in theirs for c in state.picks("blue"))
    could = model.could_play(us, state.picks("blue"))  # by somebody of ours who still needs a champion
    knows = could & (model.comfort(us) | ~model.view(us).known[:, None])  # and is comfortable on it, as far as we can tell
    left = {c: model.cidx[c] for c in theirs if c not in state.unavailable()}
    ours = {c: i for c, i in left.items() if could[:, i].any() and not have}
    if not (ours if action == "pick" else left) or (action == "ban" and role in model.assign_roles(them, state.picks("red")).values()):
        return out  # nothing for us to take, or they have a champion already and a ban can't reach them any more

    order = _order(model, us, them, role, games, best_of, wants, so_far)
    plan = planner.one_per_game(order, games, wants)[now]
    listed = [c for c in dict.fromkeys((*own.get("pick", []), *plan["theirs"], *plan["else"])) if c in ours]
    meant = own.get("ban", []) if action == "ban" else [*own.get("pick", []), *plan["theirs"]]
    tried = [c for c in left if c not in listed[:1]] if action == "ban" else [c for c in listed if c in meant or knows[:, ours[c]].any()][:TRY]
    if not tried:
        return out

    def play(champion: str | None) -> tuple[np.ndarray, Runs]:
        """How much of the late games the target is off comfort, per simulated series, and the series themselves."""
        others = {**own, action: [c for c in own.get(action, []) if c not in theirs]}  # what we try are alternatives
        if action == "pick":  # so we take none of the others in this game. From the next one on it goes down the list
            rest = planner.one_per_game([x for x in order if x["champion"] != champion], games[1:], wants)
            lean = planner.make_lean(model, them, games, best_of, role, strength, {**rest, now: others})
            lean.pick[0, [model.cidx[c] for c in theirs]] = NEVER
        else:
            lean = planner.make_lean(model, them, games, best_of, role, strength, planner.one_per_game(order, games, {**wants, now: others}))
        step = [champion] if champion else [""] if action == "ban" else []
        sim = simulate(model, us, them, len(games), runs, seed=3, lean=lean, drafted=[*steps, *step], **so_far)
        return off_comfort(model, them, sim.played[1])[late][..., r].mean(0), sim

    base, sim = play(None)
    if action == "ban":  # the champions they would play most
        plays = np.bincount(sim.played[1, late][..., r].reshape(-1), minlength=len(model.champions))
        tried = sorted(tried, key=lambda c: (c not in meant, -plays[model.cidx[c]]))[:TRY]
    off = {c: rate for c, (rate, _) in zip(tried, planner.side_by_side(play, tried)) if c in meant or clear(rate - base)}
    show = sorted(off, key=lambda c: (c not in meant, -off[c].mean())) if action == "ban" else list(off)
    out["options"] = [{**_facts(model, them, role, state, c), "planned": c in meant, "off": _r(off[c]),
                       "same": not clear(off[c] - off[show[0]]) and not clear(off[show[0]] - off[c])} for c in show]
    return {**out, "base": _r(base)}


def review(model: DraftModel, us: str, them: str, drafted: Sequence[Mapping[str, Sequence[str]]], role: str | None = None,
           strength: str = "lean", best_of: int = 5, wants: Wants | None = None, first: str | None = None,
           past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """What the last of these drafts did to the target. Once every game is drafted: what happens if we draft as usual.

    `drafted` has the picks of every game so far as {"us": [...], "them": [...]}, `past_bans` counts the bans of all of them,
    and `first` is who picks first in the game after them. `off` is what the Plan page says from here on: how often the target
    will be off comfort late. `without` is the same if the champions we took from them in this draft were still there.
    """
    gone = {c for g in drafted for picks in g.values() for c in picks}
    out: dict = {"games": [{side: _seats(model, team, g[side]) for side, team in (("us", us), ("them", them))} for g in drafted],
                 "late": [g + 1 for g in planner.late_games(best_of)], "target": None, "usual": None}

    def play(games: list[int], aim: str | None = None, **so_far) -> Runs:
        plan = planner.one_per_game(_order(model, us, them, aim, games, best_of, wants or {}, so_far), games, wants or {}) if aim else {}
        lean = planner.make_lean(model, them, games, best_of, aim, strength, plan)
        return simulate(model, us, them, len(games), planner.RUNS, seed=11, lean=lean, **so_far)

    if role:
        r = ROLES.index(role)
        pool = [model.champions[i] for i in np.flatnonzero(model.comfort(them)[r])]
        took = [c for c in drafted[-1]["us"] if c in pool]
        out["target"] = {"role": role, "of": len(pool), "left": sum(c not in gone for c in pool), "took": took, "off": None, "without": None}
        if len(drafted) < best_of:
            games, late = _games(best_of, len(drafted))
            off = [off_comfort(model, them, play(games, role, gone=there, first=first, past_bans=past_bans).played[1])[late][..., r]
                   for there in ([gone, gone - {*took}] if took else [gone])]
            out["target"] |= {"off": _rate(off[0]), "without": _rate(off[1]) if took else None,
                              "clear": bool(took) and clear((off[0] - off[1]).mean(0))}
    if len(drafted) == best_of:
        out["usual"] = _late(model, us, them, play(list(range(best_of))), best_of)
    return out


def reply(model: DraftModel, state: DraftState, seed: int, game: int) -> str:
    """What the team whose turn it is does now, drawn like in the simulator: mostly what we expect, but not always.

    The luck only depends on the seed, the game, the step and the champion. So the same draft gets the same answer, and
    after an undo they do something else only if we do.
    """
    action, side = state.next_turn()
    weight = model.probabilities(state, action, side) ** model.weights.get("temperature", {}).get(action, 1.0)
    luck = np.random.Generator(np.random.SFC64([seed, game, state.step])).standard_exponential(len(weight))
    return model.champions[int((weight / luck).argmax())]


# ---- small helpers -----------------------------------------------------------------------------------
def _order(model: DraftModel, us: str, them: str, role: str, games: list[int], best_of: int, wants: Wants, so_far: dict) -> list[dict]:
    """The target's champions that one of ours can play, best to take first: the list of the Plan page."""
    lean = planner.make_lean(model, them, games, best_of, None, wants=wants)
    usual = simulate(model, us, them, len(games), planner.RUNS, seed=11, lean=lean, **so_far)
    return planner.take_order(model, us, them, role, usual, _games(best_of, games[0])[1], so_far["gone"])


def _rate(off: np.ndarray) -> float:
    """How often in these (games, series), rounded in the same way as on the Plan page. `_r` puts a half on the other side."""
    return planner._r(off.mean(1).mean(0))


def _late(model: DraftModel, us: str, them: str, sim: Runs, best_of: int) -> dict:
    """How often each of their players, and our own on average, is off comfort late in these series."""
    ours, theirs = (off_comfort(model, t, sim.played[i])[planner.late_games(best_of)] for i, t in enumerate((us, them)))
    known = model.view(us).known
    return {"us": _r(ours[..., known]) if known.any() else None,
            "them": [_rate(theirs[..., r]) if k else None for r, k in enumerate(model.view(them).known)]}


def _steps(model: DraftModel, drafted: Sequence[str]) -> list[str] | None:
    """The draft as the simulator knows it. Banning a champion the model has never seen changes nothing, so it counts as a
    missed ban. After such a pick there is no going on."""
    steps = [c if c in model.cidx else "" for c in drafted]
    return None if any(not c and action == "pick" for c, (action, _) in zip(steps, DRAFT_ORDER)) else steps


def _state(us: str, them: str, steps: list[str], first: str, gone: set[str], past_bans: dict[str, dict[str, float]] | None) -> DraftState:
    """The same draft as the model knows it, with us on blue. Which side it is changes nothing."""
    side = "blue" if first == "us" else "red"
    return DraftState(us, them, [(*turn, c) for turn, c in zip(draft_order(side), steps)], gone, side, past_bans or {})


def _facts(model: DraftModel, them: str, role: str, state: DraftState, champion: str) -> dict:
    """Who of ours would play it, and how often the target has. `can` is None if we don't know what our player plays."""
    i, view = model.cidx[champion], model.view(state.blue)
    ours, entry = model.describe(i, "blue", state), model.player_pool.get(model.lineup[them][role], {}).get(champion)
    r = ROLES.index(ours["role"])
    return {"champion": champion, "role": ours["role"], "player": ours["player"], "stage_games": ours["player_games"],
            "can": bool(view.games[r, i]) if view.known[r] else None, "theirs": entry.stage_games if entry else 0}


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
