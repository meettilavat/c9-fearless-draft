"""The public record of pro matches, from Leaguepedia. With it the app knows real teams without the licensed GRID data.

`leaguepedia.tsv.gz` ships with the app and has one row per game since January 2025: the first divisions, the
international events, and the second divisions of North America and Korea. `build` turns it into an index with the same
tables as the one `index.py` makes. `fearless update` asks Leaguepedia for the games since then and keeps them in data/.

The rows come from https://lol.fandom.com under CC BY-SA 3.0. `leaguepedia.txt` says so and names what we changed.
"""
from __future__ import annotations

import gzip
import html
import json
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from hashlib import blake2b
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zlib import crc32

from .config import PUBLIC_INDEX, ROLES
from .data import DRAFT_ORDER, league_of
from .index import SCHEMA

SHIPPED = Path(__file__).with_name("leaguepedia.tsv.gz")
NEWER = PUBLIC_INDEX.with_name("leaguepedia.tsv.gz")  # what `fearless update` found since
FIRST_DAY = "2025-01-01"
# Totals are blue's and red's, such as 17-11. Players and picks go from top to support, the draft in its own order.
TOTALS = ("kills", "towers", "dragons", "grubs", "heralds", "barons")
COLUMNS = ("match", "game", "start", "patch", "event", "best_of", "blue", "red", "winner", "first", "minutes",
           "blue_players", "red_players", "blue_picks", "red_picks", "draft", *TOTALS)

LEAGUES = {"Tencent LoL Pro League": "LPL", "LoL Champions Korea": "LCK", "LoL EMEA Championship": "LEC",
           "League of Legends Championship Series": "LCS", "League of Legends Championship Pacific": "LCP",
           "Circuit Brazilian League of Legends": "CBLOL", "League of Legends Championship of The Americas North": "LTA North",
           "League of Legends Championship of The Americas South": "LTA South",
           "League of Legends Championship of The Americas": "LTA", "World Championship": "Worlds",
           "Mid-Season Invitational": "MSI", "Esports World Cup": "EWC", "North American Challengers League": "NACL",
           "LCK Challengers League": "LCK CL", "LCK Academy Series": "LCK AS"}
SECOND = ("NACL", "LCK CL", "LCK AS")  # second divisions: they only tell what a player can play, see rosters.py
LEFT_OUT = ("Esports Nations Cup",)  # national teams, mostly amateurs, and none of its games has a draft
# Teams that go on under a new name -> the first name they have here. The id comes from that one, the latest is shown.
SAME_TEAM = {"DN SOOPers": "DN Freecs", "BRION": "OKSavingsBank BRION", "HANJIN BRION": "OKSavingsBank BRION",
             "Kiwoom DRX": "DRX", "PSG Talon": "TALON", "MVK Esports": "MGN Vikings Esports", "Shifters": "Team BDS",
             "Isurus": "Isurus Estral", "AG.AL": "Anyone's Legend", "MIBR.LOS": "LØS", "Team Secret": "Team Secret Whales"}


# ---- the file ---------------------------------------------------------------------------------------
def read(path: Path) -> dict[str, dict[str, str]]:
    """Match and number of the game -> its row."""
    if not path.exists():
        return {}
    head, *lines = (line.split("\t") for line in gzip.decompress(path.read_bytes()).decode().rstrip("\n").split("\n"))
    return {f"{r['match']}_{r['game']}": r for r in (dict(zip(head, line)) for line in lines)}


