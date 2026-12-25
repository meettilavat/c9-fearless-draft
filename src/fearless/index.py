"""Build the local draft index (SQLite) from the GRID LoL feeds and meta tables.

Run:  uv run fearless-index          (or: python -m fearless.index)

Draft actions come from the series feeds (`team-picked-character` / `team-banned-character`,
plus their `!` reversals). Everything else (games, sides, winners, patches, players) comes
from the meta CSVs, which GRID built from the same feeds' final states.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from compression import zstd

from .config import DATA_DIR, GRID_INDEX, INDEX_PATH, SOURCE
from .roles import PlayerGame, holdout_accuracy, infer_roles

FORMAT_RE = re.compile(r'"format"\s*:\s*"(best-of-\d+)"')
FULL_STATE_RE = re.compile(r'"includesFullState"\s*:\s*true')
QUEST_ROLES = {"Top Lane Quest": "top", "Jungle Quest": "jungle", "Mid Lane Quest": "mid",
               "Support Quest": "support", "Bot Lane Quest": "bot"}

SCHEMA = """
CREATE TABLE series (
    series_id TEXT PRIMARY KEY, event TEXT, stage TEXT, scheduled_start TEXT, format TEXT,
    team1_id TEXT, team1_name TEXT, team2_id TEXT, team2_name TEXT
);
CREATE TABLE games (
    game_id TEXT PRIMARY KEY, series_id TEXT, game_number INTEGER, session INTEGER, valid INTEGER,
    patch TEXT, started_at TEXT, blue_team_id TEXT, red_team_id TEXT, winner_team_id TEXT
);
CREATE TABLE draft_actions (
    game_id TEXT, seq INTEGER, action TEXT, team_id TEXT, champion_id TEXT, champion TEXT,
    PRIMARY KEY (game_id, seq)
);
CREATE TABLE picks (
    game_id TEXT, team_id TEXT, side TEXT, role TEXT, player_id TEXT, player_name TEXT,
    champion_id TEXT, champion TEXT, won INTEGER
);
CREATE TABLE team_games (
    game_id TEXT, team_id TEXT, kills INTEGER, deaths INTEGER, net_worth INTEGER, structures INTEGER,
    dragons INTEGER, grubs INTEGER, heralds INTEGER, barons INTEGER, elders INTEGER, vision REAL,
    first_blood INTEGER, duration_s INTEGER, PRIMARY KEY (game_id, team_id)
);
CREATE TABLE objectives (
    game_id TEXT, clock_s INTEGER, kind TEXT, team_id TEXT, player_id TEXT, victim_id TEXT
);
CREATE TABLE snapshots (
    game_id TEXT, clock_s INTEGER, team_id TEXT, net_worth INTEGER, kills INTEGER, structures INTEGER
);
CREATE TABLE second_division (  -- only in the public record: what newcomers played before, see rosters.py
    started_at TEXT, team_id TEXT, role TEXT, player_id TEXT, player_name TEXT, champion TEXT, won INTEGER
);
CREATE TABLE teams (team_id TEXT PRIMARY KEY, name TEXT, other_names TEXT);
CREATE TABLE champions (champion_id TEXT PRIMARY KEY, name TEXT);
CREATE INDEX idx_games_series ON games(series_id);
CREATE INDEX idx_draft_team ON draft_actions(team_id);
CREATE INDEX idx_picks_team ON picks(team_id);
CREATE INDEX idx_picks_player ON picks(player_id);
CREATE INDEX idx_obj_game ON objectives(game_id);
CREATE INDEX idx_snap_game ON snapshots(game_id);
"""


def read_csv(path: Path, title: str | None = "lol") -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if title is None or r.get("title") == title]


def _player_stats(game: dict) -> list[tuple]:
    """(game_id, team_id, player_id, neutral kills, minion kills, quest role) for each player."""
    rows = []
    for team in game.get("teams", []):
        for p in team.get("players", []):
            kills = {u.get("unitName"): u.get("count", 0) for u in p.get("unitKills", [])}
            items = [i.get("name") or "" for i in (p.get("inventory") or {}).get("items", [])]
            quest = next((r for q, r in QUEST_ROLES.items() for i in items if i.startswith(q)), None)
            rows.append((game["id"], team["id"], p["id"], kills.get("neutralMinion", 0), kills.get("minion", 0), quest))
    return rows


OBJECTIVE_PREFIXES = ("slay", "destroyTower", "destroyTurretPlate", "destroyFortifier", "destroyNexus")


def _clock(e: dict) -> tuple[str | None, int | None]:
    games = (e.get("seriesState") or {}).get("games") or []
    live = [g for g in games if g.get("clock")]
    if not live:
        return None, None
    g = live[-1]
    return g.get("id"), int(g["clock"].get("currentSeconds") or 0)


def _team_stats(game: dict) -> list[tuple]:
    rows = []
    for t in game.get("teams", []):
        objs = {o.get("type"): o.get("completionCount", 0) for o in t.get("objectives", [])}
        rows.append((
            game["id"], t["id"], t.get("kills", 0), t.get("deaths", 0), t.get("netWorth", 0),
            t.get("structuresDestroyed", 0), objs.get("slayDragon", 0), objs.get("slayVoidGrub", 0),
            objs.get("slayRiftHerald", 0), objs.get("slayBaron", 0), objs.get("slayElderDragon", 0),
            round(t.get("visionScore") or 0, 1), int(bool(t.get("firstKill"))),
            (game.get("clock") or {}).get("currentSeconds"),
        ))
    return rows


def extract_series(path: str) -> dict:
    """Stream one feed and return its draft actions, end-of-game stats, objective events and gold snapshots.

    Only lines with a draft event, an objective/kill event or a full state are parsed, which keeps a
    full pass fast. End-of-game stats come from the last full state that includes each game.
    A `!` action (e.g. `team-!picked-character`) undoes the earlier action with the same id.
    """
    series_id = Path(path).name.split("_")[1]
    fmt = None
    actions: dict[tuple[str, str], tuple] = {}  # (game_id, draft action id) -> row
    stats: dict[str, list[tuple]] = {}  # game_id -> latest player stats
    team_stats: dict[str, list[tuple]] = {}
    objectives: list[tuple] = []
    snapshots: dict[tuple[str, int], list[tuple]] = {}
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if fmt is None and '"format"' in line:
                if m := FORMAT_RE.search(line):
                    fmt = m.group(1)
            is_draft = "ed-character" in line
            is_obj = "-completed-" in line or "-killed-player" in line
            if not is_draft and not is_obj and not FULL_STATE_RE.search(line):
                continue
            for e in json.loads(line)["events"]:
                etype = e["type"]
                if e.get("includesFullState"):
                    for game in (e.get("seriesState") or {}).get("games", []):
                        if not (game.get("started") and any(t.get("players") for t in game.get("teams", []))):
                            continue
                        stats[game["id"]] = _player_stats(game)
                        team_stats[game["id"]] = _team_stats(game)
                        clock = (game.get("clock") or {}).get("currentSeconds") or 0
                        if not game.get("finished") and clock > 0:
                            snapshots[(game["id"], clock)] = [
                                (game["id"], clock, t["id"], t.get("netWorth", 0), t.get("kills", 0),
                                 t.get("structuresDestroyed", 0)) for t in game.get("teams", [])]
                if etype == "player-killed-player" or (
                        "-completed-" in etype and etype.split("-completed-")[1].startswith(OBJECTIVE_PREFIXES)):
                    gid, clock = _clock(e)
                    if gid is None:
                        continue
                    actor, target = e.get("actor") or {}, e.get("target") or {}
                    kind = "kill" if etype == "player-killed-player" else etype.split("-completed-")[1]
                    objectives.append((
                        gid, clock, kind, actor.get("type"), actor.get("id"),
                        target.get("id") if kind == "kill" else None,
                    ))
                    continue
                if not etype.endswith("ed-character") or not etype.startswith("team-"):
                    continue
                undo = "-!" in etype
                for game in (e.get("seriesStateDelta") or {}).get("games", []):
                    for da in game.get("draftActions", []):
                        key = (game["id"], da["id"])
                        if undo:
                            actions.pop(key, None)
                            continue
                        champ = da.get("draftable") or {}
                        actions[key] = (
                            game["id"], int(da["sequenceNumber"]), da["type"],
                            (da.get("drafter") or {}).get("id"), champ.get("id"), champ.get("name"),
                        )
    return {
        "series_id": series_id, "format": fmt, "drafts": list(actions.values()),
        "player_stats": [r for rows in stats.values() for r in rows],
        "team_stats": [r for rows in team_stats.values() for r in rows],
        "objectives": objectives,
        "snapshots": [r for rows in snapshots.values() for r in rows],
    }


def build(data_dir: Path, out: Path, workers: int | None) -> None:
    if not (data_dir / "lol" / "series.csv").exists():
        sys.exit(f"GRID data not found at {data_dir}. Clone it next to this project or set STL_DATA_DIR.")
    t0 = time.time()
    series_rows = read_csv(data_dir / "lol" / "series.csv", title=None)
    games = read_csv(data_dir / "meta" / "games.csv")
    rosters = read_csv(data_dir / "meta" / "rosters.csv")

    files = [str(data_dir / r["file"]) for r in series_rows]
    formats: dict[str, str | None] = {}
    drafts: list[tuple] = []
    stats: list[tuple] = []
    team_stats: list[tuple] = []
    objectives: list[tuple] = []
    snapshots: list[tuple] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, res in enumerate(pool.map(extract_series, files, chunksize=4), 1):
            formats[res["series_id"]] = res["format"]
            drafts.extend(res["drafts"])
            stats.extend(res["player_stats"])
            team_stats.extend(res["team_stats"])
            objectives.extend(res["objectives"])
            snapshots.extend(res["snapshots"])
            if i % 100 == 0 or i == len(files):
                print(f"  feeds {i}/{len(files)}  ({time.time() - t0:.0f}s)", flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)

    # games + series (team names from the first game of each series)
    side_of: dict[tuple[str, str], str] = {}
    winner_of: dict[str, str] = {}
    series_teams: dict[str, tuple] = {}
    game_rows = []
    for g in games:
        blue, red = (g["team1_id"], g["team2_id"]) if g["team1_side"] == "blue" else (g["team2_id"], g["team1_id"])
        side_of[(g["game_id"], g["team1_id"])] = g["team1_side"]
        side_of[(g["game_id"], g["team2_id"])] = g["team2_side"]
        winner_of[g["game_id"]] = g["winner_team_id"]
        series_teams.setdefault(g["series_id"], (g["team1_id"], g["team1_name"], g["team2_id"], g["team2_name"]))
        game_rows.append((
            g["game_id"], g["series_id"], int(g["game_number"]), int(g["session"]),
            int(g["session_valid"] == "True"), g["patch"], g["started_at"], blue, red, g["winner_team_id"],
        ))
    db.executemany("INSERT OR REPLACE INTO games VALUES (?,?,?,?,?,?,?,?,?,?)", game_rows)
    db.executemany(
        "INSERT INTO series VALUES (?,?,?,?,?,?,?,?,?)",
        [(r["series_id"], r["event"], r["stage"], r["scheduled_start"], formats.get(r["series_id"]),
          *series_teams.get(r["series_id"], (None, None, None, None))) for r in series_rows],
    )
    db.executemany("INSERT OR REPLACE INTO draft_actions VALUES (?,?,?,?,?,?)", drafts)

    # picks: one row per player who actually played a champion. Roster order is not role order,
    # so roles are inferred from end-of-game stats, champion and player history (see roles.py).
    played = [r for r in rosters if r["participation_status"] == "active" and r["character_id"]]
    champ_of = {(r["game_id"], r["player_id"]): r["character_name"] for r in played}
    player_games = [PlayerGame(g, t, p, champ_of.get((g, p)), n, m, q)
                    for g, t, p, n, m, q in stats if (g, p) in champ_of]
    roles = infer_roles(player_games)
    acc, n_lab = holdout_accuracy(player_games)
    print(f"Role inference: {len(roles)} player-games labelled; "
          f"accuracy without quest items vs {n_lab} quest labels: {acc:.2%}")
    pick_rows = []
    for r in played:
        winner = winner_of.get(r["game_id"])
        pick_rows.append((
            r["game_id"], r["team_id"], side_of.get((r["game_id"], r["team_id"]), r["side"]),
            roles.get((r["game_id"], r["player_id"])), r["player_id"], r["player_name"],
            r["character_id"], r["character_name"], None if not winner else int(winner == r["team_id"]),
        ))
    db.executemany("INSERT INTO picks VALUES (?,?,?,?,?,?,?,?,?)", pick_rows)
    db.executemany("INSERT OR REPLACE INTO team_games VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", team_stats)
    db.executemany("INSERT INTO snapshots VALUES (?,?,?,?,?,?)", snapshots)
    # objective events: resolve player actors to their team for that game
    team_of = {(r["game_id"], r["player_id"]): r["team_id"] for r in played}
    db.executemany("INSERT INTO objectives VALUES (?,?,?,?,?,?)", [
        (g, c, k, team_of.get((g, aid)) if atype == "player" else aid, aid if atype == "player" else None, v)
        for g, c, k, atype, aid, v in objectives])

    db.executemany("INSERT OR REPLACE INTO teams VALUES (?,?,?)",
                   [(t["team_id"], t["name"], t["other_names"]) for t in read_csv(data_dir / "meta" / "teams.csv")])
    db.executemany("INSERT OR REPLACE INTO champions VALUES (?,?)",
                   [(c["character_id"], c["name"]) for c in read_csv(data_dir / "meta" / "characters.csv")])
    db.commit()
    report(db)
    db.close()
    tmp.replace(out)
    print(f"Wrote {out} in {time.time() - t0:.0f}s")


def report(db: sqlite3.Connection) -> None:
    q = lambda sql: db.execute(sql).fetchall()
    print("Counts:", {t: q(f"SELECT COUNT(*) FROM {t}")[0][0]
                      for t in ("series", "games", "draft_actions", "picks", "team_games", "objectives",
                                "snapshots", "teams", "champions")})
    print("Draft actions per game:", q(
        "SELECT n, COUNT(*) FROM (SELECT g.game_id, COUNT(d.seq) n FROM games g "
        "LEFT JOIN draft_actions d USING(game_id) GROUP BY g.game_id) GROUP BY n ORDER BY n"))
    print("Series formats:", q("SELECT format, COUNT(*) FROM series GROUP BY format"))
    print("Invalid games:", q("SELECT COUNT(*) FROM games WHERE valid = 0")[0][0])
    # Picks in the draft should match the champions the roster actually played.
    print("Draft picks not found in rosters:", q(
        "SELECT COUNT(*) FROM draft_actions d WHERE d.action = 'pick' AND NOT EXISTS "
        "(SELECT 1 FROM picks p WHERE p.game_id = d.game_id AND p.champion_id = d.champion_id "
        "AND p.team_id = d.team_id)")[0][0])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--out", type=Path, default=INDEX_PATH if SOURCE == "grid" else GRID_INDEX)
    ap.add_argument("--workers", type=int, default=None)
    args = ap.parse_args()
    print(f"Indexing {args.data_dir} -> {args.out}")
    build(args.data_dir, args.out, args.workers)


if __name__ == "__main__":
    main()
