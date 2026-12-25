"""The whole league at a glance: where would each team break if we met it, and where do we?

A row is the Plan page's own answer for one opponent, cut down to a line, so the two always say the same. Our own row turns
that around: how far could the others push each of our players, on average?
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import timedelta
from statistics import mean

from .data import Store
from .draft import DraftModel

SEASON = timedelta(days=150)  # who was knocked out before the last split is still in the league, who left after last season isn't
SPLIT_GAMES = 15  # guests and national teams play fewer
OUR_RUNS = 500  # simulated series per opponent for our own row. It averages them all, so it's as exact as the others


def rivals(store: Store, model: DraftModel, reported: dict[str, dict], us: str) -> dict:
    """Our league and the other teams that are in it now, the one with the smallest champion pool first.

    Those are the reported line-ups for a new season where we have them, and otherwise whoever played there this season. So
    teams that folded, changed their name or only came to a promotion tournament aren't in it. A team that isn't in a league
    itself has no rivals.
    """
    league, season = store.team_league(us), next((r["season"] for r in reported.values()), "")  # such as "LCS 2027"
    if us in reported or (league and season.startswith(f"{league} ")):
        league, teams = season.split()[0], set(reported)
    else:
        season = None
        games = [g for g in store.valid_games if g.league_now == league and "promotion" not in g.event.lower()]
        played = Counter(t for g in games for t in (g.blue, g.red))
        lately = {t for g in games if g.started_at > games[-1].started_at - SEASON for t in (g.blue, g.red)}
        teams = {t for t in lately if played[t] >= SPLIT_GAMES and store.team_league(t) == league}

    def smallest_pool(team: str) -> tuple:
        pools = model.comfort(team).sum(1)[model.view(team).known]
        return (int(pools.min()), int(pools.sum())) if len(pools) else (len(model.champions), 0), model.team_name(team)
    others = sorted(teams - {us}, key=smallest_pool) if us in teams else []
    return {"league": league, "season": season, "teams": [{"id": t, "name": model.team_name(t)} for t in others]}


def row(plan: dict) -> dict:
    """A plan in one line: how often each of their players is off comfort late in the series if we go after them, the most
    exposed first, and which of that player's champions we take. `best` is whom the plan itself suggests: the one our drafting
    changes most, which is somebody else if the most exposed would run out anyway."""
    them = plan["teams"][1]
    who = {p["role"]: {"player": p["player"], "stage_games": p["stage_games"]} for p in them["players"]}
    targets = sorted(plan["targets"], key=lambda t: -t["lean"])
    return {"team": {"id": them["id"], "name": them["name"]}, "late": plan["late"], "runs": plan["runs"],
            "targets": [{"role": t["role"], **who[t["role"]], "normal": t["normal"], "lean": t["lean"]} for t in targets],
            "best": plan["targets"][0]["role"] if targets else None,
            "take": [c["champion"] for t in targets[:1] for c in t["order"][:3]],
            "unknown": [{"role": p["role"], "player": p["player"]} for p in them["players"] if not p["known"]]}


def ours(rows: Iterable[dict]) -> dict:
    """How far the rest of the league could push each of our players, the most exposed first, as on the Practice page. `rows`
    are the opponents' plans against us. Whom each of them would choose is often a close call, so that isn't counted."""
    rows = [r for r in rows if r["targets"]]
    everyone = [t for r in rows for t in r["targets"]]
    players = []
    for role in {t["role"]: 0 for t in everyone}:
        mine = [t for t in everyone if t["role"] == role]
        players.append({"role": role, "player": mine[0]["player"], "stage_games": mine[0]["stage_games"],
                        **{k: round(mean(t[k] for t in mine), 3) for k in ("normal", "lean")}})
    players.sort(key=lambda p: -p["lean"])
    return {"opponents": len(rows), "late": rows[0]["late"] if rows else [], "players": players}
