"""The public record: reading Leaguepedia's answers (all invented here), keeping up with it, and the file that ships."""
import copy
import gzip
import io
import json
import re
from collections import Counter
from datetime import datetime, timedelta

import pytest

from fearless import api, config, leaguepedia as lp, rosters
from fearless.data import DRAFT_ORDER, Store, get_store
from fearless.draft import COMFORT_GAMES, DraftModel, fearless_locks_before

BLUE = dict(zip(config.ROLES, ("Gnar", "Vi", "Azir", "Jinx", "Rell")))
RED = dict(zip(config.ROLES, ("Sion", "Kha'Zix", "Ahri", "Ashe", "Nami")))
FOXES = "Acorn,Anvil (Ann Example),Apricot,Banjo,Barnacle"
HARBOR = "Biscuit,Bramble,Button,Candle,Clover"


def answer(**changes) -> dict:
    """A game as the site tells it: red picked first and missed its second ban."""
    first, second = ("Nami", "Kha&#039;Zix", "Ahri", "Sion", "Ashe"), ("Vi", "Rell", "Jinx", "Azir", "Gnar")
    game = {"match": "LCS/2026 Season/Summer Playoffs_Round 1_2", "n": "1", "at": "2026-07-04 19:00:00", "patch": "26.13",
            "blue": "Copper Foxes (2024 American Team)", "red": "Harborlight", "win": "Harborlight", "minutes": "31.516",
            "bplayers": FOXES, "rplayers": HARBOR, "bpicks": ",".join(BLUE.values()), "rpicks": "Sion,Kha&#039;Zix,Ahri,Ashe,Nami",
            "league": "League of Legends Championship Series", "tournament": "LCS 2026 Summer Playoffs", "bestof": "5"}
    game |= {f"{w}p{i}": c for w, five in (("f", first), ("s", second)) for i, c in enumerate(five, 1)}
    game |= {f"{w}b{i}": c for w, five in (("f", ("Zed", "None", "Zoe", "Zac", "Vex")), ("s", ("Lux", "Jax", "Lulu", "Sona", "Taric")))
             for i, c in enumerate(five, 1)}
    game |= {f"{s}{t}": str(n) for s, n in (("b", 7), ("r", 9)) for t in lp.TOTALS}
    return game | changes


# ---- one answer --------------------------------------------------------------------------------------
def test_an_answer_becomes_a_row():
    r = lp.clean(answer())
    assert (r["event"], r["best_of"], r["start"], r["minutes"]) == ("LCS - 2026 Summer Playoffs", "5", "2026-07-04 19:00", "31.5")
    assert (r["blue"], r["red"], r["winner"], r["first"], r["kills"]) == ("Copper Foxes", "Harborlight", "red", "red", "7-9")
    assert r["draft"].split(",") == ["Zed", "Lux", "", "Jax", "Zoe", "Lulu", "Nami", "Vi", "Rell", "Kha'Zix", "Ahri", "Jinx",
                                     "Sona", "Zac", "Taric", "Vex", "Azir", "Sion", "Ashe", "Gnar"]
    # The real name is gone, and the same person still gets the same name every time.
    assert re.fullmatch(r"Acorn,Anvil#[0-9a-f]{4},Apricot,Banjo,Barnacle", r["blue_players"])
    assert r["blue_players"] != lp.clean(answer(bplayers=FOXES.replace("Ann", "Another")))["blue_players"]


@pytest.mark.parametrize("league, tournament, event", [
    ("World Championship", "Worlds 2026 Main Event", "Worlds - 2026 Main Event"),
    ("World Championship", "LPL 2026 Regional Finals", "LPL - 2026 Regional Finals"),  # filed under Worlds, but it's China's
    ("LCK Challengers League", "LCK CL 2026 Kickoff", "LCK CL - 2026 Kickoff"),
    ("Esports World Cup", "Esports World Cup 2026", "EWC - 2026"),
    ("A New League", "A New League 2027 Spring", "A New League - 2027 Spring"),
])
def test_the_league_comes_first(league, tournament, event):
    assert lp.event(league, tournament) == event


