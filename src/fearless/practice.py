"""What should we practice? `report` turns the plan around and plays the same series twice.

Each of our players in turn becomes the opponent's target, the way `planner.py` goes after theirs, and we count how often
that player ends up off comfort late in the series. Then they get one more champion, as if a coach had marked it ready.
The opponent makes a new plan against that, and the series is played again with the same random numbers. The difference is
what learning that champion would bring.

Trying every champion like that takes far too long. So everyone first gets everything they could learn at once, and the
three champions a player then plays most late in the series are the ones we try. For the eight LCS teams this found
champions just as good as trying all of them one by one. The figures come from new random numbers, so a lucky draw in the
first run can't make a champion look good.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

import numpy as np

from . import planner
from .config import ROLES
from .draft import DraftModel
from .rosters import Edits, apply_edits
from .simulate import Lean, Runs, off_comfort, simulate

RUNS = 600          # simulated series behind each figure on the practice page
SCREEN = 1500       # and behind the choice of champions to try
TRY = 3             # champions we try per player
IN_USE = 0.015      # picked or banned in at least this share of games lately. Nobody would reach for the rest
CLEAR = 3.0         # a difference counts from this many standard errors
LEAST = 0.02        # and from this size


def report(model: DraftModel, us: str, them: str, best_of: int = 5, games_played: int = 0, gone: set[str] | None = None,
           first: str | None = None, ruled_out: Mapping[str, set[str]] | None = None,
           past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """How exposed each of our players is, and the new champions that would help them most.

    `ruled_out` holds, per player id, champions the coach says they won't play.
    """
    games, late = _games(best_of, games_played)
    gone, known = gone or set(), [int(r) for r in np.flatnonzero(model.view(us).known)]
    model.view(them)  # build both views before the threads share them

    def play(learned: Mapping[int, Iterable[str]], targets: Iterable[int] = (), runs: int = RUNS, seed: int = 2) -> list[tuple[np.ndarray, Runs]]:
        """The series if they draft normally, and then if they go after each of these players of ours.

        Each comes with how much of the late games our players are off comfort: (runs, 5).
        """
        m = learn(model, us, learned)

        def series(lean: Lean | None = None) -> tuple[np.ndarray, Runs]:
            sim = simulate(m, them, us, len(games), runs, seed=seed, lean=lean, gone=gone, first=_swap(first), past_bans=past_bans)
            return off_comfort(m, us, sim.played[1])[late].mean(0), sim

        def go_after(r: int) -> tuple[np.ndarray, Runs]:
            order = planner.take_order(m, them, us, ROLES[r], usual[1], late, gone)
            return series(planner.make_lean(m, us, games, best_of, ROLES[r], wants=planner.one_per_game(order, games, {})))
        usual = series()
        return [usual, *planner.side_by_side(go_after, list(targets))]

    def ready(case: tuple[int, tuple[str, ...]]) -> list[np.ndarray]:
        """How much our player in one role is off comfort with some more champions, normally and as their target."""
        r, champions = case
        return [rate[:, r] for rate, _ in play({r: champions}, [r])]

    could = {r: candidates(model, us, r, gone | (ruled_out or {}).get(model.lineup[us][ROLES[r]], set())) for r in known}
    reach = play(could, runs=SCREEN, seed=1)[0][1].played[1, late]
    closer = {r: _most_played(model, reach[..., r], could[r])[:TRY] for r in known}

    (normal, _), *base = play({}, known)
    now = {r: rate[:, r] for r, (rate, _) in zip(known, base)}
    facts = {r: _facts(model, us, r, sim, late) for r, (_, sim) in zip(known, base)}
    cases = [(r, (c,)) for r in known for c in closer[r]]
    found = dict(zip(cases, planner.side_by_side(ready, cases)))

    def tried(r: int, champion: str) -> dict:
        rate = found[r, (champion,)][1]
        return {**facts[r](champion), "off": rate, "drop": now[r] - rate}

    helps, best = {}, {}
    for r in known:
        clearly = [t for t in (tried(r, c) for c in closer[r]) if clear(t["drop"])]
        # Between equals, the champion they have already brought to stage.
        helps[r] = sorted(clearly, key=lambda t: (_points(t["off"]), -t["stage_games"], t["off"].mean()))
        best[r] = tuple(t["champion"] for t in helps[r])

    # The best two together. And for the player they can hurt most: why not the champion everybody wants?
    more = [(r, best[r][:2]) for r in known if len(best[r]) > 1]
    top = next((r for r in sorted(known, key=lambda r: -_r(now[r])) if best[r]), None)

    def everybody_wants(r: int) -> str:
        return max(could[r], key=lambda c: model.presence[model.cidx[c]] * model.role_dist[r, model.cidx[c]])
    if top is not None:
        more.append((top, (everybody_wants(top),)))
    more = [case for case in more if case not in found]
    found |= zip(more, planner.side_by_side(ready, more))

    answer = None
    if top is not None:
        first_choice, popular = helps[top][0], tried(top, everybody_wants(top))
        less = popular["use"] > first_choice["use"] + 0.1 and clear(popular["off"] - first_choice["off"])
        answer = {"role": ROLES[top], "normal": _r(found[top, best[top][:1]][0]), "popular": _flat(popular) if less else None}

    players = []
    for r, p in enumerate(planner.players(model, us)):
        about: dict = {k: p[k] for k in ("role", "player_id", "player", "known", "role_swap")} | {"comfort": len(p["champions"])}
        if r in now:
            both = found[r, best[r][:2]][1] if len(best[r]) > 1 else None
            adds = both is not None and clear(helps[r][0]["off"] - both)
            about |= {"now": _r(now[r]), "normal": _r(normal[:, r]), "tried": len(could[r]), "learn": [_flat(t) for t in helps[r]],
                      "then": {"champion": best[r][1], "off": _r(both)} if adds else None}
        players.append(about)
    players.sort(key=lambda p: (not p["known"], -p.get("now", 0)))  # whoever they can hurt most comes first
    return {"late": [games[i] + 1 for i in late], "best_of": best_of, "runs": RUNS, "players": players, "answer": answer}


def candidates(model: DraftModel, team: str, r: int, without: Iterable[str]) -> list[str]:
    """Champions the player in role `r` could add: they fit the role and teams use them. Most popular first."""
    use = np.maximum(model.presence, model.presence_long)
    fits = (model.role_dist[r] > 0.15) & ~model.comfort(team)[r] & (use >= IN_USE)
    names = [model.champions[i] for i in np.argsort(-use * model.role_dist[r], kind="stable") if fits[i]]
    return [c for c in names if c not in set(without)]


def learn(model: DraftModel, team: str, learned: Mapping[int, Iterable[str]]) -> DraftModel:
    """The model once our players have these champions ready. `learned` goes by role."""
    return apply_edits(model, Edits(pools={model.lineup[team][ROLES[r]]: dict.fromkeys(champions, "ready") for r, champions in learned.items()}))


# ---- small helpers -----------------------------------------------------------------------------------
def clear(difference: np.ndarray) -> bool:
    """Is the average difference between two paired simulations positive, big enough to matter and not just noise?"""
    mean = difference.mean()
    return bool(mean >= LEAST and mean >= CLEAR * difference.std() / np.sqrt(len(difference)))


def _games(best_of: int, played: int) -> tuple[list[int], list[int]]:
    """The games still to play (from 0), and which of those are the late ones."""
    games = list(range(played, best_of))
    return games, [i for i, g in enumerate(games) if g in planner.late_games(best_of)] or [len(games) - 1]


def _swap(first: str | None) -> str | None:
    return {"us": "them", "them": "us"}.get(first or "")


def _facts(model: DraftModel, team: str, r: int, sim: Runs, late: list[int]) -> Callable[[str], dict]:
    """What a coach would ask about a champion: played it before, how popular is it, and is it there when it counts?"""
    n_runs, n = sim.locked.shape[1:]
    there = ~sim.locked[late]
    for k, g in enumerate(late):
        for t in (0, 1):
            there[k][np.arange(n_runs)[:, None], sim.bans[t, g]] = False
    free, there = 1 - sim.locked[late[0]].mean(0), there.mean((0, 1))
    pool = model.player_pool.get(model.lineup[team][ROLES[r]], {})

    def facts(champion: str) -> dict:
        i, entry = model.cidx[champion], pool.get(champion)
        return {"champion": champion, "stage_games": entry.stage_games if entry else 0, "use": float(model.presence[i]),
                "free": float(free[i]), "there": float(there[i])}
    return facts


def _most_played(model: DraftModel, played: np.ndarray, champions: list[str]) -> list[str]:
    n = np.bincount(played.reshape(-1), minlength=len(model.champions))
    return sorted(champions, key=lambda c: -n[model.cidx[c]])


def _flat(found: dict) -> dict:
    return {k: _r(v) if isinstance(v, (float, np.ndarray)) else v for k, v in found.items()}


def _r(x: float | np.ndarray) -> float:
    return round(float(np.mean(x)), 3)


def _points(x: float | np.ndarray) -> int:
    """Whole percentage points, rounded the way the app shows them."""
    return int(np.floor(_r(x) * 100 + 0.5))
