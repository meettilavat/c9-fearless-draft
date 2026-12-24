"""Infer each player's role (top/jungle/mid/bot/support) in every game.

GRID's `roles` field is empty and roster order is not role order, so roles are inferred:

* 2026 games carry role-quest items ("Top Lane Quest", "Jungle Quest", "Mid Lane Quest",
  "Support Quest"); when four of a team's five players hold one, those labels are ground truth
  and the fifth player is bot.
* Otherwise each team-game is solved jointly over all 5! role permutations, scoring:
  - farm stats: the jungler takes jungle camps (neutral minions), the support takes few lane minions;
  - a champion prior (how often each champion plays each role in the labelled games);
  - a player prior (the player's own role distribution, refined over a few passes).

Early-game map positions are deliberately not used: 2025 pro play was full of lane swaps,
which put bot duos in top lane during laning. Held-out accuracy is printed by the indexer.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import permutations

from .config import ROLES

W_STATS, W_CHAMP, W_PLAYER = 2.0, 1.0, 2.0
PASSES = 4


@dataclass(frozen=True)
class PlayerGame:
    game_id: str
    team_id: str
    player_id: str
    champion: str | None
    neutral_kills: int
    minion_kills: int
    quest_role: str | None  # role from a role-quest item, if any


def _labels(team: list[PlayerGame]) -> dict[str, str] | None:
    """Ground-truth roles when four players hold distinct quest items (the fifth is bot)."""
    labelled = {p.player_id: p.quest_role for p in team if p.quest_role}
    if len(team) == 5 and len(labelled) == 4 and len(set(labelled.values())) == 4 and "bot" not in labelled.values():
        return {p.player_id: labelled.get(p.player_id, "bot") for p in team}
    return None


def _solve(team, champ_prior, player_prior) -> dict[str, str]:
    max_neutral = max(p.neutral_kills for p in team) or 1
    max_minion = max(p.minion_kills for p in team) or 1

    def score(p: PlayerGame, role: str) -> float:
        s = 0.0
        if role == "jungle":
            s += W_STATS * p.neutral_kills / max_neutral
        elif role == "support":
            s += W_STATS * (1 - p.minion_kills / max_minion)
        s += W_CHAMP * champ_prior.get(p.champion, {}).get(role, 0.2)
        s += W_PLAYER * player_prior.get(p.player_id, {}).get(role, 0.2)
        return s

    table = [[score(p, r) for r in ROLES] for p in team]
    best = max(permutations(range(5)), key=lambda perm: sum(table[i][perm[i]] for i in range(5)))
    return {p.player_id: ROLES[best[i]] for i, p in enumerate(team)}


def infer_roles(player_games: list[PlayerGame], use_quests: bool = True) -> dict[tuple[str, str], str]:
    """Return {(game_id, player_id): role}. Teams that don't have exactly five players are skipped."""
    teams: dict[tuple[str, str], list[PlayerGame]] = defaultdict(list)
    for pg in player_games:
        teams[(pg.game_id, pg.team_id)].append(pg)

    labels = {k: lab for k, t in teams.items() if (lab := _labels(t))}
    counts: dict[str | None, Counter] = defaultdict(Counter)
    for k, lab in labels.items():
        for p in teams[k]:
            counts[p.champion][lab[p.player_id]] += 1
    champ_prior = {c: {r: (v[r] + 0.2) / (v.total() + 1.0) for r in ROLES} for c, v in counts.items()}

    player_prior: dict[str, dict[str, float]] = {}
    result: dict[tuple[str, str], str] = {}
    for _ in range(PASSES):
        result = {}
        for k, team in teams.items():
            if len(team) != 5:
                continue
            roles = labels[k] if use_quests and k in labels else _solve(team, champ_prior, player_prior)
            for pid, role in roles.items():
                result[(k[0], pid)] = role
        per_player: dict[str, Counter] = defaultdict(Counter)
        for (_, pid), role in result.items():
            per_player[pid][role] += 1
        player_prior = {pid: {r: c[r] / c.total() for r in ROLES} for pid, c in per_player.items()}
    return result


def holdout_accuracy(player_games: list[PlayerGame]) -> tuple[float, int]:
    """Accuracy of the no-quest solver against quest labels (how well 2025 games are labelled)."""
    blind = infer_roles(player_games, use_quests=False)
    teams: dict[tuple[str, str], list[PlayerGame]] = defaultdict(list)
    for pg in player_games:
        teams[(pg.game_id, pg.team_id)].append(pg)
    ok = total = 0
    for (gid, _), team in teams.items():
        if lab := _labels(team):
            for pid, role in lab.items():
                total += 1
                ok += blind.get((gid, pid)) == role
    return (ok / total if total else float("nan")), total
