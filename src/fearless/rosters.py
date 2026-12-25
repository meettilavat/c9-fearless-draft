"""Current line-ups and hand-entered champion pools, laid over what the match data knows.

The data ends in October 2026, so off-season signings come from `rosters_2027.json` (public reports, with sources).
Coaches can change any line-up or pool in the app. Those edits travel with each request and are never stored here.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from .config import DEMO, ROLES
from .draft import DraftModel, PoolEntry, get_model
from .data import get_store

ROSTER_PATH = Path(__file__).with_name("rosters_2027.json")
# What a coach's rating counts as, in stage games. Three or more games is a comfort champion.
LEVELS = {"main": 12, "ready": 4, "off": 0}
MOST_NEW = 60  # champions a request can add to those in the data. The simulator needs more memory for each one


class Edits(BaseModel):
    """Changes a coach made in the app."""
    lineups: dict[str, dict[str, str]] = Field(default_factory=dict)  # team id -> role -> player id or "new:Name"
    pools: dict[str, dict[str, str]] = Field(default_factory=dict)  # player id -> champion -> main | ready | off
    disabled: list[str] = Field(default_factory=list, max_length=40)  # champions Riot has taken out of pro play for now


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def slug(name: str) -> str:
    return "new:" + name.strip()


def player_index(model: DraftModel) -> dict[str, str]:
    """Normalised player name -> id. No two players in the data share a name."""
    return {norm(name): pid for pid, name in model.player_name.items()}


def with_reported_rosters(model: DraftModel, path: Path = ROSTER_PATH) -> tuple[DraftModel, dict[str, dict]]:
    """The model with this season's line-ups, and per team where the line-up comes from."""
    data = json.loads(path.read_text(encoding="utf-8"))
    ids, champs = player_index(model), {norm(c): c for c in model.champions}
    lineups, pools, names, teams, info, role_of = {}, {}, {}, {}, {}, {}
    for team, entry in data["teams"].items():
        tid = model.store.find_team(team) or slug(team)
        if tid.startswith("new:"):
            teams[tid] = team
        lineups[tid] = {}
        for role, player in entry["lineup"].items():
            pid = ids.get(norm(player)) or slug(player)
            names.setdefault(pid, model.player_name.get(pid, player))
            lineups[tid][role] = pid
            role_of[pid] = role
        before = set(model.lineup.get(tid, {}).values())
        info[tid] = {"season": data["season"], "status": entry["status"], "source": entry["source"],
                     "checked": data["checked"], "returning": sum(p in before for p in lineups[tid].values())}
    for player, entry in data["pools"].items():
        pid = ids.get(norm(player)) or slug(player)
        # Public statistics and the match data overlap but neither has every game, so take the larger count of the two.
        seen = {} if model.role_swap(pid, role_of.get(pid, "")) else model.player_pool.get(pid, {})
        public = {champs[norm(c)]: n for c, n in entry["games"].items() if norm(c) in champs}
        pools[pid] = {}
        for c in {**public, **seen}:
            old = seen.get(c, PoolEntry(c, 0, 0, 0.0))
            games = max(public.get(c, 0), old.games)
            pools[pid][c] = PoolEntry(c, games, old.wins, float(games))
    return model.with_rosters(lineups, pools, names, teams), info


@lru_cache(maxsize=1)
def live() -> tuple[DraftModel, dict[str, dict]]:
    model = get_model(get_store())
    return (model, {}) if DEMO else with_reported_rosters(model)


def apply_edits(model: DraftModel, edits: Edits) -> DraftModel:
    if not edits.lineups and not edits.pools and not edits.disabled:
        return model
    names = {p: p[4:] for lu in edits.lineups.values() for p in lu.values() if p.startswith("new:")}
    m = model.with_rosters({t: {r: p for r, p in lu.items() if r in ROLES} for t, lu in edits.lineups.items()},
                           player_names={k: v for k, v in names.items() if k not in model.player_name})
    role_of = {p: r for lu in m.lineup.values() for r, p in lu.items()}
    # Champions nobody has brought to stage. All we know about them is who has them, and that says which role they play.
    new: dict[str, set[str]] = {}
    for pid, levels in edits.pools.items():
        for champ, level in levels.items():
            if champ not in m.cidx and LEVELS.get(level) and pid in role_of:
                new.setdefault(champ, set()).add(role_of[pid])
    m = m.with_champions(dict(list(new.items())[:MOST_NEW]), edits.disabled)
    pools = {}
    for pid, levels in edits.pools.items():
        swapped = pid in role_of and m.role_swap(pid, role_of[pid])
        pool = {} if swapped else dict(m.player_pool.get(pid, {}))
        for champ, level in levels.items():
            games = LEVELS.get(level, 0)
            old = pool.get(champ, PoolEntry(champ, 0, 0, 0.0))
            if games == 0:
                pool.pop(champ, None)
            elif champ in m.cidx:
                pool[champ] = PoolEntry(champ, max(old.games, games), old.wins, max(old.weight, games * 0.8), old.stage_games)
        pools[pid] = pool
    return m.with_rosters({}, pools)