def in_order(rows: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(rows, key=lambda r: (r["start"], r["match"], int(r["game"])))


def write(path: Path, rows: Iterable[dict[str, str]]) -> None:
    lines = [COLUMNS, *([r[c] for c in COLUMNS] for r in in_order(rows))]
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")  # whoever stops an update half-way keeps the file they had
    new.write_bytes(gzip.compress("".join("\t".join(line) + "\n" for line in lines).encode(), 9, mtime=0))
    new.replace(path)


def games() -> list[dict[str, str]]:
    """Every game we have, oldest first."""
    return in_order({**read(SHIPPED), **read(NEWER)}.values())


# ---- from an answer of Leaguepedia to a row of the file ---------------------------------------------
def tag(name: str) -> str:
    """'Loki (Real Name)' -> 'Loki#4f2a'. The real name goes, a mark stays: Leaguepedia knows more than one Loki."""
    plain, _, real = name.partition(" (")
    return f"{plain}#{crc32(real.casefold().encode()) & 0xffff:04x}" if real else plain


def event(league: str, tournament: str) -> str:
    """'LCS 2026 Summer Playoffs' -> 'LCS - 2026 Summer Playoffs', with the league in front as in the licensed data."""
    # The name knows best: Leaguepedia counts China's regional finals as part of the World Championship.
    short = max((s for s in LEAGUES.values() if tournament.startswith(f"{s} ")), key=len, default=LEAGUES.get(league, league))
    return f"{short} - {tournament.removeprefix(short).removeprefix(league).strip()}"


def clean(answer: dict) -> dict[str, str] | None:
    """A row for the file. None for a game the app can't use, such as one without a winner."""
    a = {k: " ".join(html.unescape(v or "").split()) for k, v in answer.items()}
    five = {s: [tag(p.strip()) for p in a[f"{s[0]}players"].split(",")] for s in ("blue", "red")}
    played = {s: a[f"{s[0]}picks"].split(",") for s in ("blue", "red")}
    picks = {w: [a[f"{w[0]}p{i}"] for i in range(1, 6)] for w in ("first", "second")}
    bans = {w: [a[f"{w[0]}b{i}"].replace("None", "") for i in range(1, 6)] for w in ("first", "second")}
    # Leaguepedia keeps drafts by team, not by side, and spells some teams in two ways. The picks tell whose they are.
    first, second = ("blue", "red") if set(picks["first"]) == set(played["blue"]) else ("red", "blue")
    if (a["league"] in LEFT_OUT or a["at"] < FIRST_DAY or a["win"] not in (a["blue"], a["red"])
            or any(len(set(names)) != 5 for names in five.values())
            or any(len({*champions} - {"", "None"}) != 5 for champions in played.values())):
        return None
    title = event(a["league"], a["tournament"])
    # Some cups play the last game of a series blind: no bans, and both teams can have the same champion.
    drafted = (len({*played["blue"], *played["red"]}) == 10
               and set(picks["first"]) == set(played[first]) and set(picks["second"]) == set(played[second]))
    turns = {("ban", w): iter(champions) for w, champions in bans.items()}
    turns |= {("pick", w): iter(champions) for w, champions in picks.items()}
    return {
        "match": a["match"], "game": a["n"], "start": a["at"][:16], "patch": a["patch"],
        "event": title, "best_of": "" if league_of(title) in SECOND else a["bestof"],
        "blue": a["blue"].partition(" (")[0], "red": a["red"].partition(" (")[0],
        "winner": "blue" if a["win"] == a["blue"] else "red", "first": first if drafted else "",
        "minutes": f"{float(a['minutes'] or 0):.1f}",
        "blue_players": ",".join(five["blue"]), "red_players": ",".join(five["red"]),
        "blue_picks": ",".join(played["blue"]), "red_picks": ",".join(played["red"]),
        "draft": ",".join(next(turns[step]) for step in DRAFT_ORDER) if drafted else "",
        **{t: f"{a[f'b{t}'] or 0}-{a[f'r{t}'] or 0}" for t in TOTALS}}


# ---- the index --------------------------------------------------------------------------------------
def number(kind: str, name: str) -> str:
    """The id of a team, a player or a match. It comes from the name, so saved plans and links still fit after an update."""
    return str(int.from_bytes(blake2b(f"{kind} {name.casefold()}".encode(), digest_size=5).digest()))


def stamp() -> int:
    """Changes with the games and with the code that reads them. Then the index has to be made again."""
    files = [p.read_bytes() for p in (SHIPPED, NEWER, Path(__file__)) if p.exists()]
    return crc32(b"".join((*files, SCHEMA.encode()))) & 0x7fffffff


def build(out: Path, rows: Iterable[dict[str, str]], mark: int = 0) -> None:
    """Write the index. No gold curves and no objective times: the public record doesn't have them."""
    tables: dict[str, list[tuple]] = {t: [] for t in ("games", "draft_actions", "picks", "team_games", "second_division")}
    series: dict[str, list] = {}
    names: dict[str, dict[str, None]] = {}  # team -> its names, the latest one last
    won: dict[str, Counter] = {}
    patches: dict[str, str] = {}  # the last one of each league, for the few games without
    for r in in_order(rows):
        sid, start, league = number("match", r["match"]), f"{r['start'].replace(' ', 'T')}:00+00:00", league_of(r["event"])
        patch = patches[league] = r["patch"] or patches.get(league, "")
        gid, team = f"{sid}-{r['game']}", {s: number("team", SAME_TEAM.get(r[s], r[s])) for s in ("blue", "red")}
        winner = team[r["winner"]]
        for s, t in team.items():
            names.setdefault(t, {}).pop(r[s], None)
            names[t][r[s]] = None
        seats = [(team[s], s, role, number("player", p), p.partition("#")[0], c) for s in team
                 for role, p, c in zip(ROLES, r[f"{s}_players"].split(","), r[f"{s}_picks"].split(","))]
        if league in SECOND:
            tables["second_division"] += [(start, t, role, pid, name, c, int(t == winner)) for t, _, role, pid, name, c in seats]
            continue
        won.setdefault(sid, Counter())[winner] += 1
        # Without a schedule, the winner's games tell how long the series could have been.
        length = r["best_of"] or 2 * max(won[sid].values()) - 1
        first = series.setdefault(sid, [sid, r["event"], r["match"].rsplit("_", 2)[1], start, "", team["blue"], r["blue"], team["red"], r["red"]])
        first[4] = f"best-of-{length}"
        tables["games"].append((gid, sid, r["game"], 1, 1, patch, start, team["blue"], team["red"], winner))
        side = {"first": r["first"], "second": "red" if r["first"] == "blue" else "blue"}
        tables["draft_actions"] += [(gid, seq, action, team[side[who]], c, c)
                                    for seq, ((action, who), c) in enumerate(zip(DRAFT_ORDER, r["draft"].split(",")), 1) if c]
        tables["picks"] += [(gid, t, s, role, pid, name, c, c, int(t == winner)) for t, s, role, pid, name, c in seats]
        kills, towers, dragons, grubs, heralds, barons = (dict(zip(team, r[t].split("-"))) for t in TOTALS)
        tables["team_games"] += [(gid, t, kills[s], None, None, towers[s], dragons[s], grubs[s], heralds[s], barons[s],
                                  None, None, None, round(float(r["minutes"]) * 60)) for s, t in team.items()]
    champions = sorted({a[5] for a in tables["draft_actions"]} | {p[7] for p in tables["picks"]})
    tables |= {"series": [tuple(s) for s in series.values()], "champions": [(c, c) for c in champions],
               "teams": [(t, list(n)[-1], "; ".join(list(n)[:-1])) for t, n in names.items()]}

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    for table, lines in tables.items():
        if lines:
            db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(lines[0]))})", lines)
    db.execute(f"PRAGMA user_version = {mark}")
    db.commit()
    db.close()
    tmp.replace(out)


