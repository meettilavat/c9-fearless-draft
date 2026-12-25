"""HTTP API and static web app.  Run:  uv run fearless serve   (then open http://localhost:8000)

The server writes no user data to disk. Line-up edits, pool ratings, plans and drafts live in the browser and are sent along
with each request, so several people can use one server without touching each other's work.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import counter, follow, league, lookahead, meetings, planner, practice, rosters, scouting
from .config import DEMO, PROJECT_ROOT, ROLES, SOURCE, shipped
from .data import DRAFT_ORDER, Game, Series, Store, get_store
from .draft import (COMFORT_GAMES, DraftModel, DraftState, ban_memory, bans_before, fearless_locks_before, get_model,
                    state_from_game)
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
        games, league = s.games_by_team.get(tid, []), s.team_league(tid)
        if tid not in reported:
            # National teams have no league. In the public record, some teams only tried to get into one and some are gone.
            # The licensed data ends at a different time in each league, so it can't tell.
            lately = [g for g in games if g.league == league and "Promotion" not in g.event and s.latest_date - g.started_at < timedelta(days=200)]
            if not league or (SOURCE == "public" and not lately):
                continue
        teams.append({"id": tid, "name": m.team_name(tid), "league": league or "LCS",
                      "games": len(games), "last_played": games[-1].started_at.date().isoformat() if games else None,
                      "roster": reported.get(tid),
                      "lineup": {r: {"id": lineup[r], "name": m.player_name.get(lineup[r], "?")} for r in ROLES if r in lineup}})
    # This season's teams first, then whoever played most recently.
    teams.sort(key=lambda t: (t["roster"] is None, -(datetime.fromisoformat(t["last_played"] or "2100-01-01").toordinal() // 60), t["name"]))
    us = s.find_team("Cloud9 Kia") or s.find_team("Cloud9") or teams[0]["id"]  # as each source calls them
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
            "data": {"games": len(s.valid_games), "series": len(s.series), "patch": m.latest_patch, "demo": DEMO, "source": SOURCE,
                     "from": s.valid_games[0].started_at.date().isoformat(), "to": s.latest_date.date().isoformat()}}


@app.get("/api/players/{player_id}")
def player(player_id: str):
    """Everything a player has brought to stage in the data, before any edits. Unknown players have an empty pool."""
    m, _ = rosters.live()
    roles = m.player_role.get(player_id)
    return {"id": player_id, "usual": roles.most_common(1)[0][0] if roles else None,
            "roles": [r for r in ROLES if roles and roles[r]], "stage_games": roles.total() if roles else 0,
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


class LeagueRequest(BaseModel):
    us: str
    best_of: int = Field(5, ge=1, le=5)
    edits: Edits = Field(default_factory=Edits)


class LeagueRow(LeagueRequest):
    them: str


@app.post("/api/league")
def our_league(req: LeagueRequest):
    """Who else is in our league now. It's quick, so a page can show the teams while it asks for their rows."""
    m = model_for(req.edits)
    check_teams(m, req.us)
    return league.rivals(get_store(), m, rosters.live()[1], req.us)


@app.post("/api/league/row")
def league_row(req: LeagueRow):
    """One opponent in a line: who runs out first if we go after them. The plan itself is ready after this."""
    return league.row(series_plan(PlanRequest(**dict(req))))


@app.post("/api/league/ours")
def our_own_row(req: LeagueRequest):
    """The other way round: how far could the rest of the league push each of our players?"""
    m, others = model_for(req.edits), our_league(req)["teams"]
    off = set(req.edits.disabled)
    return league.ours(league.row(planner.plan(m, t["id"], req.us, req.best_of, gone=off, runs=league.OUR_RUNS)) for t in others)


# ---- series plan ------------------------------------------------------------------------------------
class Bans(BaseModel):
    """What each team banned in one game."""
    us: list[str] = Field(default_factory=list)
    them: list[str] = Field(default_factory=list)


def memory_of(us: str, them: str, games: list[Bans]) -> dict[str, dict[str, float]]:
    """The bans of earlier games, oldest first, as the model wants them: teams often repeat a ban."""
    return ban_memory({us: bans.us, them: bans.them} for bans in games)


class PlayedGame(BaseModel):
    us: list[str] = Field(max_length=5)  # the champions each team picked
    them: list[str] = Field(max_length=5)
    bans: Bans = Field(default_factory=Bans)


