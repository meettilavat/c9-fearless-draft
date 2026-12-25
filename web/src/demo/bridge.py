"""Answers the app's requests inside the browser: the same FastAPI app, without a server and without threads.

Python in the browser can't start threads. FastAPI hands ordinary endpoints to a thread pool and the planner may use one
of its own, so both get a stand-in that does the work on the spot. The fearless package itself runs unchanged.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import gc
import pickle
import sys
import time
import traceback
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from urllib.parse import unquote

import anyio.to_thread


async def _run_here(func, *args, **_options):
    await asyncio.sleep(0)  # lets a waiting message in, such as the app closing a stream
    return func(*args)


class _RunHere(concurrent.futures.Executor):
    """Does each job as it is handed in."""

    def __init__(self, *_args, **_options):
        pass

    def submit(self, fn, /, *args, **options):
        job = concurrent.futures.Future()
        try:
            job.set_result(fn(*args, **options))
        except Exception as error:
            job.set_exception(error)
        return job


anyio.to_thread.run_sync = _run_here
concurrent.futures.ThreadPoolExecutor = concurrent.futures.ProcessPoolExecutor = _RunHere

from fearless import config, data, draft, rosters  # noqa: E402  (the stand-ins have to be there first)
from fearless.api import app  # noqa: E402


def keep() -> bytes:
    """The matches, read and counted. The build does that once and puts the result next to the app."""
    return pickle.dumps(draft.get_model(data.get_store()).with_rosters({}), protocol=5)


def load(kept: memoryview | None = None) -> None:
    """Get everything ready that the first question would otherwise wait for. With what the build kept, it takes half a second
    instead of three."""
    gc.disable()  # or it goes through all of it again and again while it comes in
    if kept:
        model = pickle.loads(kept)
        data._STORE, draft._MODEL_CACHE["latest"] = model.store, model
    rosters.live()
    gc.freeze()  # nothing of this goes away
    gc.enable()


_pause: ContextVar[Callable[[], Awaitable] | None] = ContextVar("pause", default=None)  # belongs to the question being answered
_OURS, _worked_since = str(config.PACKAGE), time.monotonic()


def _step_aside(code, _offset):
    """A long simulation would hold up everything asked after it. So every tenth of a second it asks for a pause and waits
    until that is over. Python calls this whenever a function starts, and the start of one of ours is a good moment."""
    global _worked_since
    if not code.co_filename.startswith(_OURS):
        return sys.monitoring.DISABLE
    if time.monotonic() - _worked_since > 0.1:
        if (pause := _pause.get()) and can_run_sync():
            run_sync(pause())
        _worked_since = time.monotonic()


if sys.platform == "emscripten":  # not in the tests
    from pyodide.ffi import can_run_sync, run_sync

    _TOOL, _STARTED = sys.monitoring.PROFILER_ID, sys.monitoring.events.PY_START
    sys.monitoring.use_tool_id(_TOOL, "fearless")
    sys.monitoring.register_callback(_TOOL, _STARTED, _step_aside)
    sys.monitoring.set_events(_TOOL, _STARTED)


async def answer(method: str, target: str, body: str, begin: Callable[[int, str], None], part: Callable[[bytes, bool], None],
                 gone: Awaitable, pause: Callable[[], Awaitable] | None = None) -> None:
    """Run one request through the app. `begin` gets the status and content type, `part` each piece of the body and whether
    more will follow. `gone` finishes when nobody is waiting for the answer any more. `pause` is called every tenth of a
    second in a long simulation."""
    _pause.set(pause)
    path, _, query = target.partition("?")
    question = [{"type": "http.request", "body": body.encode(), "more_body": False}]
    begun = False

    async def receive() -> dict:
        if question:
            return question.pop()
        await gone
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        nonlocal begun
        if message["type"] == "http.response.start":
            begun = True
            begin(message["status"], dict(message["headers"]).get(b"content-type", b"").decode())
        elif message.get("body"):
            part(message["body"], message.get("more_body", False))

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": method,
             "scheme": "https", "server": ("browser", 443), "client": None, "root_path": "", "path": unquote(path),
             "raw_path": path.encode(), "query_string": query.encode(), "headers": [(b"content-type", b"application/json")]}
    try:
        await app(scope, receive, send)
    except Exception:  # the app has already answered with a 500, or never got that far
        traceback.print_exc()
        if not begun:
            begin(500, "application/json")
