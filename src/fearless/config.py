"""Paths. The GRID data is licensed for local use only: it lives outside this repo and is never committed."""
import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE.parents[1]
DATA_DIR = Path(os.environ.get("STL_DATA_DIR", PROJECT_ROOT.parent / "stl-hackathon-2026-grid-starter"))

# Made-up teams and players, for trying the app without the licensed data (see demo.py).
DEMO = os.environ.get("FEARLESS_DEMO") == "1"

# Derived data contains GRID data too, so it goes to the git-ignored data/ folder.
INDEX_PATH = Path(os.environ.get("FEARLESS_INDEX", PROJECT_ROOT / "data" / ("demo.sqlite" if DEMO else "index.sqlite")))

# Aggregate results of the backtest on real matches. They contain no match data, so they ship with the app.
RESULTS_PATH = PACKAGE / "results.json"

ROLES = ("top", "jungle", "mid", "bot", "support")