class PlanRequest(BaseModel):
    us: str
    them: str
    best_of: int = Field(5, ge=1, le=5)
    played: list[PlayedGame] = Field(default_factory=list, max_length=5)
    wants: dict[int, dict[str, list[str]]] = Field(default_factory=dict)  # game number -> {"pick": [...], "ban": [...]}
    first: str | None = None  # who picks first in the next game, if known: "us" or "them"
    edits: Edits = Field(default_factory=Edits)

    @property
    def gone(self) -> set[str]:
        """What neither team can take any more: picked in an earlier game, or disabled."""
        return {c for g in self.played for c in (*g.us, *g.them)}.union(self.edits.disabled)

    @property
    def plans(self) -> planner.Wants:
        """What the coach wants, with the games counted from 0 as the planner does."""
        return {g - 1: w for g, w in self.wants.items()}

    def so_far(self) -> dict:
        """What earlier games mean for the next ones, the way the planner and the simulator take it."""
        return {"best_of": self.best_of, "gone": self.gone, "past_bans": memory_of(self.us, self.them, [g.bans for g in self.played])}


Position = Literal["top", "jungle", "mid", "bot", "support"]


class TargetRequest(PlanRequest):
    role: Position | None = None  # the opposing player we go after
    strength: Literal["lean", "commit"] = "lean"


def model_of(req: PlanRequest) -> DraftModel:
    """The model with the coach's changes, as long as these two still have a game to play."""
    if len(req.played) >= req.best_of:
        raise HTTPException(400, "The series is over")
    if req.us == req.them:
        raise HTTPException(400, "Pick two different teams")
    m = model_for(req.edits)
    check_teams(m, req.us, req.them)
    return m


_ANSWERS: OrderedDict[str, Any] = OrderedDict()


def answer(question: str, req: PlanRequest, work: Callable[[DraftModel], Any]) -> Any:
    """Playing out series takes a moment, so the last answers are kept."""
    key = question + req.model_dump_json()
    if key not in _ANSWERS:
        _ANSWERS[key] = work(model_of(req))
        while len(_ANSWERS) > 128:
            _ANSWERS.popitem(last=False)
    _ANSWERS.move_to_end(key)
    return _ANSWERS[key]


@app.post("/api/plan")
def series_plan(req: PlanRequest):
    def work(m: DraftModel) -> dict:
        plan = planner.plan(m, req.us, req.them, games_played=len(req.played), wants=req.plans, first=req.first, **req.so_far())
        return plan | {"played": [{who: {r: c for c, r in m.assign_roles(team, picks).items()}
                                   for who, team, picks in (("us", req.us, g.us), ("them", req.them, g.them))} for g in req.played]}
    return answer("plan", req, work)


# ---- practice, and what they can do about our plan ------------------------------------------------------
@app.post("/api/practice")
def what_to_practice(req: PlanRequest):
    """Who can they run out of champions on our side, and which new champion would help most?"""
    ruled_out = {player: {c for c, level in levels.items() if level == "off"} for player, levels in req.edits.pools.items()}
    return answer("practice", req, lambda m: practice.report(m, req.us, req.them, games_played=len(req.played), first=req.first,
                                                             ruled_out=ruled_out, **req.so_far()))


class CounterRequest(TargetRequest):
    role: Position


@app.post("/api/counter")
def what_if_they_see_it_coming(req: CounterRequest):
    """What is left of the plan if the other team answers it, and what we can do then."""
    def work(m: DraftModel) -> dict:
        if not m.view(req.them).known[ROLES.index(req.role)]:
            raise HTTPException(400, "We don't know what that player can play yet")
        return counter.answered(m, req.us, req.them, req.role, req.strength, games_played=len(req.played), wants=req.plans, first=req.first,
                                **req.so_far())
    return answer("counter", req, work)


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
    bans_before: list[Bans] = Field(default_factory=list, max_length=5)  # the bans of those games, oldest first
    planned: list[str] = Field(default_factory=list, max_length=20)  # what the coach wants to do with this turn
    edits: Edits = Field(default_factory=Edits)
    seed: int | None = Field(None, ge=0, lt=2**32)  # set when the other team drafts by itself: the luck it draws with

    @property
    def gone(self) -> set[str]:
        """What neither team can take in this game, whatever happens in the draft."""
        return {*self.locked, *self.edits.disabled}


