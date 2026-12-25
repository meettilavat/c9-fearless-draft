"""`fearless` command: one entry point for setup and running the app.

  uv run fearless demo      start the app on http://localhost:8000, with the public record of pro matches
  uv run fearless update    add the games played since then
  uv run fearless setup     read the licensed GRID data into a local index and run the backtest
  uv run fearless serve     start the app with the GRID data once that is set up, with the public record before that
  uv run fearless mcp       answer an AI agent's questions, for Junie, Air or another MCP client
"""
from __future__ import annotations

import argparse
import os
import sys


def serve(host: str, port: int) -> None:
    import uvicorn
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from . import demo
    from .api import app
    from .config import DEMO, INDEX_PATH, SOURCE
    from .rosters import live
    if DEMO and not INDEX_PATH.exists():
        print("Making up a league...")
        demo.build()
    if SOURCE == "grid" and not INDEX_PATH.exists():
        sys.exit("There is no match data yet. Run `uv run fearless setup` first, or try `uv run fearless demo`.")
    print("Loading match data...")
    live()
    print(f"Fearless is running at http://{'localhost' if host == '127.0.0.1' else host}:{port}")
    # Only this computer can reach the app here. A web page could still get in under a name of its own that points to this
    # computer, and read the matches. So the app only answers to the names it really has.
    ours = TrustedHostMiddleware(app, allowed_hosts=["localhost", "127.0.0.1"]) if host in ("localhost", "127.0.0.1") else app
    uvicorn.run(ours, host=host, port=port, log_level="warning")


def update(ship: bool) -> None:
    from . import leaguepedia
    from .config import SOURCE
    found = leaguepedia.update()
    print(f"{found or 'No'} new game{'' if found == 1 else 's'}. The public record goes up to {leaguepedia.games()[-1]['start'][:10]}.")
    if ship:
        leaguepedia.ship()
        print(f"{leaguepedia.SHIPPED.name} has them too, so the next version of the app comes with them.")
    if found:
        print("The app shows them the next time it starts" + (" with `uv run fearless demo`." if SOURCE == "grid" else "."))


def main() -> None:
    ap = argparse.ArgumentParser(prog="fearless", description="Fearless: scouting and series planning for League of Legends")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("demo", "run the web app with the public record of pro matches"),
                       ("serve", "run the web app with the GRID data, or with the public record if it isn't set up")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--host", default="127.0.0.1")
        cmd.add_argument("--port", type=int, default=8000)
    cmd = sub.add_parser("update", help="add the games Leaguepedia has got since")
    cmd.add_argument("--ship", action="store_true", help="also put them into the file that comes with the app")
    sub.add_parser("setup", help="read the GRID data into a local index and run the backtest")
    mcp = sub.add_parser("mcp", help="answer questions from an AI agent over MCP (stdin and stdout)")
    mcp.add_argument("--demo", action="store_true", help="use the public record even if there is GRID data")
    args = ap.parse_args()
    # Read by config.py, so it has to be set before the imports below.
    if args.cmd == "demo" or args.cmd == "mcp" and args.demo:
        os.environ["FEARLESS_SOURCE"] = "public"
    if args.cmd == "setup":
        os.environ["FEARLESS_SOURCE"] = "grid"

    if args.cmd == "mcp":
        from .mcp_server import run
        run()
    elif args.cmd == "update":
        update(args.ship)
    elif args.cmd == "setup":
        from . import backtest, index
        sys.argv = ["fearless"]  # both read their own options
        index.main()
        backtest.main()
        print("\nReady. Start the app with:  uv run fearless serve")
    else:
        serve(args.host, args.port)


if __name__ == "__main__":
    main()