@pytest.mark.parametrize("missing", [
    {"win": ""}, {"bplayers": "Acorn"}, {"rpicks": "Sion,None,Ahri,Ashe,Nami"}, {"league": "Esports Nations Cup"}, {"at": "2024-12-31 23:00:00"}])
def test_a_game_the_app_cant_use_is_left_out(missing):
    assert lp.clean(answer(**missing)) is None


@pytest.mark.parametrize("changes", [
    {f"{w}{kind}{i}": None for w in "fs" for kind in "pb" for i in range(1, 6)} | {"rpicks": "Gnar,Kha&#039;Zix,Ahri,Ashe,Nami"},
    {"fp1": None}, {"fp1": "Vi"}])
def test_a_game_without_a_proper_draft_keeps_its_result(changes):
    """Some cups play the last game blind: no bans, and both top laners may be on Gnar."""
    r = lp.clean(answer(**changes))
    assert (r["draft"], r["first"], r["winner"]) == ("", "", "red") and r["red_picks"].endswith("Kha'Zix,Ahri,Ashe,Nami")


# ---- the index ----------------------------------------------------------------------------------------
@pytest.fixture
def small(tmp_path) -> Store:
    """Two games of a series, two of a team that changes its name, and one in a second division."""
    korea = {"league": "LoL Champions Korea", "tournament": "LCK 2025 Rounds 1-2", "bestof": None}
    rows = [answer(), answer(n="2", at="2026-07-04 20:10:00", blue="Harborlight", red="Copper Foxes (2024 American Team)",
                             bplayers=HARBOR, rplayers=FOXES),
            answer(match="LCK/2025_Week 1_1", at="2025-03-01 09:00:00", blue="DN Freecs", win="DN Freecs", patch="25.05", **korea),
            answer(match="LCK/2026_Week 1_1", at="2026-08-01 09:00:00", blue="DN SOOPers", win="DN SOOPers", patch=None, **korea),
            answer(match="NACL/2026_Week 1_1", at="2026-05-02 01:00:00", league="North American Challengers League",
                   tournament="NACL 2026 Spring", bplayers="Compass,Cricket,Domino,Dumpling,Fennel")]
    lp.write(tmp_path / "games.tsv.gz", map(lp.clean, rows))
    lp.build(tmp_path / "public.sqlite", lp.read(tmp_path / "games.tsv.gz").values())
    return Store(tmp_path / "public.sqlite")


def test_the_index_has_what_the_app_reads(small):
    s = small
    g = next(g for g in s.valid_games if g.number == 1 and g.league == "LCS")
    assert (s.team_name(g.blue), s.team_name(g.red), s.team_name(g.winner), g.patch) == ("Copper Foxes", "Harborlight", "Harborlight", "26.13")
    assert g.first_side == "red" and len(g.draft) == 19 and [d.seq for d in g.draft if d.action == "pick"][0] == 7  # the missed ban leaves a gap
    assert {p.role: p.champion for p in g.picks if p.side == "red"} == RED and g.duration_s == 1890
    assert (g.team_stats[g.red]["dragons"], g.stage, g.objectives, g.snapshots) == (9, "Round 1", [], [])
    assert s.series[g.series_id].format == "best-of-5" and int(g.series_id) > 0
    korea = [x for x in s.valid_games if x.league == "LCK"]
    assert {s.series[x.series_id].format for x in korea} == {"best-of-1"}  # worked out from the result
    assert [x.patch for x in korea] == ["25.05", "25.05"]  # nobody typed in the second one
    renamed = s.find_team("DN SOOPers")
    assert len(s.games_by_team[renamed]) == 2 and s.teams[renamed]["other_names"] == "DN Freecs"


