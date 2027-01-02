"""An agent's runs (MCP, or the CLI without --out) land in the window's run store, and the app_* tools read and continue them."""
import json
import os
import subprocess
import sys
import textwrap
import time

import pytest

from phlasma.app import runs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVE = textwrap.dedent('''
    import os, time
    from phlasma.core import cli, mcp
    def toy(job, out, log, **opts):
        """toy verb"""
        print("a verb that prints"); os.write(1, b"a C library that prints\\n")
        log("step", n=1); time.sleep(job.get("sleep", 0))
        if job.get("boom"): raise RuntimeError("boom")
        return {"checks": {"big": {"pass": job.get("x", 1) > 0}}, "metrics": {"x": job.get("x", 1), "opts": opts}}
    fake = lambda m: {"toy": toy} if m == "cad" else {}
    cli.verbs = mcp.verbs = fake
    mcp.serve()
''')


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path / "home"))
    return tmp_path


class Mcp:
    def __init__(self, cwd):
        self.p = subprocess.Popen([sys.executable, "-c", SERVE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=cwd, env={**os.environ, "PYTHONPATH": ROOT})
        self.n = 0

    def send(self, name, **a):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": name, "arguments": a}}) + "\n")
        self.p.stdin.flush()

    def read(self):
        d = json.loads(self.p.stdout.readline())  # anything else on stdout fails here
        assert d["id"] == self.n
        return json.loads(d["result"]["content"][0]["text"]), d["result"]["isError"]

    def __call__(self, name, **a):
        self.send(name, **a)
        return self.read()

    def close(self):
        self.p.stdin.close()
        rest = self.p.stdout.read()
        self.p.wait(10)
        self.p.stdout.close()
        return rest


@pytest.fixture
def mcp(home):
    m = Mcp(home)
    yield m
    m.close()


def until(fn, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_a_run_without_out_is_live_in_the_store_then_has_a_view(home, mcp):
    mcp.send("cad_toy", job={"x": 2, "sleep": 1.0}, opts={"o": 1})
    live = until(lambda: [i for i in runs.listing() if i["status"] == "running"])[0]
    assert live["origin"] == "agent" and live["verb"] == "toy"
    until(lambda: os.path.exists(os.path.join(runs.root_of(live["id"]), "out", "log.jsonl")))
    r, bad = mcp.read()
    assert not bad and r["run_id"] == live["id"] and r["run_folder"] == os.path.join(runs.root_of(live["id"]), "out") and r["run"]["status"] == "ok"
    assert os.path.exists(os.path.join(r["run_folder"], "run.json"))
    until(lambda: os.path.exists(os.path.join(runs.root_of(live["id"]), "view", "view.json")))
    until(lambda: not runs.held(runs.root_of(live["id"])))
    assert runs.info(live["id"])["status"] == "done"


def test_an_explicit_out_stays_out_of_the_store(home, mcp):
    r, bad = mcp("cad_toy", job={}, out=str(home / "here"))
    assert not bad and r["run_folder"] == str(home / "here") and "run_id" not in r and sorted(os.listdir(home / "here")) == ["log.jsonl", "run.json"]
    assert runs.listing() == []


def test_bad_calls_are_answers_and_the_server_stays_up(home, mcp):
    (home / "job.json").write_text('{"x": 5}')
    assert mcp("cad_toy", job="nowhere.json")[1] and runs.listing() == []
    assert mcp("cad_toy", job=str(home / "job.json"))[0]["metrics"]["x"] == 5
    r, bad = mcp("cad_toy", job={"boom": 1})
    assert bad and "boom" in r["error"]
    assert mcp("app_view", id="../..")[1] and mcp("app_edit", id="x", set={})[1]


def test_a_store_that_cannot_be_written_does_not_stop_the_verb(home):
    (home / "home").write_text("a file where the folder should be")
    m = Mcp(home)
    r, bad = m("cad_toy", job={"x": 3})
    m.close()
    assert not bad and r["metrics"]["x"] == 3 and "run_id" not in r and os.path.isdir(r["run_folder"])


def test_list_read_and_change_a_run(home, mcp):
    a = mcp("cad_toy", job={"x": 2, "y": 3, "z": 4}, opts={"o": 1})[0]
    b, bad = mcp("app_edit", id=a["run_id"], set={"x": -1, "z": None}, request="smaller")
    assert bad and b["failed_checks"] == ["big"] and b["metrics"]["opts"] == {"o": 1}
    app = runs._read(os.path.join(runs.root_of(b["run_id"]), "app.json"))
    assert (app["job"], app["parent"], app["request"], app["origin"]) == ({"x": -1, "y": 3}, a["run_id"], "smaller", "agent")
    assert [r["id"] for r in mcp("app_runs", limit=5)[0]["runs"]] == [b["run_id"], a["run_id"]]
    until(lambda: runs.info(b["run_id"])["status"] == "failed")
    assert [r["id"] for r in mcp("app_runs", status="failed")[0]["runs"]] == [b["run_id"]]
    v = mcp("app_view", id=b["run_id"])[0]
    assert v["status"] == "failed" and v["job"] == {"x": -1, "y": 3} and v["run_folder"].endswith("out")


def test_an_agent_that_leaves_at_once_still_gets_its_drawing(home):
    m = Mcp(home)
    ids = [m("cad_toy", job={"x": i + 1})[0]["run_id"] for i in range(4)]
    assert m.close() == ""
    until(lambda: all(runs._view_head(runs.root_of(i)) for i in ids))


def test_cli_without_out_is_in_the_store_and_with_out_is_not(home):
    (home / "s.json").write_text(json.dumps({"points": {"a": [0, 0], "b": [4, 1]}, "lines": {"l": ["a", "b"]}, "constraints": [{"type": "fix", "p": "a"}, {"type": "horizontal", "a": "l"}, {"type": "length", "line": "l", "d": 4}]}))
    def cli(*a):
        return subprocess.run([sys.executable, "-m", "phlasma", "cad", "sketch", str(home / "s.json"), "--json", *a], capture_output=True, text=True, timeout=120, cwd=home, env={**os.environ, "PYTHONPATH": ROOT})
    p = cli("--out", str(home / "o"))
    assert p.returncode == 0 and runs.listing() == []
    p = cli()
    assert p.returncode == 0 and json.loads(p.stdout)["status"] == "ok"
    i, = runs.listing()
    assert i["origin"] == "agent" and i["verb"] == "sketch"
    until(lambda: runs._view_head(runs.root_of(i["id"])), 60)
