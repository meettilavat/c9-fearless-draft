"""The files that make this repository work in JetBrains tools. Nothing else notices when they fall behind the code."""
import json
import re
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

import pytest

from fearless import api
from fearless.config import INDEX_PATH

ROOT = Path(__file__).resolve().parents[1]


def read(path: str | Path) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def shared() -> list[Path]:
    """What a commit could contain: the files git tracks, and new ones it doesn't ignore."""
    try:
        listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                                capture_output=True, encoding="utf-8", check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [f for f in map(Path, filter(None, listed.split("\0"))) if (ROOT / f).is_file()]


def test_no_match_data_and_no_personal_paths_are_shared(shared):
    for f in shared:
        assert f.parts[0] != "data" and f.suffix not in {".sqlite", ".jsonl", ".zst", ".parquet", ".duckdb"}, f
        if f.suffix in {".xml", ".iml", ".json", ".http", ".sql", ".sh", ".yaml", ".yml"}:
            own_path = re.search(r"\b[A-Za-z]:[\\/](?!/)|/(Users|home)/\w", read(f))
            assert not own_path, f"{f} has somebody's own path in it"


def test_configuration_files_parse(shared):
    for f in shared:
        if f.suffix == ".json" and f.parts[0] != "web":  # building the web app checks its own
            json.loads(read(f))
        elif f.suffix in {".xml", ".iml"}:
            ET.parse(ROOT / f)


def test_links_in_the_documents_lead_somewhere(shared):
    for f in shared:
        if f.suffix == ".md":
            for link in re.findall(r"]\((?!https?:|#)([^)#]+)", read(f)):
                assert (ROOT / f.parent / link).exists(), f"{f}: {link}"


def test_run_configurations_start_things_that_exist():
    scripts = json.loads(read("web/package.json"))["scripts"]
    for f in (ROOT / ".idea" / "runConfigurations").glob("*.xml"):
        text = read(f)
        for path in re.findall(r'\$PROJECT_DIR\$/([^"&]+)', text):
            assert (ROOT / path).exists(), f"{f.name}: {path}"
        assert set(re.findall(r'<script value="([^"]+)"', text)) <= set(scripts), f.name
        assert all(map(find_spec, re.findall(r'"SCRIPT_NAME" value="([^"]+)"', text))), f.name


def test_every_agent_starts_the_same_server():
    for f in (".mcp.json", ".junie/mcp/mcp.json"):
        server = json.loads(read(f))["mcpServers"]["fearless"]
        assert [server["command"], *server["args"]] == ["uv", "run", "python", "-m", "fearless.cli", "mcp"], f


def test_every_endpoint_has_a_request_to_try_it_with():
    requests = re.findall(r"^(GET|POST) \{\{host}}([^?\s]+)", read("requests/api.http") + read("requests/follow.http"), re.M)
    for route in api.app.routes:
        if route.path.startswith("/api/"):
            assert any(method in route.methods and route.path_regex.match(path) for method, path in requests), \
                f"requests/ has nothing for {route.path}"


def test_the_scouting_queries_agree_with_the_app():
    queries = re.findall(r"^(?:WITH|SELECT)\b.*?;$", read("sql/scouting.sql").replace("LYON", "Kestrel Point"), re.M | re.S)
    with closing(sqlite3.connect(INDEX_PATH)) as db:
        pools, by_game, fallbacks, bans, sides = (db.execute(q).fetchall() for q in queries)
    kestrel = next(t["id"] for t in api.meta()["teams"] if t["name"] == "Kestrel Point")
    report = api.scout(api.ScoutRequest(team=kestrel))
    assert {(player, champion, games, won) for player, _, champion, games, won, _ in pools} == {
        (p["player"], c["champion"], c["games"], c["wins"]) for p in report["players"] for c in p["champions"]}
    for game, picks, theirs, league in by_game:
        team, everyone = (next(r for r in report["by_game"][who] if r["game"] == game) for who in ("team", "league"))
        assert picks == team["picks"]
        assert [theirs, league] == pytest.approx([100 * (1 - who["comfort"]) for who in (team, everyone)], abs=0.6)
    assert fallbacks and all(games_before < 3 for *_, games_before, _ in fallbacks)
    against = {b["champion"]: b["games"] for b in report["draft"]["banned_against"]}
    assert [n for _, n, *_ in bans[:3]] == sorted(against.values(), reverse=True)[:3]
    assert all(against.get(c, n) == n for c, n, *_ in bans)  # the app lists fewer, and orders equals its own way
    record = [(s["side"], s["order"], s["games"], s["wins"]) for s in report["setups"] if s["games"]]
    assert sorted(sides) == sorted(record)