@app.post("/api/draft")
def draft(req: DraftRequest):
    m = model_for(req.edits)
    check_teams(m, req.us, req.them)
    blue, red = (req.us, req.them) if req.us_side == "blue" else (req.them, req.us)
    state = DraftState(blue, red, [(a.action, a.side, a.champion) for a in req.actions], req.gone, req.first_side,
                       memory_of(req.us, req.them, req.bans_before), len(req.bans_before))
    gone = req.gone | {a.champion for a in req.actions}
    advice = {**m.advise(state, req.us_side, planned=tuple(req.planned)), "pools": {"us": m.pools(req.us, gone), "them": m.pools(req.them, gone)},
              "roles": {side: m.assign_roles(state.team_for(side), state.picks(side)) for side in ("blue", "red")}}
    if req.seed is not None and advice["turn"] and not advice["turn"]["ours"]:
        advice["reply"] = lookahead.reply(m, state, req.seed, len(req.bans_before))
    return advice


class AheadRequest(CounterRequest):
    begins: Literal["us", "them"]  # who opens this draft. `first` is what the plan knew about that before
    drafted: list[str] = Field(default_factory=list, max_length=len(DRAFT_ORDER))  # the draft so far, "" for a missed ban
    champions: list[str] = Field(max_length=5)  # what we could pick or ban now
    rank: bool = False  # the best first, for when the plan's champion for this game is gone


@app.post("/api/lookahead")
def look_ahead(req: AheadRequest):
    """What each of these champions does to the rest of the series if we pick, or ban, it now."""
    m, plan = model_of(req), PlanRequest(**{name: getattr(req, name) for name in PlanRequest.model_fields})
    # The target's champions in the plan's order. That's the same for the whole draft.
    theirs = answer(f"pool, {req.role}", plan, lambda m: lookahead.pool(m, req.us, req.them, req.role, games_played=len(req.played),
                                                                       wants=req.plans, first=req.first, **req.so_far()))
    return lookahead.ahead(m, req.us, req.them, theirs, req.role, req.drafted, req.begins, req.champions, req.strength,
                           games_played=len(req.played), wants=req.plans, rank=req.rank, **req.so_far())


@app.post("/api/review")
def look_back(req: TargetRequest):
    """What the last finished draft did to the target, and who ended up off comfort."""
    if not req.played:
        raise HTTPException(400, "No game has been drafted yet")
    m = model_for(req.edits)
    check_teams(m, req.us, req.them)
    return lookahead.review(m, req.us, req.them, [{"us": g.us, "them": g.them} for g in req.played], req.role, req.strength,
                            wants=req.plans, first=req.first, **req.so_far())


