"""Opponent scouting report: players and pools, draft habits, side and pick order, macro play and what stands out.

Every rate is shown next to the league over the same period. `standouts` only lists differences that are unlikely to be
noise (two standard errors or more), the strongest of each kind first, so a team with nothing unusual gets a short list.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from math import sqrt
from statistics import mean, stdev

from .config import ROLES
from .data import Game, Store
from .draft import COMFORT_GAMES, DraftModel
from .planner import players

SEASON_START = "2026-01-01"
MIN_SEASON_GAMES = 10
GOLD_LEAD = 1000

# key, label, kind (rate | gold | clock | number), what a higher value means for a coach
MACRO = [
    ("first_blood", "First blood", "rate"),
    ("first_grub", "First void grub", "rate"),
    ("herald", "Rift Herald", "rate"),
    ("first_dragon", "First dragon", "rate"),
    ("dragon_share", "Share of dragons", "rate"),
    ("first_tower", "First tower", "rate"),
    ("baron", "Takes a Baron", "rate"),
    ("gd10", "Gold at 10 min", "gold"),
    ("gd15", "Gold at 15 min", "gold"),
    ("duration", "Game length", "clock"),
    ("kills_per_min", "Kills per minute", "number"),
]


# ---- games ------------------------------------------------------------------------------------------
def team_games(store: Store, team: str, last: int | None = None) -> list[Game]:
    """This season's games; for teams without a 2026 season in the data, their last 40."""
    games = sorted((g for g in store.games_by_team.get(team, []) if g.picks), key=lambda g: g.started_at)
    season = [g for g in games if g.started_at.date().isoformat() >= SEASON_START]
    games = season if len(season) >= MIN_SEASON_GAMES else games[-40:]
    return games[-last:] if last else games


@lru_cache(maxsize=64)
def _league_games(store: Store, league: str, since: str, until: str) -> tuple[Game, ...]:
    return tuple(g for g in store.valid_games if g.league == league and since <= g.started_at.date().isoformat() <= until)


# ---- macro ------------------------------------------------------------------------------------------
def _first(g: Game, kind: str) -> str | None:
    return next((team for _, k, team, *_ in g.objectives if k == kind and team), None)


@lru_cache(maxsize=8192)
def _macro(store: Store, game_id: str, team: str) -> dict:
    g = store.games[game_id]
    mine, theirs = g.team_stats.get(team, {}), g.team_stats.get(g.opponent(team), {})
    dragons = (mine.get("dragons") or 0) + (theirs.get("dragons") or 0)
    scuttle = next((k for _, k, t, *_ in g.objectives if k.startswith("slayRiftScuttler") and t == team), None)
    minutes = (g.duration_s or 0) / 60

    def took(kind):
        t = _first(g, kind)
        return None if t is None else t == team
    return {
        "won": g.winner == team, "first_blood": took("kill"), "first_grub": took("slayVoidGrub"),
        "herald": took("slayRiftHerald"), "first_dragon": took("slayDragon"), "first_tower": took("destroyTower"),
        "dragon_share": (mine.get("dragons") or 0) / dragons if dragons else None,
        "baron": (mine.get("barons") or 0) > 0 if mine else None,
        "gd10": g.gold_diff_at(team, 600), "gd15": g.gold_diff_at(team, 900),
        "duration": minutes * 60 or None, "kills_per_min": (mine.get("kills") or 0) / minutes if minutes and mine else None,
        "scuttle_top": None if scuttle is None else scuttle.endswith("Top"),
    }


def _summary(rows: list[dict], key: str) -> tuple[float | None, float, int]:
    """(mean, standard error, number of games) of one metric."""
    v = [float(r[key]) for r in rows if r.get(key) is not None]
    if len(v) < 5:
        return None, 0.0, len(v)
    return mean(v), stdev(v) / sqrt(len(v)), len(v)


def macro_table(rows: list[dict], league_rows: list[dict]) -> list[dict]:
    out = []
    for key, label, kind in MACRO:
        value, se, n = _summary(rows, key)
        base, base_se, _ = _summary(league_rows, key)
        z = (value - base) / sqrt(se ** 2 + base_se ** 2) if value is not None and base is not None and se else 0.0
        out.append({"key": key, "label": label, "kind": kind, "value": value, "league": base, "se": se, "n": n,
                    "z": round(z, 2)})
    return out