def refresh(out: Path = PUBLIC_INDEX) -> None:
    """Make the index if there is none yet or if the games have changed since."""
    now = stamp()
    if out.exists():
        db = sqlite3.connect(out)
        made = db.execute("PRAGMA user_version").fetchone()[0]
        db.close()
        if made == now:
            return
    try:
        build(out, games(), now)
    except PermissionError:  # Windows doesn't replace a file that a program has open, such as an IDE's database window
        if not out.exists():
            raise
        # Not to stdout, where the MCP server talks to its client.
        print(f"Another program has {out.name} open, so the app starts without the newest games. Close it there and start again.", file=sys.stderr)


# ---- fearless update --------------------------------------------------------------------------------
API = "https://lol.fandom.com/api.php"
# Says what asks, and nothing about who.
HEADERS = {"User-Agent": "fearless-draft-planner (open-source, League of Legends drafts)", "Accept-Encoding": "gzip"}
PAGE = 500  # games per question, the most the site allows
PAUSE = 30  # seconds between two questions
BREAKS = (120, 300)  # seconds to wait when the site says no. After the last one we stop
OVERLAP = 14  # days to ask for again: people type in some games late, or correct them
FIELDS = {
    "id": "SG.GameId", "match": "SG.MatchId", "n": "SG.N_GameInMatch", "at": "SG.DateTime_UTC", "patch": "SG.Patch",
    "blue": "SG.Team1", "red": "SG.Team2", "win": "SG.WinTeam", "minutes": "SG.Gamelength_Number",
    "bplayers": "SG.Team1Players", "rplayers": "SG.Team2Players", "bpicks": "SG.Team1Picks", "rpicks": "SG.Team2Picks",
    **{f"{s}{key}": f"SG.Team{t}{column}" for t, s in ((1, "b"), (2, "r")) for key, column in zip(
        TOTALS, ("Kills", "Towers", "Dragons", "VoidGrubs", "RiftHeralds", "Barons"))},
    **{f"{w}{kind[0].lower()}{i}": f"PB.Team{t}{kind}{i}" for t, w in ((1, "f"), (2, "s")) for kind in ("Ban", "Pick") for i in range(1, 6)},
    "league": "T.League", "tournament": "T.Name", "bestof": "M.BestOf"}


