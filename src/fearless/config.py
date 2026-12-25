"""Paths and where the matches come from. The GRID data is licensed for local use only: it lives outside this repo and
is never committed. Without it the app uses the public record that ships with it."""
import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE.parents[1]
DATA_DIR = Path(os.environ.get("STL_DATA_DIR", PROJECT_ROOT.parent / "stl-hackathon-2026-grid-starter"))

# Derived data contains GRID data too, so it goes to the git-ignored data/ folder.
GRID_INDEX = PROJECT_ROOT / "data" / "index.sqlite"
PUBLIC_INDEX = GRID_INDEX.with_name("public.sqlite")


def chosen_source() -> str:
    """"grid": the licensed match data, once `fearless setup` has read it. "public": Leaguepedia's record of pro matches
    (see leaguepedia.py). "demo": made-up teams and players, for tests and examples (see demo.py)."""
    if os.environ.get("FEARLESS_DEMO") == "1":
        return "demo"
    default = "grid" if "FEARLESS_INDEX" in os.environ or GRID_INDEX.exists() else "public"
    return os.environ.get("FEARLESS_SOURCE", default)


SOURCE = chosen_source()
DEMO = SOURCE == "demo"
INDEX_PATH = Path(os.environ.get("FEARLESS_INDEX", {
    "grid": GRID_INDEX, "public": PUBLIC_INDEX, "demo": GRID_INDEX.with_name("demo.sqlite")}[SOURCE]))

# Aggregate results of the backtest on real matches. They contain no match data, so they ship with the app.
RESULTS_PATH = PACKAGE / "results.json"

ROLES = ("top", "jungle", "mid", "bot", "support")


def shipped(name: str, source: str = SOURCE) -> Path:
    """A file that ships with the app and depends on where the matches come from: results.json or results_public.json."""
    return PACKAGE / (f"{name}_public.json" if source == "public" else f"{name}.json")
