"""`fearless` command: one entry point for setup and running the app.

  uv run fearless setup     read the GRID data into a local index and run the backtest
  uv run fearless serve     start the app on http://localhost:8000
  uv run fearless demo      start the app on made-up data: no GRID data needed
  uv run fearless mcp       answer an AI agent's questions, for Junie, Air or another MCP client
"""
from __future__ import annotations

import argparse
import os
import sys
from importlib import reload


def serve(host: str, port: int) -> None:
    import uvicorn

    from .config import INDEX_PATH
    from .rosters import live
    if not INDEX_PATH.exists():
        sys.exit("There is no match data yet. Run `uv run fearless setup` first, or try `uv run fearless demo`.")
    print("Loading match data...")
    live()
    print(f"Fearless is running at http://{'localhost' if host == '127.0.0.1' else host}:{port}")
    uvicorn.run("fearless.api:app", host=host, port=port, log_level="warning")


def answer_agents() -> None:
    """Real matches if there are any. In a fresh clone the made-up league answers instead, and says so every time."""
    from . import config
    if "FEARLESS_INDEX" not in os.environ and not config.INDEX_PATH.exists():
        os.environ["FEARLESS_DEMO"] = "1"
        reload(config)
    from .mcp_server import run
    run()


def main() -> None:
    ap = argparse.ArgumentParser(prog="fearless", description="Fearless: scouting and series planning for League of Legends")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="read the GRID data into a local index and run the backtest")
    for name, text in (("serve", "run the web app"), ("demo", "run the web app on made-up data")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--host", default="127.0.0.1")
        cmd.add_argument("--port", type=int, default=8000)
    mcp = sub.add_parser("mcp", help="answer questions from an AI agent over MCP (stdin and stdout)")
    mcp.add_argument("--demo", action="store_true", help="use made-up data even if there is match data")
    args = ap.parse_args()
    if args.cmd == "demo" or args.cmd == "mcp" and args.demo:
        os.environ["FEARLESS_DEMO"] = "1"  # read by config.py, so it has to be set before the imports below
    if args.cmd == "mcp":
        answer_agents()
        return

    from . import backtest, index
    from .config import INDEX_PATH
    sys.argv = ["fearless"]  # both commands below read their own options
    if args.cmd == "setup":
        index.main()
        backtest.main()
        print("\nReady. Start the app with:  uv run fearless serve")
        return
    if args.cmd == "demo" and not INDEX_PATH.exists():
        from . import demo
        print("Making up a league...")
        demo.build()
    serve(args.host, args.port)


if __name__ == "__main__":
    main()