class NoAnswer(Exception):
    """The site is busy, wants a break or can't be reached."""


def question(since: str) -> dict[str, str]:
    """The games since then, oldest first: first division everywhere, and the second divisions we follow."""
    second = ", ".join(f"'{name}'" for name, short in LEAGUES.items() if short in SECOND)
    return {
        "action": "cargoquery", "format": "json", "limit": str(PAGE),
        "tables": "ScoreboardGames=SG,PicksAndBansS7=PB,Tournaments=T,MatchSchedule=M",
        "join_on": "SG.GameId=PB.GameId,SG.OverviewPage=T.OverviewPage,SG.MatchId=M.MatchId",
        "fields": ",".join(f"{column}={key}" for key, column in FIELDS.items()),
        "where": f"SG.DateTime_UTC >= '{since}' AND (T.TournamentLevel = 'Primary' OR T.League IN ({second}))",
        "order_by": "SG.DateTime_UTC,SG.GameId"}


def ask(query: dict[str, str]) -> list[dict]:
    try:
        with urlopen(Request(f"{API}?{urlencode(query)}", headers=HEADERS), timeout=60) as response:
            body = response.read()
            answer = json.loads(gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body)
    except (OSError, HTTPException, ValueError) as e:
        raise NoAnswer(str(e)) from None
    if "cargoquery" not in answer:  # it says no with status 200, such as {"error": {"code": "ratelimited"}}
        raise NoAnswer((answer.get("error") or {}).get("code", "an answer without games"))
    return [row["title"] for row in answer["cargoquery"]]


def update(ask: Callable[[dict[str, str]], list[dict]] = ask, sleep: Callable[[float], None] = time.sleep) -> int:
    """Add the games that Leaguepedia has and we don't, and return how many. What has arrived stays, whatever comes next."""
    shipped, newer, breaks = read(SHIPPED), read(NEWER), iter(BREAKS)
    known = {*shipped, *newer}
    last = max((r["start"][:10] for r in (*shipped.values(), *newer.values())), default=FIRST_DAY)
    since = max(FIRST_DAY, (date.fromisoformat(last) - timedelta(days=OVERLAP)).isoformat())
    print(f"Asking Leaguepedia for the games since {since}...")
    while True:
        try:
            page = ask(question(since))
        except NoAnswer as e:
            wait = next(breaks, None)
            if wait is None:
                print(f"Leaguepedia didn't answer ({e}). Run this again later: it goes on where it stopped.")
                break
            print(f"Leaguepedia didn't answer ({e}). Trying again in {wait // 60} minutes...")
            sleep(wait)
            continue
        rows = {f"{r['match']}_{r['game']}": r for r in map(clean, page) if r}
        if found := {key: r for key, r in rows.items() if newer.get(key, shipped.get(key)) != r}:
            newer |= found
            write(NEWER, newer.values())
        if len(page) < PAGE or page[-1]["at"] == since:
            break
        since = page[-1]["at"]
        print(f"  {len({*newer} - known)} new games up to {since[:10]}")
        sleep(PAUSE)
    return len({*newer} - known)


def ship() -> None:
    """For a new version of the app: put the newer games into the file that ships with it."""
    write(SHIPPED, games())
    NEWER.unlink(missing_ok=True)
