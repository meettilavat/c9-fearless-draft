"""The demo in the browser answers like the server, in a Python that can't start threads, as in the browser."""
import json
import os
import re
import subprocess
import sys

from fastapi.testclient import TestClient

from fearless.api import app
from fearless.config import PROJECT_ROOT

# In a process of its own, because the bridge swaps out the thread pools for good.
IN_THE_BROWSER = """
import asyncio, json, sys, threading

def start(self):
    raise RuntimeError("can't start new thread")
threading.Thread.start = start
import bridge
from fearless import data, draft
read = data.get_store()
bridge.load(memoryview(bridge.keep()))  # in the browser, the matches come ready-made
assert data.get_store() is not read and draft.get_model(data.get_store()).store is data.get_store()

async def ask(method, target, body="", stay=None):
    answer, gone = {"parts": []}, asyncio.Event()
    def part(text, more):
        answer["parts"].append((text.decode(), more))
        if len(answer["parts"]) == stay:
            gone.set()
    await bridge.answer(method, target, body, lambda *start: answer.update(start=start), part, gone.wait())
    return answer

async def main():
    asked = [await ask(*question) for question in json.load(sys.stdin)]
    print(json.dumps({"asked": asked, **{name: await ask("GET", "/" + name, stay=3) for name in ADDED}}))

ADDED = []
"""
A_STREAM = """
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
bridge.app, ADDED = FastAPI(), ["count", "broken"]

@bridge.app.get("/count")
def count():
    return StreamingResponse(map(str, range(1000)), media_type="text/event-stream")

@bridge.app.get("/broken")
def broken():
    return 1 / 0
"""


def in_the_browser(questions, more=""):
    paths = os.pathsep.join(map(str, (PROJECT_ROOT / "src", PROJECT_ROOT / "web" / "src" / "demo")))
    done = subprocess.run([sys.executable, "-c", IN_THE_BROWSER + more + "\nasyncio.run(main())"], input=json.dumps(questions),
                          capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": paths, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_browser_gives_the_same_answers():
    server = TestClient(app, raise_server_exceptions=False)
    meta = server.get("/api/meta").json()
    us, them = meta["us"], meta["them"]
    a_series = server.get("/api/series?limit=1").json()[0]["series_id"]
    questions = [("GET", path, "") for path in (
        "/api/meta", f"/api/players/{meta['teams'][0]['lineup']['top']['id']}", "/api/players/new:Some%20One", f"/api/series?limit=3&team={them}",
        f"/api/series/{a_series}", "/api/series/unknown", "/api/proof", "/api/evidence",
        f"/api/meetings?us={us}&them={them}", f"/api/follow/{a_series}", "/api/unknown")]
    questions += [("POST", path, json.dumps(body)) for path, body in (
        ("/api/plan", {"us": us, "them": them, "best_of": 3}), ("/api/practice", {"us": us, "them": them, "best_of": 3}),
        ("/api/worth", {"us": us, "them": them, "best_of": 3, "role": "mid"}), ("/api/plan", {"us": us, "them": us}), ("/api/plan", {"us": us}),
        ("/api/scout", {"team": them}), ("/api/draft", {"us": us, "them": them}))]

    answers = in_the_browser(questions)["asked"]
    for (method, target, body), answer in zip(questions, answers, strict=True):
        expected = server.request(method, target, content=body, headers={"content-type": "application/json"})
        assert answer["start"] == [expected.status_code, expected.headers["content-type"]], target
        same = [re.sub(r'"seconds":[\d.]+', "", text) for text in ("".join(text for text, _ in answer["parts"]), expected.text)]  # what a plan took
        assert same[0] == same[1], target


def test_a_stream_arrives_in_parts_and_ends_when_nobody_listens():
    answers = in_the_browser([], A_STREAM)
    assert answers["count"]["start"][0] == 200 and answers["count"]["parts"][:3] == [["0", True], ["1", True], ["2", True]]
    assert len(answers["count"]["parts"]) < 10  # it was told to stop after the third
    assert answers["broken"]["start"][0] == 500
