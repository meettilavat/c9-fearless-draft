"""HTTP API and static web app.  Run:  uv run fearless serve   (then open http://localhost:8000)

The server keeps no user data. Line-up edits, pool ratings, plans and drafts live in the browser and are sent along
with each request, so several people can use one server without touching each other's work.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import planner, rosters, scouting
from .config import DEMO, PROJECT_ROOT, RESULTS_PATH, ROLES
from .data import DRAFT_ORDER, get_store
from .draft import COMFORT_GAMES, DraftModel, DraftState, fearless_locks_before, get_model, state_from_game
from .rosters import Edits
from .simulate import off_comfort, simulate

WEB_DIST = PROJECT_ROOT / "web" / "dist"

app = FastAPI(title="Fearless", version="2.0")


def model_for(edits: Edits | None = None) -> DraftModel:
    model, _ = rosters.live()
    return rosters.apply_edits(model, edits) if edits else model


def check_teams(model: DraftModel, *teams: str) -> None:
    for t in teams:
        if t not in model.lineup:
            raise HTTPException(404, f"No line-up for team {t!r}")


# ---- meta -----------------------------------------------------------------------------------------
@app.get("/api/meta")
def meta():
    s = get_store()
    m, reported = rosters.live()
    teams = []
    for tid, lineup in m.lineup.items():
        games = s.games_by_team.get(tid, [])
        teams.append({"id": tid, "name": m.team_name(tid), "league": games[-1].league if games else "LCS",
                      "games": len(games), "last_played": games[-1].started_at.date().isoformat() if games else None,
                      "roster": reported.get(tid),
                      "lineup": {r: {"id": lineup[r], "name": m.player_name.get(lineup[r], "?")} for r in ROLES if r in lineup}})
    # This season's teams first, then whoever played most recently.
    teams.sort(key=lambda t: (t["roster"] is None, -(datetime.fromisoformat(t["last_played"] or "2100-01-01").toordinal() // 60), t["name"]))
    us = s.find_team("Cloud9 Kia") or teams[0]["id"]
    them = s.find_team("LYON") or next(t["id"] for t in teams if t["id"] != us)
    champions = [{"name": c, "roles": {r: round(float(m.role_dist[k, i]), 3) for k, r in enumerate(ROLES)},
                  "presence": round(float(m.presence[i]), 3), "games": m.meta_games[c], "wins": m.meta_wins[c]}
                 for i, c in enumerate(m.champions)]
    people = [{"id": p, "name": n, "role": m.player_role[p].most_common(1)[0][0], "games": m.player_role[p].total(),
               "team": s.team_name(m.player_team.get(p))} for p, n in m.player_name.items() if m.player_role.get(p)]
    season = [g for g in s.valid_games if g.complete_draft and g.started_at.date().isoformat() >= scouting.SEASON_START]
    return {"teams": teams, "us": us, "them": them, "champions": champions,
            "players": sorted(people, key=lambda p: p["name"].lower()),
            "draft_order": [{"action": a, "who": w} for a, w in DRAFT_ORDER], "comfort_games": COMFORT_GAMES,
            "season": {"games": len(season), "blue_wins": sum(g.winner == g.blue for g in season),
                       "first_wins": sum(g.side_of(g.winner) == g.first_side for g in season)},
            "data": {"games": len(s.valid_games), "series": len(s.series), "patch": m.latest_patch, "demo": DEMO,
                     "from": s.valid_games[0].started_at.date().isoformat(), "to": s.latest_date.date().isoformat()}}


@app.get("/api/players/{player_id}")
def player(player_id: str):
    """Everything a player has brought to stage in the data, before any edits. Unknown players have an empty pool."""
    m, _ = rosters.live()
    roles = m.player_role.get(player_id)
    return {"id": player_id, "usual": roles.most_common(1)[0][0] if roles else None,
            "stage_games": roles.total() if roles else 0,
            "last_team": get_store().team_name(m.player_team[player_id]) if player_id in m.player_team else None,
            "champions": [{"champion": e.champion, "games": e.games, "wins": e.wins} for e in m.pool(player_id) if e.games]}


# ---- scouting ---------------------------------------------------------------------------------------
class ScoutRequest(BaseModel):
    team: str
    last: int | None = None
    edits: Edits = Field(default_factory=Edits)


@app.post("/api/scout")
def scout(req: ScoutRequest):
    m = model_for(req.edits)
    check_teams(m, req.team)
    return scouting.report(get_store(), m, req.team, rosters.live()[1].get(req.team), req.last)


# ---- series plan ------------------------------------------------------------------------------------
class PlayedGame(BaseModel):
    us: list[str]  # the five champions each team picked
    them: list[str]


class PlanRequest(BaseModel):
    us: str
    them: str
    best_of: int = Field(5, ge=1, le=5)
    played: list[PlayedGame] = Field(default_factory=list, max_length=5)
    wants: dict[int, dict[str, list[str]]] = Field(default_factory=dict)  # game number -> {"pick": [...], "ban": [...]}
    first: str | None = None  # who picks first in the next game, if known: "us" or "them"
    edits: Edits = Field(default_factory=Edits)


_PLANS: OrderedDict[str, dict] = OrderedDict()


@app.post("/api/plan")
def series_plan(req: PlanRequest):
    if len(req.played) >= req.best_of:
        raise HTTPException(400, "The series is over")
    if req.us == req.them:
        raise HTTPException(400, "Pick two different teams")
    key = req.model_dump_json()
    if key not in _PLANS:
        m = model_for(req.edits)
        check_teams(m, req.us, req.them)
        gone = {c for g in req.played for c in (*g.us, *g.them)}
        _PLANS[key] = planner.plan(m, req.us, req.them, req.best_of, len(req.played), gone,
                                   {g - 1: w for g, w in req.wants.items()}, req.first)
        _PLANS[key]["played"] = [{who: {r: c for c, r in m.assign_roles(team, picks).items()}
                                  for who, team, picks in (("us", req.us, g.us), ("them", req.them, g.them))}
                                 for g in req.played]
        while len(_PLANS) > 64:
            _PLANS.popitem(last=False)
    _PLANS.move_to_end(key)
    return _PLANS[key]


# ---- live draft -------------------------------------------------------------------------------------
class Action(BaseModel):
    action: str
    side: str
    champion: str


class DraftRequest(BaseModel):
    us: str
    them: str
    us_side: str = "blue"
    first_side: str = "blue"
    actions: list[Action] = Field(default_factory=list, max_length=len(DRAFT_ORDER))
    locked: list[str] = Field(default_factory=list)  # Fearless: picked in earlier games of the series
    planned: list[str] = Field(default_factory=list, max_length=20)  # what the coach wants to do with this turn
    edits: Edits = Field(default_factory=Edits)


@app.post("/api/draft")
def draft(req: DraftRequest):
    m = model_for(req.edits)
    check_teams(m, req.us, req.them)
    blue, red = (req.us, req.them) if req.us_side == "blue" else (req.them, req.us)
    state = DraftState(blue, red, [(a.action, a.side, a.champion) for a in req.actions], set(req.locked), req.first_side)
    gone = set(req.locked) | {a.champion for a in req.actions}
    return {**m.advise(state, req.us_side, planned=tuple(req.planned)), "pools": {"us": m.pools(req.us, gone), "them": m.pools(req.them, gone)},
            "roles": {side: m.assign_roles(state.team_for(side), state.picks(side)) for side in ("blue", "red")}}


# ---- proof: real series, and the backtest --------------------------------------------------------------
@app.get("/api/series")
def series_list(team: str | None = None, limit: int = 60):
    s, rows = get_store(), []
    for sr in sorted(s.series.values(), key=lambda x: x.scheduled, reverse=True):
        games = [g for g in sr.games if g.valid and g.complete_draft]
        if not games or (team and team not in (games[0].blue, games[0].red)):
            continue
        a, b = sorted((games[0].blue, games[0].red), key=lambda t: t != team)
        rows.append({"series_id": sr.series_id, "date": sr.scheduled.date().isoformat(), "event": sr.event, "stage": sr.stage,
                     "games": len(games), "teams": [s.team_name(a), s.team_name(b)], "score": [sr.wins(a), sr.wins(b)]})
        if len(rows) >= limit:
            break
    return rows


@app.get("/api/series/{series_id}")
def replay(series_id: str):
    """A real series, step by step, next to what the model said knowing only earlier days."""
    s = get_store()
    sr = s.series.get(series_id)
    games = [g for g in sr.games if g.valid and g.complete_draft] if sr else []
    if not games:
        raise HTTPException(404, "Unknown series")
    day = datetime(sr.scheduled.year, sr.scheduled.month, sr.scheduled.day, tzinfo=timezone.utc)
    teams = (games[0].blue, games[0].red)
    lineups = {t: {p.role: p.player_id for p in games[0].picks if p.team_id == t and p.role} for t in teams}
    m = get_model(s, day).with_rosters(lineups)
    sim = simulate(m, *teams, games=len(games), runs=300, seed=5)
    said = {t: off_comfort(m, t, sim.played[i]).mean(1) for i, t in enumerate(teams)}
    out = []
    for n, g in enumerate(games):
        locks, steps = fearless_locks_before(s, g), []
        for k, d in enumerate(g.draft):
            preds = m.predict(state_from_game(g, k, locks), top=300)
            rank = next((i + 1 for i, (c, _) in enumerate(preds) if c == d.champion), None)
            steps.append({"action": d.action, "side": g.side_of(d.team_id), "champion": d.champion, "rank": rank,
                          "top": [{"champion": c, "probability": round(p, 3)} for c, p in preds[:5]]})
        played = []
        for p in g.picks:
            if p.role:
                r, t = ROLES.index(p.role), p.team_id
                e = m.player_pool.get(p.player_id, {}).get(p.champion)
                played.append({"side": g.side_of(t), "role": p.role, "player": p.player, "champion": p.champion,
                               "games_before": e.games if e else 0, "off": not e or e.games < COMFORT_GAMES,
                               "said": round(float(said[t][n][r]), 3) if t in said and m.view(t).known[r] else None})
        out.append({"number": g.number, "patch": g.patch, "blue": s.team_name(g.blue), "red": s.team_name(g.red),
                    "first_side": g.first_side, "winner": g.side_of(g.winner), "minutes": round((g.duration_s or 0) / 60),
                    "locked": sorted(locks), "steps": steps, "played": played,
                    "gold": [{"minute": x, "blue_lead": round(v)} for x in range(0, 61, 2)
                             if (v := g.gold_diff_at(g.blue, x * 60)) is not None]})
    ranks = [st["rank"] or 999 for g in out for st in g["steps"]]
    return {"series_id": series_id, "event": sr.event, "stage": sr.stage, "date": sr.scheduled.date().isoformat(),
            "teams": [s.team_name(t) for t in teams], "score": [sr.wins(t) for t in teams], "games": out,
            "actions": len(ranks), "top1": sum(r <= 1 for r in ranks), "top5": sum(r <= 5 for r in ranks)}


@app.get("/api/proof")
def proof():
    """Results on real matches, also when the app runs on made-up data."""
    return json.loads(RESULTS_PATH.read_text(encoding="utf-8"))


# ---- static web app -----------------------------------------------------------------------------------
if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = WEB_DIST / path
        if path and f.is_file() and WEB_DIST in f.resolve().parents:
            return FileResponse(f)
        if path.startswith("api/"):
            raise HTTPException(404, "Unknown endpoint")
        return FileResponse(WEB_DIST / "index.html")