# ---- draft habits -------------------------------------------------------------------------------------
def draft_habits(games: list[Game], team: str) -> dict:
    drafts = [g for g in games if g.complete_draft]
    picks, wins, bans, early_bans, against = Counter(), Counter(), Counter(), Counter(), Counter()
    opening = {"first": Counter(), "second": Counter()}
    order_games: Counter = Counter()
    roles: dict[str, Counter] = defaultdict(Counter)
    last_role: Counter = Counter()
    for g in drafts:
        role_of = {p.champion: p.role for p in g.picks if p.team_id == team}
        order = "first" if g.side_of(team) == g.first_side else "second"
        order_games[order] += 1
        mine = [d for d in g.draft if d.team_id == team and d.action == "pick"]
        for d in g.draft:
            if d.action == "ban":
                (bans if d.team_id == team else against)[d.champion] += 1
                if d.team_id == team and d.seq <= 6:
                    early_bans[d.champion] += 1
        for d in mine:
            picks[d.champion] += 1
            wins[d.champion] += g.winner == team
            if role_of.get(d.champion):
                roles[d.champion][role_of[d.champion]] += 1
        # With first pick a team opens with one champion, with second pick with two back to back.
        for d in mine[:1 if order == "first" else 2]:
            opening[order][d.champion] += 1
        if role_of.get(mine[-1].champion):
            last_role[role_of[mine[-1].champion]] += 1
    n = len(drafts) or 1

    def rows(counter: Counter, k: int, of: int = n) -> list[dict]:
        return [{"champion": c, "games": x, "rate": round(x / (of or 1), 3)} for c, x in counter.most_common(k)]
    flex = [{"champion": c, "roles": dict(r.most_common())} for c, r in roles.items() if len(r) > 1 and r.total() >= 4]
    return {
        "games": len(drafts),
        "picks": [{**r, "wins": wins[r["champion"]], "roles": list(roles[r["champion"]])} for r in rows(picks, 10)],
        "bans": rows(bans, 8), "early_bans": rows(early_bans, 6), "banned_against": rows(against, 8),
        "opening": {o: {"games": order_games[o], "champions": rows(opening[o], 5, order_games[o])} for o in opening},
        "last_pick_roles": {r: round(last_role[r] / n, 3) for r in ROLES},
        "flex": sorted(flex, key=lambda f: -sum(f["roles"].values()))[:5],
    }


def setups(games: list[Game], team: str | None) -> list[dict]:
    """Record for each combination of side and pick order. For a league, wins are counted for the listed side."""
    out = []
    for side in ("blue", "red"):
        for order in ("first", "second"):
            sel = [g for g in games if g.complete_draft and (order == "first") == (g.first_side == side)
                   and (team is None or g.side_of(team) == side)]
            out.append({"side": side, "order": order, "games": len(sel),
                        "wins": sum(g.winner == (g.blue if side == "blue" else g.red) for g in sel)})
    return out


# ---- Fearless behaviour ---------------------------------------------------------------------------------
@lru_cache(maxsize=2)
def _games_before(store: Store) -> dict[tuple[str, str], int]:
    """(game id, player id) -> stage games the player had on that champion before this game."""
    seen, out = Counter(), {}
    for g in store.valid_games:
        for p in g.picks:
            out[g.game_id, p.player_id] = seen[p.player_id, p.champion]
        for p in g.picks:
            seen[p.player_id, p.champion] += 1
    return out


def by_game_number(store: Store, games: list[Game], team: str | None) -> list[dict]:
    """How far into their pools teams go as a series gets longer."""
    before = _games_before(store)
    rows = defaultdict(lambda: Counter())
    for g in games:
        for p in g.picks:
            if team in (None, p.team_id):
                k = before[g.game_id, p.player_id]
                rows[min(g.number, 5)].update(picks=1, comfort=k >= COMFORT_GAMES, new=k == 0)
    return [{"game": n, "picks": r["picks"], "comfort": round(r["comfort"] / r["picks"], 3),
             "new": round(r["new"] / r["picks"], 3)} for n, r in sorted(rows.items())]


# ---- what stands out ------------------------------------------------------------------------------------
def _rate_z(k: int, n: int, base: float) -> float:
    return (k / n - base) / sqrt(max(base * (1 - base), 0.01) / n) if n else 0.0


