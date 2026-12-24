"""All tests run on the made-up league from demo.py, so they need no GRID data and never touch the real index."""
import os
import tempfile
from pathlib import Path

FOLDER = tempfile.TemporaryDirectory(prefix="fearless-tests-", ignore_cleanup_errors=True)  # removed when the tests end
INDEX = Path(FOLDER.name) / "demo.sqlite"
os.environ["FEARLESS_DEMO"] = "1"  # config.py reads these when it is first imported
os.environ["FEARLESS_INDEX"] = str(INDEX)

from fearless import demo  # noqa: E402

demo.build(INDEX)
