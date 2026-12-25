"""Past meetings: what would the plan have said on the morning of each series between two teams, and what happened?

For every earlier series the model is rebuilt from the games before that day, with the line-ups that played, and the
planner is asked who to go after. Next to its answer stand the champions we really took from that player, and how often
each of their players ended up off comfort.

This is a look back, not a test: two teams meet a handful of times, and nobody drafted with the plan in hand. evidence.py
runs the same look back over every series. Nothing is stored, it's worked out from the local index on request.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache

import numpy as np

from . import planner
from .config import ROLES
from .data import Game, Series, get_store
from .draft import DraftModel, get_model
from .simulate import simulate


def best_of(series: Series) -> int:
    return int((series.format or "best-of-3")[-1])


def played(series: Series) -> list[Game]:
    """Games with a gap in the feed's bans count too: all ten picks are known, and those are gone for the rest of the series."""
    return [g for g in series.games if g.valid and g.winner]


def history(us: str, them: str) -> list[Series]:
    """Every series of three or five between the two teams, latest first. Nobody runs out of champions in a single game, and
    on the first day in the data there was nothing to plan with yet."""
    store = get_store()
    met = [s for s in store.series.values()
           if best_of(s) > 1 and (games := played(s)) and {games[0].blue, games[0].red} == {us, them} and store.first_date < morning(s)]
    return sorted(met, key=lambda s: s.scheduled, reverse=True)


def morning(series: Series) -> datetime:
    """The start of the day it was played. A few series scheduled for midnight began an hour before it. Going by the schedule,
    the model would know their first games already."""
    began = min([series.scheduled, *(g.started_at for g in series.games)])
    return datetime(began.year, began.month, began.day, tzinfo=timezone.utc)


def look_back(model: DraftModel, series: Series, us: str, them: str, runs: int = planner.RUNS) -> dict:
    """One series: the plan as of that morning, and what became of it. `model` must only know earlier days."""
    games, length = played(series), best_of(series)
    model = model.with_rosters({t: {p.role: p.player_id for p in games[0].picks if p.team_id == t and p.role} for t in (us, them)})
    plan = planner.plan(model, us, them, best_of=length, runs=runs)
    targets, forecast = {t["role"]: t for t in plan["targets"]}, plan["boards"]["none"]["off"][1]
    players = [_player(model, games, us, them, r, targets.get(role), [f[r] for f in forecast]) for r, role in enumerate(ROLES)]
    call = targets and plan["targets"][0]["role"]
    if call:
        named = players[ROLES.index(call)]
        for strength, key in ((None, "took_normal"), ("lean", "took_lean")):
            lean = planner.make_lean(model, them, list(range(length)), length, call if strength else None)
            sim = simulate(model, us, them, length, runs // 2, seed=11, lean=lean)
            theirs = model.comfort(them)[ROLES.index(call)][sim.played[0, :len(games)]]  # (games, runs, our five picks)
            named[key] = round(float(theirs.sum((0, 2)).mean()), 1)
    return {"series_id": series.series_id, "date": morning(series).date().isoformat(), "event": series.event, "stage": series.stage,
            "best_of": length, "score": [series.wins(us), series.wins(them)], "late": plan["late"], "call": call or None,
            "players": players}


def _player(model: DraftModel, games: list[Game], us: str, them: str, r: int, target: dict | None, forecast: list[float]) -> dict:
    """What we took from one of their players, game by game, and whether they were off comfort."""
    role, comfort, rows = ROLES[r], model.comfort(them)[r], []
    pid = model.lineup[them].get(role)

    def theirs(champion: str) -> bool:
        return champion in model.cidx and bool(comfort[model.cidx[champion]])
    for g, said in zip(games, forecast):
        pick = next((p for p in g.picks if p.team_id == them and p.role == role), None)
        same = target is not None and pick is not None and pick.player_id == pid  # a stand-in has a pool of their own
        rows.append({"champion": pick.champion if pick else None, "off": not theirs(pick.champion) if same else None,
                     "said": said if same else None, "took": [p.champion for p in g.picks if p.team_id == us and theirs(p.champion)]})
    return {"role": role, "player": model.player_name.get(pid or ""), "pool": int(np.count_nonzero(comfort)),
            "normal": target and target["normal"], "lean": target and target["lean"], "games": rows}


def report(us: str, them: str, season: int | None = None) -> dict:
    """The meetings of one season (the latest unless asked otherwise), and how the calls turned out."""
    seasons = sorted({s.scheduled.year for s in history(us, them)}, reverse=True)
    season = season if season in seasons else next(iter(seasons), None)
    rows = _season(us, them, season)
    return {"seasons": seasons, "season": season, "meetings": rows, "summary": summary(rows)}


@lru_cache(maxsize=64)
def _season(us: str, them: str, season: int | None) -> list[dict]:
    return [look_back(get_model(get_store(), morning(s)), s, us, them) for s in history(us, them) if s.scheduled.year == season]


def summary(rows: list[dict]) -> dict | None:
    """The named player against the other four in the games where Fearless bites, and how many champions we took from them.

    Forecasts are compared game by game. The average over games 3 to 5 would look too high: most series end sooner.
    """
    late: dict[bool, list[tuple[bool, float]]] = {True: [], False: []}
    taken = []
    for m in (m for m in rows if m["call"]):
        for p in m["players"]:
            named = p["role"] == m["call"]
            late[named] += [(g["off"], g["said"]) for n, g in enumerate(p["games"], 1) if n in m["late"] and g["off"] is not None]
            if named:
                taken.append((sum(len(g["took"]) for g in p["games"]), p["took_normal"], p["took_lean"]))
    if not taken:
        return None
    out = {name: {"off": sum(off for off, _ in late[key]), "of": len(late[key]),
                  "said": round(float(np.mean([said for _, said in late[key]])), 3) if late[key] else None}
           for name, key in (("named", True), ("others", False))}
    return out | dict(zip(("took", "took_normal", "took_lean"), np.mean(taken, axis=0).round(1).tolist()))