def standouts(rep: dict, league_habits: dict, league_rows: list[dict], rows: list[dict]) -> list[dict]:
    """Facts worth telling a coach, each with the evidence behind it."""
    out: list[dict] = []

    def add(kind: str, z: float, text: str, detail: str) -> None:
        if abs(z) >= 2:
            out.append({"kind": kind, "z": round(abs(z), 1), "text": text, "detail": detail})

    for p in rep["players"]:
        if p["role_swap"]:
            other_role, n = p["usual"]
            add("player", 9, f"{p['player']} is new to {p['role']}.",
                f"All {n} of their stage games in the data are at {other_role}. Expect a pool nobody has seen.")
        elif not p["known"]:
            add("player", 5, f"{p['player']} is an unknown at {p['role']}.",
                "Fewer than three stage games on any champion in the data.")
        elif p["depth"] <= 6:
            add("player", 9 - p["depth"], f"{p['player']} has a thin pool at {p['role']}.",
                f"Only {p['depth']} champions with three or more stage games.")
    if not rows:
        return out

    for m in rep["macro"]:
        if m["value"] is None or m["league"] is None or m["key"] in ("duration", "dragon_share", "kills_per_min"):
            continue
        if m["kind"] == "rate":
            verb = "They usually take" if m["z"] > 0 else "They often give up"
            what = {"first_blood": "first blood", "first_grub": "the first void grub", "herald": "Rift Herald",
                    "first_dragon": "the first dragon", "first_tower": "the first tower", "baron": "Baron"}[m["key"]]
            add("macro", m["z"], f"{verb} {what}.", f"{m['value']:.0%} of games, league {m['league']:.0%}.")
        elif m["key"] == "gd15":
            add("macro", m["z"], "They are ahead by 15 minutes." if m["z"] > 0 else "They fall behind early.",
                f"{m['value']:+,.0f} gold at 15 minutes on average over {m['n']} games.")
    top = [r["scuttle_top"] for r in rows if r["scuttle_top"] is not None]
    if top:
        share = sum(top) / len(top)
        add("macro", _rate_z(sum(top), len(top), 0.5), f"Their first scuttle crab is usually {'top' if share > .5 else 'bot'} side.",
            f"{max(share, 1 - share):.0%} of {len(top)} games.")

    for key, text in (("bans", "They keep banning {}."), ("banned_against", "Opponents ban {} against them.")):
        for r in rep["draft"][key][:4]:
            base = league_habits["ban_rate"].get(r["champion"], 0.0)
            if r["rate"] >= 0.2:
                add("draft", _rate_z(r["games"], rep["draft"]["games"], base), text.format(r["champion"]),
                    f"{r['rate']:.0%} of games, league {base:.0%}.")
    last_pick = rep["draft"]["last_pick_roles"]
    for role, share in last_pick.items():
        base = league_habits["last_pick_roles"][role]
        saved = share >= 0.3 and share == max(last_pick.values())
        if share > base:
            text = f"They save their last pick for {role}." if saved else f"Their last pick goes to {role} more than usual."
            add("draft", _rate_z(round(share * rep["draft"]["games"]), rep["draft"]["games"], base), text,
                f"{share:.0%} of games, league {base:.0%}.")
    behind = [r["won"] for r in rows if r["gd15"] is not None and r["gd15"] < -GOLD_LEAD]
    ahead = [r["won"] for r in rows if r["gd15"] is not None and r["gd15"] > GOLD_LEAD]
    base_behind = mean([r["won"] for r in league_rows if r["gd15"] is not None and r["gd15"] < -GOLD_LEAD] or [0.3])
    if len(behind) >= 6:
        z = _rate_z(sum(behind), len(behind), base_behind)
        add("macro", z, "They win from behind." if z > 0 else "They rarely come back.",
            f"Won {sum(behind)} of {len(behind)} games when 1,000 or more gold down at 15 minutes, league {base_behind:.0%}.")
    if len(ahead) >= 6:
        z = _rate_z(sum(ahead), len(ahead), 1 - base_behind)
        add("macro", z, "They close out leads." if z > 0 else "They throw leads.",
            f"Won {sum(ahead)} of {len(ahead)} games when 1,000 or more gold up at 15 minutes, league {1 - base_behind:.0%}.")
    late = [r for r in rep["by_game"]["team"] if r["game"] >= 3]
    base_late = [r for r in rep["by_game"]["league"] if r["game"] >= 3]
    if late and base_late:
        k, m_ = sum(r["new"] * r["picks"] for r in late), sum(r["picks"] for r in late)
        base = sum(r["new"] * r["picks"] for r in base_late) / sum(r["picks"] for r in base_late)
        z = _rate_z(round(k), m_, base)
        add("draft", z, "They bring out new champions late in a series." if z > 0 else "They stick to known champions late in a series.",
            f"{k / m_:.0%} of picks from game 3 on were stage debuts for the player, league {base:.0%}.")
    out.sort(key=lambda x: -x["z"])
    # The strongest fact of each kind leads, so the top three isn't three bans.
    lead = {x["kind"]: x for x in reversed(out)}.values()
    return sorted(lead, key=lambda x: -x["z"]) + [x for x in out if x not in lead]