# ---- following a series -------------------------------------------------------------------------------
@app.get("/api/follow/{series_id}")
def follow_series(series_id: str, us: str | None = None, them: str | None = None, after: int = Query(0, ge=0)):
    """A series from its match feed, as server-sent events: what the app expects before every pick and ban, what
    happened, and after each draft the plan for the next game. `after` is the last event a page already has."""
    s = get_store()
    if not drafts_of(s, s.series.get(series_id)):
        raise HTTPException(404, "Unknown series")
    told = follow.messages(follow.source(s, series_id), s, series_id, us, them, after)
    return StreamingResponse(follow.stream(told), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


# ---- proof: real series, and the backtest --------------------------------------------------------------
def drafts_of(s: Store, sr: Series | None) -> list[Game]:
    """The games of a series with a complete draft. None on the first day in the data, when the app had nothing to go by."""
    return [g for g in sr.games if g.valid and g.complete_draft] if sr and s.first_date < meetings.morning(sr) else []


@app.get("/api/series")
def series_list(team: str | None = None, limit: int = 60):
    s, rows = get_store(), []
    for sr in sorted(s.series.values(), key=lambda x: x.scheduled, reverse=True):
        games = drafts_of(s, sr)
        if not games or (team and team not in (games[0].blue, games[0].red)):
            continue
        a, b = sorted((games[0].blue, games[0].red), key=lambda t: t != team)
        rows.append({"series_id": sr.series_id, "date": meetings.morning(sr).date().isoformat(), "event": sr.event, "stage": sr.stage,
                     "games": len(games), "teams": [s.team_name(a), s.team_name(b)], "score": [sr.wins(a), sr.wins(b)]})
        if len(rows) >= limit:
            break
    return rows


@app.get("/api/series/{series_id}")
def replay(series_id: str):
    """A real series, step by step, next to what the model said knowing only earlier days."""
    s = get_store()
    sr = s.series.get(series_id)
    games = drafts_of(s, sr)
    if not games:
        raise HTTPException(404, "Unknown series")
    teams = (games[0].blue, games[0].red)
    lineups = {t: {p.role: p.player_id for p in games[0].picks if p.team_id == t and p.role} for t in teams}
    m = get_model(s, meetings.morning(sr)).with_rosters(lineups)
    sim = simulate(m, *teams, games=games[-1].number, runs=planner.RUNS, seed=5)
    said = {t: off_comfort(m, t, sim.played[i]).mean(1) for i, t in enumerate(teams)}
    out = []
    for g in games:
        locks, bans, steps = fearless_locks_before(s, g), bans_before(s, g), []
        for k, d in enumerate(g.draft):
            preds = m.predict(state_from_game(g, k, locks, bans), top=300)
            rank = next((i + 1 for i, (c, _) in enumerate(preds) if c == d.champion), None)
            steps.append({"action": d.action, "side": g.side_of(d.team_id), "champion": d.champion, "rank": rank,
                          "top": [{"champion": c, "probability": round(p, 3)} for c, p in preds[:5]]})
        played = []
        for p in g.picks:
            if p.role:
                r, t = ROLES.index(p.role), p.team_id
                e = m.player_pool.get(p.player_id, {}).get(p.champion)
                played.append({"side": g.side_of(t), "role": p.role, "player": p.player, "champion": p.champion,
                               "games_before": e.games if e else 0, "off": m.off_comfort(p.player_id, p.role, p.champion),
                               "said": round(float(said[t][g.number - 1][r]), 3) if p.player_id == lineups.get(t, {}).get(p.role) and m.view(t).known[r] else None})
        out.append({"number": g.number, "patch": g.patch, "blue": s.team_name(g.blue), "red": s.team_name(g.red),
                    "first_side": g.first_side, "winner": g.side_of(g.winner), "minutes": round((g.duration_s or 0) / 60),
                    "locked": sorted(locks), "steps": steps, "played": played})
    ranks = [st["rank"] or 999 for g in out for st in g["steps"]]
    return {"series_id": series_id, "event": sr.event, "stage": sr.stage, "date": meetings.morning(sr).date().isoformat(),
            "teams": [s.team_name(t) for t in teams], "score": [sr.wins(t) for t in teams], "games": out,
            "actions": len(ranks), "top1": sum(r <= 1 for r in ranks), "top5": sum(r <= 5 for r in ranks)}


def measured(name: str) -> dict:
    """What came out on the licensed matches, and under "public" on the public record. Both files ship with the app, so the
    answer is the same whichever matches it runs on."""
    first, again = (json.loads(shipped(name, source).read_text(encoding="utf-8")) for source in ("grid", "public"))
    return first | {"public": again}


@app.get("/api/proof")
def proof():
    """How often the app was right on real matches."""
    return measured("results")


# ---- evidence from real series, and past meetings of two teams ----------------------------------------
@app.get("/api/evidence")
def evidence():
    """What the other team's picks do to a player, measured on real series."""
    return measured("evidence")


@app.get("/api/meetings")
def past_meetings(us: str, them: str, season: int | None = None):
    """Every series between two teams in one season, with what the plan would have said that morning."""
    if us == them:
        raise HTTPException(400, "Pick two different teams")
    model = rosters.live()[0]  # it also knows the names of teams that are new to the data
    check_teams(model, us, them)
    return {"us": model.team_name(us), "them": model.team_name(them), **meetings.report(us, them, season)}


# ---- static web app -----------------------------------------------------------------------------------
if WEB_DIST.exists():
    PAGES = {f.relative_to(WEB_DIST).as_posix() for f in WEB_DIST.rglob("*") if f.is_file()}

    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path in PAGES:  # looked up and never opened to see: a path can name another computer
            return FileResponse(WEB_DIST / path)
        if path.startswith("api/"):
            raise HTTPException(404, "Unknown endpoint")
        return FileResponse(WEB_DIST / "index.html")
