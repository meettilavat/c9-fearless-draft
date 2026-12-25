"""Current line-ups and what newcomers can play, laid over what the first-division matches tell.

The data ends before the off-season, so new signings come from `rosters_2027.json` (public reports, with sources). A
newcomer's champions come from their second-division games where the data has them, and from a hand-typed pool otherwise.
Coaches can change any line-up or pool in the app. Those edits travel with each request and are never stored here.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import replace
from functools import lru_cache
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from pydantic import BaseModel, Field

from .config import DEMO, ROLES
from .draft import DraftModel, PoolEntry, get_model
from .data import get_store, parse_time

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


def with_second_division(model: DraftModel) -> DraftModel:
    """The model with what players did below the first division (see leaguepedia.py), which is where newcomers come from.

    These games count for what a player can play and for nothing else. They don't make a champion popular, and the
    models that learn or get checked never see them.
    """
    pools: dict[str, dict[str, PoolEntry]] = {}
    roles: dict[str, Counter] = {}
    names, teams = {}, {}
    for start, picks in groupby(model.store.second_division, key=itemgetter(0)):
        weight = 0.5 ** ((model.as_of - parse_time(start)).total_seconds() / 86400 / 120)  # as in DraftModel
        for _, team, role, pid, name, champion, won in picks:
            if pid not in pools:
                pools[pid] = {c: replace(e) for c, e in model.player_pool.get(pid, {}).items()}
                roles[pid] = Counter(model.player_role.get(pid))
            entry = pools[pid].setdefault(champion, PoolEntry(champion, 0, 0, 0.0))
            entry.games += 1
            entry.wins += won
            entry.weight += weight
            roles[pid][role] += 1
            names[pid], teams[pid] = name, team
    m = model.with_rosters({})
    m.player_pool = {**model.player_pool, **pools}
    m.player_role = {**model.player_role, **roles}
    m.player_name = {**names, **model.player_name}
    m.player_team = {**teams, **model.player_team}
    return m


def with_reported_rosters(model: DraftModel, path: Path = ROSTER_PATH) -> tuple[DraftModel, dict[str, dict]]:
    """The model with this season's line-ups, and per team where the line-up comes from. The file has every team of its
    league, so one that isn't in it and hasn't played since is out."""
    data, store = json.loads(path.read_text(encoding="utf-8")), model.store
    champs = {norm(c): c for c in model.champions}
    people: dict[str, list[str]] = defaultdict(list)
    for pid, name in model.player_name.items():
        people[norm(name)].append(pid)

    def known(name: str, role: str) -> str:
        """The player's id. Two can share a name, then it's the one with more games in this role."""
        return max(people[norm(name)], key=lambda pid: model.player_role.get(pid, Counter())[role], default=slug(name))

    def played_since(team: str) -> bool:
        games = store.games_by_team.get(team)
        return bool(games) and games[-1].started_at.date().isoformat() > data["checked"]

    ids = {team: next(filter(None, map(store.find_team, (team, *entry.get("also", [])))), slug(team)) for team, entry in data["teams"].items()}
    out = {t for t in model.lineup if t not in ids.values() and store.team_league(t) == data["season"].split()[0] and not played_since(t)}
    lineups, pools, names, teams, info, role_of = {}, {}, {}, {}, {}, {}
    for team, entry in data["teams"].items():
        tid = ids[team]
        role_of |= {player: role for role, player in entry["lineup"].items()}
        if played_since(tid):
            continue  # their last match knows better
        if tid.startswith("new:"):
            teams[tid] = team
        lineups[tid] = {}
        for role, player in entry["lineup"].items():
            pid = known(player, role)
            names.setdefault(pid, model.player_name.get(pid, player))
            lineups[tid][role] = pid
        before = set(model.lineup.get(tid, {}).values())
        info[tid] = {"season": data["season"], "status": entry["status"], "source": entry["source"],
                     "checked": data["checked"], "returning": sum(p in before for p in lineups[tid].values())}
    for player, entry in data["pools"].items():
        role = role_of.get(player, "")
        pid = known(player, role)
        seen = {} if model.role_swap(pid, role) else model.player_pool.get(pid, {})
        public = {champs[norm(c)]: n for c, n in entry["games"].items() if norm(c) in champs}
        if sum(e.games for e in seen.values()) >= sum(public.values()):
            continue  # the match data has at least as many games, and it knows when they were and who won
        # Public statistics and the match data overlap but neither has every game, so take the larger count of the two.
        pools[pid] = {}
        for c in {**public, **seen}:
            old = seen.get(c, PoolEntry(c, 0, 0, 0.0))
            games = max(public.get(c, 0), old.games)
            pools[pid][c] = PoolEntry(c, games, old.wins, float(games))
    m = model.with_rosters(lineups, pools, names, teams)
    m.lineup = {t: lineup for t, lineup in m.lineup.items() if t not in out}
    return m, info


@lru_cache(maxsize=1)
def live() -> tuple[DraftModel, dict[str, dict]]:
    model = with_second_division(get_model(get_store()))
    return (model, {}) if DEMO else with_reported_rosters(model)


def apply_edits(model: DraftModel, edits: Edits) -> DraftModel:
    if not edits.lineups and not edits.pools and not edits.disabled:
        return model
    names = {p: p[4:] for lu in edits.lineups.values() for p in lu.values() if p.startswith("new:")}
    m = model.with_rosters({t: {r: p for r, p in lu.items() if r in ROLES} for t, lu in edits.lineups.items()},
                           player_names={k: v for k, v in names.items() if k not in model.player_name})
    role_of = {p: r for lu in m.lineup.values() for r, p in lu.items()}
    # Somebody the coach has moved can still be in a line-up at their old place. The coach's word counts.
    role_of |= {p: r for lu in edits.lineups.values() for r, p in lu.items() if r in ROLES}
    # Champions nobody has brought to stage. All we know about them is who has them, and that says which role they play.
    new: dict[str, set[str]] = {}
    for pid, levels in edits.pools.items():
        for champ, level in levels.items():
            if champ not in m.cidx and LEVELS.get(level) and pid in role_of:
                new.setdefault(champ, set()).add(role_of[pid])
    m = m.with_champions(dict(list(new.items())[:MOST_NEW]), edits.disabled)
    # Who plays a champion where hardly anybody does knows better than the matches.
    m = m.with_roles((champ, role_of[pid]) for pid, levels in edits.pools.items() if pid in role_of
                     for champ, level in levels.items() if LEVELS.get(level) and champ in m.cidx)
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