@lru_cache(maxsize=32)
def _league_habits(store: Store, league: str, since: str, until: str) -> dict:
    """Per team and game: how often each champion is banned by one team, and which role gets the last pick."""
    bans, last, n = Counter(), Counter(), 0
    for g in _league_games(store, league, since, until):
        if not g.complete_draft:
            continue
        for team in (g.blue, g.red):
            n += 1
            bans.update(d.champion for d in g.draft if d.action == "ban" and d.team_id == team)
            final = [d.champion for d in g.draft if d.action == "pick" and d.team_id == team][-1]
            last.update(p.role for p in g.picks if p.champion == final and p.role)
    n = n or 1
    return {"ban_rate": {c: k / n for c, k in bans.items()}, "last_pick_roles": {r: last[r] / n for r in ROLES}}


# ---- report ------------------------------------------------------------------------------------------
def report(store: Store, model: DraftModel, team: str, roster: dict | None = None, last: int | None = None) -> dict:
    games = team_games(store, team, last)
    five = players(model, team)
    now = {p["player_id"] for p in five}
    for p in five:
        pid = p["player_id"]
        mine = [x for g in games for x in g.picks if x.player_id == pid]
        roles = model.player_role.get(pid, Counter())
        p.update(depth=len(p["champions"]), usual=list(roles.most_common(1)[0]) if roles else None,
                 last_team=store.team_name(model.player_team[pid]) if pid in model.player_team else None,
                 stage_games=roles.total() if roles else 0,
                 here=len(mine), here_wins=sum(bool(x.won) for x in mine))
    rep = {"team": {"id": team, "name": model.team_name(team), "league": games[-1].league if games else "LCS"},
           "roster": roster, "players": five, "games": len(games)}
    if not games:
        rep.update(standouts=standouts({**rep}, {}, [], []), macro=[], draft=None, setups=[], by_game=None, series=[])
        return rep
    since, until = games[0].started_at.date().isoformat(), games[-1].started_at.date().isoformat()
    lg = games[-1].league
    peers = list(_league_games(store, lg, since, until))
    rows = [_macro(store, g.game_id, team) for g in games]
    league_rows = [_macro(store, g.game_id, t) for g in peers for t in (g.blue, g.red)]
    lineup_games = Counter(sum(p.player_id in now for p in g.picks if p.team_id == team) for g in games)
    rep.update(
        window={"from": since, "to": until, "same_players": max(lineup_games) if lineup_games else 0},
        record={"wins": sum(r["won"] for r in rows), "losses": sum(not r["won"] for r in rows)},
        macro=macro_table(rows, league_rows), draft=draft_habits(games, team),
        setups=[{**mine, "league_games": all_["games"], "league_wins": all_["wins"]}
                for mine, all_ in zip(setups(games, team), setups(peers, None))],
        by_game={"team": by_game_number(store, games, team), "league": by_game_number(store, peers, None)},
        series=_series(store, games, team))
    rep["standouts"] = standouts(rep, _league_habits(store, lg, since, until), league_rows, rows)
    return rep


def _series(store: Store, games: list[Game], team: str) -> list[dict]:
    out = []
    for sid in reversed(list(dict.fromkeys(g.series_id for g in games))):
        s = store.series[sid]
        opp = next(g.opponent(team) for g in s.games if team in (g.blue, g.red))
        out.append({"series_id": sid, "date": s.scheduled.date().isoformat(), "event": s.event, "stage": s.stage,
                    "opponent": store.team_name(opp), "won": s.wins(team), "lost": s.wins(opp)})
    return out
