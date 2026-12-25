"""A made-up league, so the tests and examples need neither the licensed GRID data nor a real player's numbers.

Ten teams of invented players draft four splits of Fearless series. Nothing here comes from real matches: champion
names and usual roles are public knowledge, everything else is drawn from a fixed random seed. Drafts follow simple
rules (players favour their own champions, bans go at the opponent's) that are deliberately not the app's model.

Run the app on it with FEARLESS_DEMO=1 in the environment:  uv run fearless serve
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

import numpy as np

from .config import INDEX_PATH, ROLES
from .data import draft_order, other
from .index import SCHEMA

TEAMS = ["Copper Foxes", "Harborlight", "Kestrel Point", "Lantern Row", "Night Ferry", "Old Mill", "Quarry Nine",
         "Redbrick", "Saltmarsh", "Tidewater"]
PLAYERS = """Acorn Anvil Apricot Banjo Barnacle Biscuit Bramble Button Candle Clover Compass Cricket Domino Dumpling Fennel
Fiddle Gadget Goblet Igloo Jigsaw Kettle Ladder Lemon Marble Mitten Nutmeg Oatmeal Paddle Parsnip Pebble Pickle Pretzel
Pumpkin Puzzle Quill Radish Saddle Skillet Spindle Teapot Thimble Tinsel Turnip Walnut Whisker Wicker Yarrow Zipper
Mustard Crumpet""".split()
CHAMPIONS = {
    "top": """Aatrox, Ambessa, Camille, Cho'Gath, Darius, Fiora, Gangplank, Garen, Gnar, Gragas, Gwen, Irelia, Jax, Jayce, K'Sante,
              Kennen, Malphite, Mordekaiser, Ornn, Renekton, Riven, Rumble, Shen, Sion, Volibear, Yorick""",
    "jungle": """Amumu, Bel'Veth, Diana, Ekko, Elise, Fiddlesticks, Graves, Hecarim, Ivern, Jarvan IV, Karthus, Kha'Zix, Kindred,
                 Lee Sin, Lillia, Maokai, Nidalee, Nocturne, Rek'Sai, Sejuani, Skarner, Trundle, Vi, Viego, Wukong, Xin Zhao, Zac""",
    "mid": """Ahri, Akali, Anivia, Annie, Aurora, Azir, Cassiopeia, Corki, Galio, Hwei, LeBlanc, Lissandra, Malzahar, Mel, Orianna,
              Ryze, Sylas, Syndra, Taliyah, Twisted Fate, Veigar, Vex, Viktor, Yasuo, Yone, Ziggs, Zoe""",
    "bot": """Aphelios, Ashe, Caitlyn, Draven, Ezreal, Jhin, Jinx, Kai'Sa, Kalista, Kog'Maw, Lucian, Miss Fortune, Nilah, Samira,
              Senna, Sivir, Smolder, Tristana, Twitch, Varus, Vayne, Xayah, Zeri""",
    "support": """Alistar, Bard, Blitzcrank, Braum, Janna, Karma, Leona, Lulu, Milio, Morgana, Nami, Nautilus, Neeko, Poppy, Pyke,
                  Rakan, Rell, Renata Glasc, Seraphine, Sona, Soraka, Taric, Thresh, Yuumi, Zyra""",
}
POOLS = {role: [c.strip() for c in names.split(",")] for role, names in CHAMPIONS.items()}
NAMES = sorted(c for names in POOLS.values() for c in names)
IDX = {c: i for i, c in enumerate(NAMES)}
SPLITS = [(year, name, datetime(year, month, 16, 18, tzinfo=timezone.utc))
          for year, name, month in ((2025, "Summer", 7), (2026, "Winter", 1), (2026, "Spring", 4), (2026, "Summer", 7))]