def test_second_divisions_only_tell_what_a_player_can_play(small):
    assert len(small.valid_games) == 4 and len(small.second_division) == 10 and "NACL" not in {x.league for x in small.series.values()}
    model = DraftModel(small)
    m = rosters.with_second_division(model)
    compass = next(p for p, n in m.player_name.items() if n == "Compass")
    assert compass not in model.player_name and {c: (e.games, e.wins) for c, e in m.player_pool[compass].items()} == {"Gnar": (1, 0)}
    biscuit = next(p for p, n in m.player_name.items() if n == "Biscuit")
    assert m.player_pool[biscuit]["Sion"].games == model.player_pool[biscuit]["Sion"].games + 1 and m.player_role[biscuit]["top"] == 5
    assert (m.presence == model.presence).all() and m.team_pick is model.team_pick and m.lineup == model.lineup


def test_a_second_division_game_weighs_as_much_as_any_other():
    model = DraftModel(get_store())
    player = next(iter(model.lineup.values()))["mid"]
    store = copy.copy(model.store)
    store.second_division = [(g.started_at.isoformat(), p.team_id, p.role, "twin", "Twin", p.champion, int(p.won))
                             for g in model.games for p in g.picks if p.player_id == player]
    model.store = store
    m = rosters.with_second_division(model)
    assert m.player_role["twin"] == model.player_role[player]
    for champion, e in model.player_pool[player].items():
        twin = m.player_pool["twin"][champion]
        assert (twin.games, twin.wins, twin.weight) == (e.games, e.wins, pytest.approx(e.weight))


def test_the_index_is_made_again_only_when_the_games_change(tmp_path, monkeypatch):
    monkeypatch.setattr(lp, "SHIPPED", tmp_path / "shipped.tsv.gz")
    monkeypatch.setattr(lp, "NEWER", tmp_path / "newer.tsv.gz")
    built = []
    make = lp.build
    monkeypatch.setattr(lp, "build", lambda *a: built.append(1) or make(*a))
    out = tmp_path / "data" / "public.sqlite"
    lp.write(lp.SHIPPED, [lp.clean(answer())])
    lp.refresh(out)
    lp.refresh(out)
    assert len(built) == 1 and len(Store(out).valid_games) == 1
    ids = set(Store(out).teams)
    lp.write(lp.NEWER, [lp.clean(answer(n="2", at="2026-07-04 20:00:00"))])
    lp.refresh(out)
    assert len(built) == 2 and len(Store(out).valid_games) == 2 and set(Store(out).teams) == ids


