"""What should we practice, and which pick helps most? Both answers come from playing the same series twice.

`report` turns the plan around. Each of our players in turn becomes the opponent's target, the way `planner.py` goes after
theirs, and we count how often that player ends up off comfort late in the series. Then they get one more champion, as if
a coach had marked it ready, and the series is played again with the same random numbers. The difference is what learning
that champion would bring.

Trying every champion like that takes far too long. So everyone first gets everything they could learn at once, and the
three champions a player then plays most late in the series are the ones we try. For the eight LCS teams this found
champions just as good as trying all of them one by one. The figures come from new random numbers, so a lucky draw in the
first run can't make a champion look good.

`worth` asks the same about a pick: we take none of the target's champions in the next game, apart from one, and compare
that with taking none at all.

`on_stage` checks the idea on real matches: did players who added a champion end up off comfort less often?
Run it with:  uv run python -m fearless.practice
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping

import numpy as np

from . import planner
from .config import ROLES
from .data import Store, get_store
from .draft import COMFORT_GAMES, DraftModel
from .rosters import Edits, apply_edits
from .simulate import Runs, off_comfort, simulate

RUNS = 600          # simulated series behind each figure on the practice page
SCREEN = 1500       # and behind the choice of champions to try
WORTH_RUNS = 1500   # one pick changes less than a new champion does, so telling picks apart takes more series
TRY = 3             # champions we try per player
IN_USE = 0.015      # picked or banned in at least this share of games lately. Nobody would reach for the rest
CLEAR = 3.0         # a difference counts from this many standard errors
LEAST = 0.02        # and from this size
NEVER = -20.0       # log-odds that keep us off a champion
# What `on_stage` finds in the real matches: change in late games off comfort per champion a player added.
ON_STAGE = {"change": -0.059, "z": -5.8, "players": 153}


def report(model: DraftModel, us: str, them: str, best_of: int = 5, games_played: int = 0, gone: set[str] | None = None,
           first: str | None = None, ruled_out: Mapping[str, set[str]] | None = None,
           past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """How exposed each of our players is, and the new champions that would help them most.

    `ruled_out` holds, per player id, champions the coach says they won't play.
    """
    games, late = _games(best_of, games_played)
    gone, known = gone or set(), [int(r) for r in np.flatnonzero(model.view(us).known)]
    model.view(them)  # build both views before the threads share them

    def play(target: int | None, learned: Mapping[int, Iterable[str]], runs: int = RUNS, seed: int = 2) -> tuple[np.ndarray, Runs]:
        """How much of the late games each of our players is off comfort, per simulated series, and the series themselves."""
        m = learn(model, us, learned)
        lean = None if target is None else planner.make_lean(m, us, games, best_of, ROLES[target])
        sim = simulate(m, them, us, len(games), runs, seed=seed, lean=lean, gone=gone, first=_swap(first), past_bans=past_bans)
        return off_comfort(m, us, sim.played[1])[late].mean(0), sim

    def off(cases: list[tuple]) -> dict[tuple, np.ndarray]:
        """The same for one player per case: (who they go after, who learned something, what)."""
        return dict(zip(cases, planner.side_by_side(lambda case: play(case[0], {case[1]: case[2]})[0][:, case[1]], cases)))

    could = {r: candidates(model, us, r, gone | (ruled_out or {}).get(model.lineup[us][ROLES[r]], set())) for r in known}
    reach = play(None, could, SCREEN, seed=1)[1].played[1, late]
    closer = {r: _most_played(model, reach[..., r], could[r])[:TRY] for r in known}

    normal, *base = planner.side_by_side(lambda target: play(target, {}), [None, *known])
    now = {r: rate[:, r] for r, (rate, _) in zip(known, base)}
    facts = {r: _facts(model, us, r, sim, late) for r, (_, sim) in zip(known, base)}
    found = off([(r, r, (c,)) for r in known for c in closer[r]])

    def tried(r: int, champion: str) -> dict:
        rate = found[r, r, (champion,)]
        return {**facts[r](champion), "off": rate, "drop": now[r] - rate}

    helps, best = {}, {}
    for r in known:
        clearly = [t for t in (tried(r, c) for c in closer[r]) if clear(t["drop"])]
        # Between equals, the champion they have already brought to stage.
        helps[r] = sorted(clearly, key=lambda t: (_points(t["off"]), -t["stage_games"], t["off"].mean()))
        best[r] = tuple(t["champion"] for t in helps[r])

    # The best two together. And for the player they can hurt most, the two questions a coach would ask next: does it help
    # if nobody is after them, and why not the champion everybody wants?
    more = [(r, r, best[r][:2]) for r in known if len(best[r]) > 1]
    top = next((r for r in sorted(known, key=lambda r: -_r(now[r])) if best[r]), None)

    def everybody_wants(r: int) -> str:
        return max(could[r], key=lambda c: model.presence[model.cidx[c]] * model.role_dist[r, model.cidx[c]])
    if top is not None:
        more += [(None, top, best[top][:1]), (top, top, (everybody_wants(top),))]
    found |= off([case for case in more if case not in found])

    answer = None
    if top is not None:
        first_choice, popular = helps[top][0], tried(top, everybody_wants(top))
        less = popular["use"] > first_choice["use"] + 0.1 and clear(popular["off"] - first_choice["off"])
        answer = {"role": ROLES[top], "normal": _r(found[None, top, best[top][:1]]), "popular": _flat(popular) if less else None}

    players = []
    for r, p in enumerate(planner.players(model, us)):
        about: dict = {k: p[k] for k in ("role", "player_id", "player", "known", "role_swap")} | {"comfort": len(p["champions"])}
        if r in now:
            both = found.get((r, r, best[r][:2]))
            adds = both is not None and clear(helps[r][0]["off"] - both)
            about |= {"now": _r(now[r]), "normal": _r(normal[0][:, r]), "tried": len(could[r]), "learn": [_flat(t) for t in helps[r]],
                      "then": {"champion": best[r][1], "off": _r(both)} if adds else None}
        players.append(about)
    players.sort(key=lambda p: (not p["known"], -p.get("now", 0)))  # whoever they can hurt most comes first
    return {"late": [games[i] + 1 for i in late], "best_of": best_of, "runs": RUNS, "players": players, "answer": answer, "on_stage": ON_STAGE}


def candidates(model: DraftModel, team: str, r: int, without: Iterable[str]) -> list[str]:
    """Champions the player in role `r` could add: they fit the role and teams use them. Most popular first."""
    use = np.maximum(model.presence, model.presence_long)
    fits = (model.role_dist[r] > 0.15) & ~model.comfort(team)[r] & (use >= IN_USE)
    names = [model.champions[i] for i in np.argsort(-use * model.role_dist[r], kind="stable") if fits[i]]
    return [c for c in names if c not in set(without)]


def learn(model: DraftModel, team: str, learned: Mapping[int, Iterable[str]]) -> DraftModel:
    """The model once our players have these champions ready. `learned` goes by role."""
    return apply_edits(model, Edits(pools={model.lineup[team][ROLES[r]]: dict.fromkeys(champions, "ready") for r, champions in learned.items()}))


def worth(model: DraftModel, us: str, them: str, role: str, strength: str = "lean", best_of: int = 5, games_played: int = 0,
          gone: set[str] | None = None, wants: dict[int, dict[str, list[str]]] | None = None, first: str | None = None,
          past_bans: dict[str, dict[str, float]] | None = None) -> dict:
    """For each comfort champion of the target: how much more often are they off comfort late if we take it next game?

    Compared with taking none of them in that game, even if the coach has already planned one: they are alternatives, because
    our player in that role can only play one. The rest of the plan stays, and from the game after that we go after the target
    as usual.
    """
    games, late = _games(best_of, games_played)
    r, now, wants = ROLES.index(role), games[0], wants or {}
    model.view(us)  # build both views before the threads share them
    theirs = model.comfort(them)[r]
    names = [model.champions[i] for i in np.flatnonzero(theirs)]
    bans = wants.get(now, {}).get("ban", [])
    others = [c for c in wants.get(now, {}).get("pick", []) if c not in names]
    pool = [c for c in names if c not in (gone or set()) and c not in bans]

    def play(champion: str | None) -> tuple[np.ndarray, np.ndarray]:
        plan = {**wants, now: {"pick": [*others, champion] if champion else others, "ban": bans}}
        lean = planner.make_lean(model, them, games, best_of, role, strength, plan)
        lean.pick[0, theirs] = NEVER  # the one in the plan is taken all the same
        sim = simulate(model, us, them, len(games), WORTH_RUNS, seed=3, lean=lean, gone=gone, first=first, past_bans=past_bans)
        ours = np.bincount(sim.played[0, 0].reshape(-1), minlength=len(model.champions)) / WORTH_RUNS
        return off_comfort(model, them, sim.played[1])[late][..., r].mean(0), ours

    (base, _), *results = planner.side_by_side(play, [None, *pool])
    picks = []
    for champion, (off, ours) in zip(pool, results):
        i = model.cidx[champion]
        picks.append({"champion": champion, "gain": _r(off - base), "clear": clear(off - base), "get": _r(ours[i]), **_who(model, us, i)})
    picks.sort(key=lambda p: (-_points(p["gain"]), -p["stage_games"], -p["gain"]))
    return {"them": them, "role": role, "strength": strength, "game": now + 1, "late": [games[i] + 1 for i in late], "runs": WORTH_RUNS,
            "base": _r(base), "picks": picks}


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


def _who(model: DraftModel, team: str, i: int) -> dict:
    """Who of ours would play champion `i`, their stage games on it, and whether they can play it (None: we don't know)."""
    view = model.view(team)
    r = int((model.role_dist[:, i] * (0.2 + (view.games[:, i] >= COMFORT_GAMES) + view.share[:, i])).argmax())
    player = model.lineup.get(team, {}).get(ROLES[r]) or ""
    entry = model.player_pool.get(player, {}).get(model.champions[i])
    return {"player": model.player_name.get(player), "stage_games": entry.stage_games if entry else 0,
            "can": bool(view.games[r, i]) if view.known[r] else None}


def _flat(found: dict) -> dict:
    return {k: _r(v) if isinstance(v, (float, np.ndarray)) else v for k, v in found.items()}


def _r(x: float | np.ndarray) -> float:
    return round(float(np.mean(x)), 3)


def _points(x: float | np.ndarray) -> int:
    """Whole percentage points, rounded the way the app shows them."""
    return int(np.floor(_r(x) * 100 + 0.5))


# ---- does it hold on stage? --------------------------------------------------------------------------
def on_stage(store: Store) -> dict:
    """Did players who added a comfort champion end up off comfort less often late in a series?

    Each player is compared with themselves, one to five months apart. Only champions that became comfortable between the
    two series count, because games off comfort in the first one are themselves how a pool grows. The season's own trend is
    taken out month by month.
    """
    usual: dict[str, Counter] = defaultdict(Counter)
    for g in store.valid_games:
        for p in g.picks:
            if p.role:
                usual[p.champion][p.role] += 1
    fits = {(c, role) for c, n in usual.items() for role in ROLES if n[role] > 0.15 * n.total()}
    played: dict[tuple, Counter] = defaultdict(Counter)
    history: dict[tuple, list[tuple]] = defaultdict(list)

    def pool(key: tuple) -> set[str]:
        return {c for c, n in played[key].items() if n >= COMFORT_GAMES and (c, key[1]) in fits}

    for series in sorted((s for s in store.series.values() if s.games), key=lambda s: s.scheduled):
        picks = [(g.number, (p.player_id, p.role), p.champion) for g in series.games if g.valid for p in g.picks if p.role]
        before = {key: pool(key) for _, key, _ in picks}
        for _, key, champion in picks:
            played[key][champion] += 1
        for key, comfort in before.items():
            off = [c not in comfort for n, k, c in picks if k == key and n >= 3]
            if off and len(comfort) >= COMFORT_GAMES:
                history[key].append((series.scheduled, comfort, pool(key), np.mean(off)))
    rows = [(key[0], b[3] - a[3], len(b[1] - a[2]), len(a[2] - a[1]), a[0], b[0])
            for key, past in history.items() for i, a in enumerate(past) for b in past[i + 3:] if 45 <= (b[0] - a[0]).days <= 150]
    months = sorted({f"{d:%Y-%m}" for row in rows for d in row[4:]})
    X = np.array([[added, own, *((f"{b:%Y-%m}" == m) - (f"{a:%Y-%m}" == m) for m in months)] for _, _, added, own, a, b in rows], float)
    y, who = np.array([row[1] for row in rows], float), np.unique([row[0] for row in rows], return_inverse=True)[1]
    inverse = np.linalg.pinv(X.T @ X)
    slope = inverse @ X.T @ y
    pull = np.zeros((who.max() + 1, X.shape[1]))
    np.add.at(pull, who, X * (y - X @ slope)[:, None])  # one player's series aren't independent, so errors go per player
    error = np.sqrt((inverse @ (pull.T @ pull) @ inverse)[0, 0])
    return {"change": round(float(slope[0]), 3), "z": round(float(slope[0] / error), 1), "players": int(who.max()) + 1, "pairs": len(rows)}


if __name__ == "__main__":
    print(on_stage(get_store()))
