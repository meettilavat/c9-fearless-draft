"""Paths. The GRID data is licensed for local use only: it lives outside this repo and is never committed."""
import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE.parents[1]
DATA_DIR = Path(os.environ.get("STL_DATA_DIR", PROJECT_ROOT.parent / "stl-hackathon-2026-grid-starter"))

# Where the matches come from. "grid": the licensed match data. "public": Leaguepedia's public record of pro matches.
# "demo": made-up teams and players, for tests and examples (see demo.py).
SOURCE = "demo" if os.environ.get("FEARLESS_DEMO") == "1" else os.environ.get("FEARLESS_SOURCE", "grid")
DEMO = SOURCE == "demo"

# Derived data contains GRID data too, so it goes to the git-ignored data/ folder.
INDEX_PATH = Path(os.environ.get("FEARLESS_INDEX", PROJECT_ROOT / "data" / {
    "grid": "index.sqlite", "public": "public.sqlite", "demo": "demo.sqlite"}[SOURCE]))

# Aggregate results of the backtest on real matches. They contain no match data, so they ship with the app.
RESULTS_PATH = PACKAGE / "results.json"


ROLES = ("top", "jungle", "mid", "bot", "support")



def shipped(name: str, source: str = SOURCE) -> Path:
    """A file that ships with the app and depends on where the matches come from: results.json or results_public.json."""
    return PACKAGE / (f"{name}_public.json" if source == "public" else f"{name}.json")