class League:
    def __init__(self, seed: int):
        self.rng = rng = np.random.default_rng(seed)
        self.meta: np.ndarray = np.exp(rng.normal(0, 0.8, len(NAMES)))
        self.strength = dict(enumerate(rng.normal(0, 0.45, len(TEAMS))))
        # What each player likes to play: a few favourites, a tail, and now and then anything in their role. With this
        # chance for the rest, players are off comfort about as often as the app expects and pools are as deep as real ones.
        self.taste: np.ndarray = np.zeros((len(TEAMS), 5, len(NAMES)))
        for t in range(len(TEAMS)):
            for r, role in enumerate(ROLES):
                ids = np.array([IDX[c] for c in POOLS[role]])
                size = int(rng.integers(6, 16))
                own = rng.choice(ids, size, replace=False, p=self.meta[ids] / self.meta[ids].sum())
                self.taste[t, r, ids] = 0.1
                self.taste[t, r, own] = (np.arange(size) + 1.0) ** -0.7
        self.rows: dict[str, list[tuple]] = {k: [] for k in ("series", "games", "draft_actions", "picks", "team_games", "objectives", "snapshots")}
        self.serial = 0

    # ---- one draft: returns the 20 actions and who plays what ----
    def draft(self, blue: int, red: int, first: str, locked: set[int]) -> tuple[list[tuple], dict]:
        team, free = {"blue": blue, "red": red}, np.ones(len(NAMES), bool)
        free[list(locked)] = False
        playing: dict[str, dict[int, int]] = {"blue": {}, "red": {}}
        actions = []
        with np.errstate(divide="ignore"):
            for seq, (action, side) in enumerate(draft_order(first), 1):
                owner = side if action == "pick" else other(side)
                roles = [r for r in range(5) if r not in playing[owner]]
                want = np.log(self.taste[team[owner]][roles]) + 0.6 * np.log(self.meta)
                want = np.where(free, want + self.rng.gumbel(size=want.shape), -np.inf)
                role, champ = np.unravel_index(want.argmax(), want.shape)
                free[champ] = False
                if action == "pick":
                    playing[side][roles[role]] = int(champ)
                actions.append((seq, action, side, int(champ)))
        return actions, playing

    # ---- one game: draft, result, gold and objectives ----
    def game(self, series: str, number: int, day: datetime, blue: int, red: int, locked: set[int]) -> int:
        rng, side_team = self.rng, {"blue": blue, "red": red}
        first = "blue" if day.year < 2026 or rng.random() < 0.5 else "red"
        actions, playing = self.draft(blue, red, first, locked)
        locked.update(c for five in playing.values() for c in five.values())
        gid, start = f"{series}-{number}", day + timedelta(minutes=55 * (number - 1))
        edge = self.strength[blue] - self.strength[red] + 0.08
        winner = "blue" if rng.random() < 1 / (1 + np.exp(-1.6 * edge)) else "red"
        patch = f"{day.year % 100}.{(day.timetuple().tm_yday - 1) // 14 + 1}"
        add = self.rows
        add["games"].append((gid, series, number, 1, 1, patch, start.isoformat(), f"t{blue}", f"t{red}", f"t{side_team[winner]}"))
        add["draft_actions"] += [(gid, seq, a, f"t{side_team[s]}", f"c{c}", NAMES[c]) for seq, a, s, c in actions]
        for s, five in playing.items():
            for r, c in five.items():
                p = side_team[s] * 5 + r
                add["picks"].append((gid, f"t{side_team[s]}", s, ROLES[r], f"p{p}", PLAYERS[p], f"c{c}", NAMES[c], int(s == winner)))
        # Gold: a random walk that ends in the winner's favour.
        length = int(rng.integers(25, 41)) * 60
        clocks = np.arange(0, length + 1, 120)
        lead = np.cumsum(rng.normal(130 if winner == "blue" else -130, 420, len(clocks))) * (clocks > 0)
        for clock, x in zip(clocks.tolist(), lead):
            base = 2500 + clock * 30
            add["snapshots"] += [(gid, clock, f"t{blue}", int(base + x / 2), 0, 0), (gid, clock, f"t{red}", int(base - x / 2), 0, 0)]
        chance = 1 / (1 + np.exp(-(0.9 * edge + (0.5 if winner == "blue" else -0.5))))
        took = {}
        for kind, clock in (("slayRiftScuttler", 215), ("kill", 300), ("slayDragon", 420), ("slayVoidGrub", 500), ("slayRiftHerald", 860), ("destroyTower", 900)):
            side = took[kind] = "blue" if rng.random() < chance else "red"
            name = kind + ("Top" if rng.random() < 0.55 else "Bot") if kind == "slayRiftScuttler" else kind
            add["objectives"].append((gid, clock + int(rng.integers(-60, 60)), name, f"t{side_team[side]}", None, None))
        for s, t in side_team.items():
            won = s == winner
            add["team_games"].append((gid, f"t{t}", int(rng.integers(12, 25) if won else rng.integers(4, 15)), int(rng.integers(4, 15)), 0,
                                      9 if won else 3, int(rng.integers(2, 5) if won else rng.integers(0, 3)), 3 * (took["slayVoidGrub"] == s),
                                      int(took["slayRiftHerald"] == s), int(won or rng.random() < 0.2), 0, 0.0, int(took["kill"] == s), length))
        return side_team[winner]

    def series(self, event: str, stage: str, day: datetime, a: int, b: int, best_of: int) -> int:
        self.serial += 1
        sid, wins, locked = str(1000 + self.serial), {a: 0, b: 0}, set()
        self.rows["series"].append((sid, event, stage, day.isoformat(), f"best-of-{best_of}", f"t{a}", TEAMS[a], f"t{b}", TEAMS[b]))
        while max(wins.values()) <= best_of // 2:
            n = sum(wins.values()) + 1
            blue, red = (a, b) if n % 2 else (b, a)
            wins[self.game(sid, n, day, blue, red, locked)] += 1
        return max(wins, key=wins.get)

    def play(self) -> None:
        for year, name, start in SPLITS:
            self.meta *= np.exp(self.rng.normal(0, 0.35, len(NAMES)))  # a new split shakes up the meta
            event, table = f"Demo League - {name} {year}", dict.fromkeys(range(len(TEAMS)), 0)
            pairs = list(combinations(range(len(TEAMS)), 2))
            self.rng.shuffle(pairs)
            for i, (a, b) in enumerate(pairs):
                table[self.series(event, "Regular Season", start + timedelta(days=i // 3, hours=3 * (i % 3)), int(a), int(b), 3)] += 1
            top = sorted(table, key=table.get, reverse=True)[:4]
            day = start + timedelta(days=20)
            finals = [self.series(event, "Playoffs", day + timedelta(days=i), *pair, 5) for i, pair in enumerate(((top[0], top[3]), (top[1], top[2])))]
            self.series(event, "Playoffs", day + timedelta(days=4), *finals, 5)


def build(path: Path = INDEX_PATH, seed: int = 18) -> Path:
    """Write the made-up league in the same format as the real index. This seed's first matchup makes a good example."""
    league = League(seed)
    league.play()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for table, rows in league.rows.items():
        db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    db.executemany("INSERT INTO teams VALUES (?, ?, '')", [(f"t{i}", name) for i, name in enumerate(TEAMS)])
    db.executemany("INSERT INTO champions VALUES (?, ?)", [(f"c{i}", name) for i, name in enumerate(NAMES)])
    db.commit()
    db.close()
    return path