def test_an_index_that_is_open_elsewhere_stays_as_it_is(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(lp, "SHIPPED", tmp_path / "shipped.tsv.gz")
    monkeypatch.setattr(lp, "NEWER", tmp_path / "newer.tsv.gz")
    lp.write(lp.SHIPPED, [lp.clean(answer())])
    out = tmp_path / "public.sqlite"
    lp.refresh(out)
    lp.write(lp.NEWER, [lp.clean(answer(n="2", at="2026-07-04 20:00:00"))])

    def replace(self, target):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(type(out), "replace", replace)
    lp.refresh(out)
    said = capsys.readouterr()
    assert "Another program has public.sqlite open" in said.err and not said.out  # an agent's client reads stdout
    assert len(Store(out).valid_games) == 1


# ---- fearless update -----------------------------------------------------------------------------------
@pytest.fixture
def site(tmp_path, monkeypatch):
    """Leaguepedia, but invented: 25 games, 10 per answer, and `site.says` for what it does instead of answering."""
    monkeypatch.setattr(lp, "SHIPPED", tmp_path / "shipped.tsv.gz")
    monkeypatch.setattr(lp, "NEWER", tmp_path / "newer.tsv.gz")
    monkeypatch.setattr(lp, "PAGE", 10)
    start = datetime(2026, 7, 1, 18)

    class Site:
        def __init__(self):
            self.rows = [answer(match=f"LCS/2026_Week 1_{i // 2}", n=str(i % 2 + 1), at=(start + timedelta(hours=6 * (i // 2))).isoformat(" "))
                         for i in range(25)]
            self.says, self.asked, self.waited = [], [], []

        def ask(self, query):
            since = re.search(r">= '([^']+)'", query["where"])[1]
            self.asked.append(since)
            if self.says and (no := self.says.pop(0)):
                raise lp.NoAnswer(no)
            return [r for r in self.rows if r["at"] >= since][:int(query["limit"])]

        def update(self) -> int:
            return lp.update(self.ask, self.waited.append)
    s = Site()
    lp.write(lp.SHIPPED, [lp.clean(r) for r in s.rows[:4]])
    return s


def test_an_update_asks_page_by_page_and_takes_its_time(site):
    assert site.update() == 21 and len(lp.games()) == 25
    assert site.asked[0] == "2026-06-18" and len(site.asked) == 3 and site.waited == [lp.PAUSE] * 2
    assert len(lp.read(lp.NEWER)) == 21  # the ones that ship with the app aren't kept twice
    site.asked.clear()
    before = lp.stamp()
    assert site.update() == 0 and site.asked[0] == "2026-06-20"  # two weeks before the last one: some are typed in late
    assert lp.stamp() == before


def test_an_update_without_news_leaves_nothing_behind(site):
    del site.rows[4:]
    assert site.update() == 0 and not lp.NEWER.exists()


def test_a_no_from_the_site_costs_nothing(site, capsys):
    site.says = [None, "ratelimited", "ratelimited", "ratelimited"]
    assert site.update() == 6 and len(lp.games()) == 10  # what came before the no
    assert site.waited == [lp.PAUSE, *lp.BREAKS] and "ratelimited" in capsys.readouterr().out
    site.says = ["ratelimited"]
    assert site.update() == 15 and len(lp.games()) == 25


def test_a_correction_replaces_the_game(site):
    site.rows[3] = answer(match="LCS/2026_Week 1_1", n="2", at=site.rows[3]["at"], win="Copper Foxes (2024 American Team)")
    assert site.update() == 21 and lp.games()[3]["winner"] == "blue"
    lp.ship()
    assert not lp.NEWER.exists() and len(lp.read(lp.SHIPPED)) == 25 and lp.games()[3]["winner"] == "blue"


@pytest.mark.parametrize("packed", [False, True])
def test_what_the_site_says(monkeypatch, packed):
    seen = []

    def reply(body: dict):
        def urlopen(request, timeout):
            seen.append(request)
            text = json.dumps(body).encode()
            r = io.BytesIO(gzip.compress(text) if packed else text)
            r.headers = {"Content-Encoding": "gzip"} if packed else {}
            return r
        monkeypatch.setattr(lp, "urlopen", urlopen)
    reply({"cargoquery": [{"title": {"id": "1"}}]})
    assert lp.ask(lp.question("2026-07-01")) == [{"id": "1"}]
    assert seen[0].full_url.startswith("https://lol.fandom.com/api.php?") and "@" not in seen[0].headers["User-agent"]
    reply({"error": {"code": "ratelimited", "info": "You've exceeded your rate limit."}})  # with status 200
    with pytest.raises(lp.NoAnswer, match="ratelimited"):
        lp.ask(lp.question("2026-07-01"))

    def offline(request, timeout):
        raise TimeoutError("timed out")
    monkeypatch.setattr(lp, "urlopen", offline)
    with pytest.raises(lp.NoAnswer, match="timed out"):
        lp.ask(lp.question("2026-07-01"))


# ---- which matches the app starts with ------------------------------------------------------------------
@pytest.mark.parametrize("env, set_up, source", [
    ({}, False, "public"), ({}, True, "grid"), ({"FEARLESS_SOURCE": "public"}, True, "public"),
    ({"FEARLESS_DEMO": "1", "FEARLESS_SOURCE": "public"}, True, "demo"), ({"FEARLESS_INDEX": "x.sqlite"}, False, "grid")])
def test_the_licensed_data_is_used_once_it_is_set_up(monkeypatch, tmp_path, env, set_up, source):
    for name in ("FEARLESS_DEMO", "FEARLESS_SOURCE", "FEARLESS_INDEX"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(config, "GRID_INDEX", tmp_path / "index.sqlite")
    if set_up:
        config.GRID_INDEX.touch()
    assert config.chosen_source() == source


# ---- the file that ships ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def shipped() -> dict[str, dict]:
    return lp.read(lp.SHIPPED)


@pytest.fixture(scope="module")
def public(shipped, tmp_path_factory) -> Store:
    """The games up to the day somebody typed in the line-ups. Later ones replace them, team by team."""
    until = json.loads(rosters.ROSTER_PATH.read_text(encoding="utf-8"))["checked"]
    out = tmp_path_factory.mktemp("public") / "public.sqlite"
    lp.build(out, [r for r in shipped.values() if r["start"][:10] <= until])
    return Store(out)


@pytest.fixture(scope="module")
def model(public) -> DraftModel:
    return rosters.with_second_division(DraftModel(public))


def test_the_shipped_games_are_whole(shipped):
    assert len(shipped) > 8000 and lp.SHIPPED.stat().st_size < 1_500_000
    assert sum(not r["draft"] for r in shipped.values()) < len(shipped) / 100
    for key, r in shipped.items():
        assert all(len(set(r[f"{s}_{what}"].split(",")) - {""}) == 5 for s in ("blue", "red") for what in ("picks", "players")), key
        assert r["winner"] in ("blue", "red") and re.fullmatch(r"(\d\d\.(S1\.)?\d+)?", r["patch"]) and r["start"] >= lp.FIRST_DAY, key
        if not r["draft"]:
            continue
        picks = [c for s in ("blue", "red") for c in r[f"{s}_picks"].split(",")]
        draft = r["draft"].split(",")
        assert len(set(picks)) == 10 and r["first"] in ("blue", "red"), key
        side = {"first": r["first"], "second": "red" if r["first"] == "blue" else "blue"}
        for s in ("blue", "red"):  # what a side drafted is what it played
            assert {c for (a, w), c in zip(DRAFT_ORDER, draft, strict=True) if a == "pick" and side[w] == s} == set(r[f"{s}_picks"].split(",")), key
        assert not {c for (a, _), c in zip(DRAFT_ORDER, draft) if a == "ban"} & set(picks), key


def test_the_shipped_file_says_where_it_comes_from_and_leaves_real_names_out(shipped):
    notice = lp.SHIPPED.with_name("leaguepedia.txt").read_text(encoding="utf-8")
    assert "https://lol.fandom.com" in notice and "https://creativecommons.org/licenses/by-sa/3.0/" in notice and "What we changed" in notice
    for r in shipped.values():
        for name in (r["blue"], r["red"], *r["blue_players"].split(","), *r["red_players"].split(",")):
            assert re.fullmatch(r"[^()\t]+?(#[0-9a-f]{4})?", name), name


def test_fearless_holds_in_the_shipped_series(public):
    for g in public.valid_games:
        if g.started_at.year == 2026 and g.draft:
            assert not fearless_locks_before(public, g) & {p.champion for p in g.picks}, (g.event, g.stage, g.started_at)


def test_the_team_list_has_the_first_divisions_and_nobody_else(public, model, monkeypatch):
    live = rosters.with_reported_rosters(model)
    monkeypatch.setattr(api, "SOURCE", "public")
    monkeypatch.setattr(api, "get_store", lambda: public)
    monkeypatch.setattr(rosters, "live", lambda: live)
    meta = api.meta()
    names = {t["id"]: t["name"] for t in meta["teams"]}
    assert (names[meta["us"]], names[meta["them"]]) == ("Cloud9", "LYON") and len(set(names.values())) == len(names) < len(public.teams) / 2
    assert [bool(t["roster"]) for t in meta["teams"]] == [True] * 8 + [False] * (len(names) - 8)
    # T1's last game was at Worlds. The Americas had leagues with other names in 2025.
    assert Counter(t["league"] for t in meta["teams"]) == {"LCS": 8, "LPL": 14, "LCK": 10, "LEC": 10, "LCP": 8, "CBLOL": 8}
    # Out of the league, a university, guests for a month, a national team, and one that changed its name.
    assert not {"Dignitas", "Maryville University", "Los Ratones", "Vietnam", "BRION"} & set(names.values())


def test_a_reported_line_up_counts_until_the_team_plays_again(public, model, tmp_path):
    data = json.loads(rosters.ROSTER_PATH.read_text(encoding="utf-8")) | {"checked": "2026-09-20"}
    (tmp_path / "rosters.json").write_text(json.dumps(data), encoding="utf-8")
    m, info = rosters.with_reported_rosters(model, tmp_path / "rosters.json")
    assert {m.team_name(t) for t in info} == {"Sentinels", "OpTic Gaming"}
    cloud9 = public.find_team("Cloud9")
    assert m.lineup[cloud9] == model.lineup[cloud9]
    # The list has the whole league. Who isn't on it and hasn't played since is out.
    assert public.find_team("Dignitas") not in m.lineup and public.find_team("Maryville University") in m.lineup


def test_a_newcomers_pool_stays_once_their_team_has_played(public, model, tmp_path):
    """Their last match knows who plays, but not what a newcomer played before."""
    real = json.loads(rosters.ROSTER_PATH.read_text(encoding="utf-8"))
    player, team, role = next((p, t, r) for t, e in real["teams"].items() for r, p in e["lineup"].items() if p in real["pools"])
    pid = next(p for p, n in rosters.with_reported_rosters(model)[0].player_name.items() if n == player)
    pools = []
    for checked in (real["checked"], "2020-01-01"):  # the second time, every team has played since
        (tmp_path / "rosters.json").write_text(json.dumps(real | {"checked": checked}), encoding="utf-8")
        m, info = rosters.with_reported_rosters(model, tmp_path / "rosters.json")
        pools.append(m.player_pool.get(pid))
    assert team not in {m.team_name(t) for t in info} and pools[0] and pools[1] == pools[0], role


def test_an_update_that_is_stopped_leaves_the_file_as_it_was(site, monkeypatch):
    before = lp.SHIPPED.read_bytes()

    def full(self, data):
        self.open("wb").close()
        raise OSError("No space left on device")
    monkeypatch.setattr(lp.Path, "write_bytes", full)
    with pytest.raises(OSError):
        lp.write(lp.SHIPPED, [])
    assert lp.SHIPPED.read_bytes() == before


def test_every_lcs_player_of_2027_is_known_and_nobody_is_mixed_up(model):
    m, info = rosters.with_reported_rosters(model)
    data = json.loads(rosters.ROSTER_PATH.read_text(encoding="utf-8"))
    names = Counter(rosters.norm(n) for n in m.player_name.values())
    assert {m.team_name(t) for t in info} == {"Cloud9", "LYON", "Shopify Rebellion", "Disguised", "Team Liquid", "FlyQuest",
                                              "Sentinels", "OpTic Gaming"}
    for team in info:
        for role, player in m.lineup[team].items():
            assert names[rosters.norm(m.player_name[player])] == 1, m.player_name[player]
            comfort = sum(e.games >= COMFORT_GAMES for e in m.pool(player))
            assert comfort >= 5, f"{m.player_name[player]}, {role}: {comfort}"
    typed = {m.player_name[p] for p in m.edited}
    assert typed == {"Yakkey", "Yukino", "Toasty"} < set(data["pools"])  # Europe's second divisions aren't in the record
