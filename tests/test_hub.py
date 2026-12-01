"""Hub: shared record, task ownership, server-run jobs (local model, plan CLI, allow-listed runner), cancel, retry, health."""
import json, os, sys, time, urllib.error, urllib.request
from pathlib import Path

import pytest

from phlasma.router import hub as H
from phlasma.router.config import DEFAULTS, Config
from phlasma.router.server import App, make_handler
from test_router import FakeOpenAI, _serve

FAKE_CLAUDE = r'''
import json, os, sys, time
prompt = sys.stdin.read()
if "SLEEP" in prompt:
    time.sleep(60)
leak = [k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN") if os.environ.get(k)]
print(json.dumps({"result": "cli ok leaks=%s sawbrief=%s" % (leak, "Shared project record" in prompt), "is_error": False,
                  "total_cost_usd": 0.05, "modelUsage": {"claude-opus-5-5": {}}, "usage": {"input_tokens": 10, "output_tokens": 5}}))
'''
RUNNER = r'''
import os, sys, time
out = os.environ["ORGANON_OUT"]
print("ORGANON progress 0.5 halfway", flush=True)
p = os.path.join(out, "part-%s.txt" % sys.argv[1]); open(p, "w").write("part " + sys.argv[1])
print("ORGANON artifact " + p, flush=True)
if sys.argv[1] == "sleep":
    time.sleep(60)
if sys.argv[1] == "fail":
    sys.exit(3)
'''


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    fake, fake_url = _serve(FakeOpenAI)
    (tmp_path / "fake_claude.py").write_text(FAKE_CLAUDE)
    (tmp_path / "runner.py").write_text(RUNNER)
    out = tmp_path / "runner-out"
    cfg = json.loads(json.dumps(DEFAULTS))
    cfg["backends"]["tower"].update(base_url=fake_url, model="fake-1")
    cfg["backends"]["claude_code"].update(argv=[sys.executable, str(tmp_path / "fake_claude.py")], enabled=True, auth_check=None)
    cfg["backends"]["opus"] = {"kind": "mock", "label": "Opus", "billing": "metered", "price": [4.0, 20.0]}
    cfg["hub"]["runners"] = {"demo": {"enabled": True, "argv": [sys.executable, str(tmp_path / "runner.py"), "{mode}"], "out_dir": str(out),
                                      "timeout_s": 30, "params": {"mode": "ok|fail|sleep"}},
                             "off": {"enabled": False, "argv": ["x"], "params": {}}}
    Config(tmp_path).save(cfg)
    app = App(tmp_path)
    srv, url = _serve(make_handler(app))

    def call(path, body=None, code=app.code, expect=None):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Router-Code": code, "Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req, timeout=10)
            raw, status = r.read().decode(), r.status
        except urllib.error.HTTPError as e:
            raw, status = e.read().decode(), e.code
        if expect is not None:
            assert status == expect, raw
        if path.startswith("/api/send"):
            return [json.loads(l) for l in raw.splitlines() if l]
        return json.loads(raw) if raw.startswith(("{", "[")) else raw
    call.url = url
    call.raw = lambda path: urllib.request.urlopen(urllib.request.Request(url + path, headers={"X-Router-Code": app.code}), timeout=10)
    yield call, app
    app.hub.stop.set(); srv.shutdown(); fake.shutdown()


def wait(call, tid, want=("done", "failed", "cancelled"), secs=15):
    end = time.time() + secs
    while time.time() < end:
        t = call(f"/api/hub/task?id={tid}")
        if t["status"] in want:
            return t
        time.sleep(0.2)
    raise AssertionError(f"task stuck: {t}")


def test_writes_need_a_source_and_the_brief_is_shared(hub):
    call, _ = hub
    call("/api/hub/note", {"kind": "goal", "text": "robot arm CAD"}, expect=400)
    n = call("/api/hub/note", {"kind": "goal", "text": "Ship the robot arm CAD loop", "source": "alican", "run_id": "msg-1"}, expect=201)
    call("/api/hub/note", {"kind": "decision", "text": "Qwen writes parts, scripts check them", "source": "claude:cad-thread"}, expect=201)
    ctx = call("/api/hub/context?for=chatgpt")
    assert [g["text"] for g in ctx["goals"]] == ["Ship the robot arm CAD loop"] and ctx["goals"][0]["run_id"] == "msg-1"
    assert "chatgpt" not in ctx["workers"] and set(ctx["workers"]) == {"alican", "claude:cad-thread"}
    md = call("/api/hub/context?format=md")
    assert "Ship the robot arm CAD loop" in md and "claude:cad-thread" in md and n["id"]


def test_ownership_is_protected(hub):
    call, app = hub
    t = call("/api/hub/task", {"title": "Stinger part 3", "source": "chatgpt"}, expect=201)
    tid = t["id"]
    call(f"/api/hub/task/{tid}/update", {"source": "claude", "progress": 0.2}, expect=403)       # unclaimed: claim first
    call(f"/api/hub/task/{tid}/claim", {"source": "claude:stinger", "run_id": "r1"}, expect=200)
    call(f"/api/hub/task/{tid}/claim", {"source": "chatgpt"}, expect=409)                         # taken
    call(f"/api/hub/task/{tid}/update", {"source": "chatgpt", "status": "done"}, expect=403)      # not the owner
    u = call(f"/api/hub/task/{tid}/update", {"source": "claude:stinger", "progress": 0.5, "detail": "half"}, expect=200)
    assert u["progress"] == 0.5 and u["owner"] == "claude:stinger" and u["run_id"] == "r1"
    app.hub.store._x('update task set updated=? where id=?', (time.time() - 9999, tid))                                                   # owner went quiet
    assert call("/api/hub/context")["open_tasks"][0]["stale"] is True
    assert call(f"/api/hub/task/{tid}/claim", {"source": "chatgpt"}, expect=200)["owner"] == "chatgpt"
    done = call(f"/api/hub/task/{tid}/update", {"source": "chatgpt", "status": "done", "result": {"ok": 1}}, expect=200)
    assert done["status"] == "done" and done["progress"] == 1.0
    call(f"/api/hub/task/{tid}/update", {"source": "chatgpt", "status": "running"}, expect=409)


def test_local_model_task_persists_result_and_artifact(hub):
    call, _ = hub
    call("/api/hub/note", {"kind": "goal", "text": "G", "source": "alican"})
    t = call("/api/hub/task", {"title": "ask qwen", "kind": "llm", "source": "claude", "run_id": "run-9",
                               "spec": {"backend": "tower", "prompt": "hello"}}, expect=201)
    t = wait(call, t["id"])
    assert t["status"] == "done" and t["owner"] == "organon:tower"
    assert (t["result"]["backend"], t["result"]["billing"], t["result"]["tok_in"], t["result"]["tok_out"]) == ("tower", "free", 1000, 500)
    a = t["artifacts"][0]
    assert a["source"] == "organon:tower" and a["run_id"] == f"{t['id']}.1" and len(a["sha256"]) == 64
    r = call.raw(a["link"])
    assert r.read() == b"local answer" and r.headers["X-Artifact-Run"] == f"{t['id']}.1"


def test_paid_backends_are_refused_for_hub_jobs(hub):
    call, _ = hub
    r = call("/api/hub/task", {"title": "x", "kind": "llm", "source": "c", "spec": {"backend": "opus", "prompt": "hi"}}, expect=403)
    assert "separately billed" in r["error"]


def test_plan_cli_runs_without_api_credentials_and_sees_the_brief(hub):
    call, _ = hub
    call("/api/hub/note", {"kind": "decision", "text": "no api billing", "source": "alican"})
    t = call("/api/hub/task", {"title": "cli", "kind": "llm", "source": "chatgpt", "spec": {"backend": "claude_code", "prompt": "say ok"}})
    t = wait(call, t["id"])
    assert t["status"] == "done", t
    assert t["result"]["billing"] == "plan" and t["result"]["list_cost_usd"] == 0.05 and t["result"]["model"] == "claude-opus-5-5"
    assert call.raw(t["artifacts"][0]["link"]).read() == b"cli ok leaks=[] sawbrief=True"
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-should-not-leak"                               # parent untouched


def test_cancel_kills_only_its_own_process_and_retry_makes_a_new_attempt(hub):
    call, _ = hub
    t = call("/api/hub/task", {"title": "slow", "kind": "llm", "source": "c", "spec": {"backend": "claude_code", "prompt": "SLEEP", "context": False}})
    t = wait(call, t["id"], want=("running",))
    end = time.time() + 5
    while not t.get("pid") and time.time() < end:
        t = call(f"/api/hub/task?id={t['id']}"); time.sleep(0.1)
    pid = t["pid"]
    call(f"/api/hub/task/{t['id']}/cancel", {"source": "alican"}, expect=200)
    t = wait(call, t["id"])
    assert t["status"] == "cancelled"
    time.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    again = call(f"/api/hub/task/{t['id']}/retry", {"source": "alican"}, expect=200)
    assert again["attempt"] == 2 and again["retry_of"] == t["id"]
    call(f"/api/hub/task/{again['id']}/cancel", {"source": "alican"})


def test_restart_marks_running_interrupted_and_resumes_queue(hub):
    call, app = hub
    t = call("/api/hub/task", {"title": "x", "kind": "llm", "source": "c", "spec": {"backend": "tower", "prompt": "p"}})
    wait(call, t["id"])
    app.hub._set(t["id"], status="running")
    q = call("/api/hub/task", {"title": "queued", "kind": "manual", "source": "c"})
    app2 = App(app.conf.dir, start_hub=False)
    assert app2.hub._task(t["id"])["status"] == "interrupted"
    assert app2.hub._task(q["id"])["status"] == "queued"
    new = app2.hub.retry(t["id"], {"source": "alican"})
    assert new["attempt"] == 2 and app2.hub._task(t["id"])["status"] == "failed"
    app2.hub.stop.set()


def test_exec_runner_allow_list_progress_artifacts_and_failure(hub):
    call, _ = hub
    call("/api/hub/task", {"title": "x", "kind": "exec", "source": "c", "spec": {"runner": "nope", "params": {}}}, expect=400)
    call("/api/hub/task", {"title": "x", "kind": "exec", "source": "c", "spec": {"runner": "off", "params": {}}}, expect=403)
    call("/api/hub/task", {"title": "x", "kind": "exec", "source": "c", "spec": {"runner": "demo", "params": {"mode": "rm -rf /"}}}, expect=400)
    call("/api/hub/task", {"title": "x", "kind": "exec", "source": "c", "spec": {"runner": "demo", "params": {"mode": "ok", "x": "1"}}}, expect=400)
    ok = wait(call, call("/api/hub/task", {"title": "ok", "kind": "exec", "source": "c", "spec": {"runner": "demo", "params": {"mode": "ok"}}})["id"])
    assert ok["status"] == "done" and ok["result"]["exit"] == 0 and ok["progress"] == 1.0
    names = sorted(a["name"] for a in ok["artifacts"])
    assert names == [f"{ok['id']} log", "part-ok.txt"] and all(a["run_id"] == f"{ok['id']}.1" for a in ok["artifacts"])
    bad = wait(call, call("/api/hub/task", {"title": "bad", "kind": "exec", "source": "c", "spec": {"runner": "demo", "params": {"mode": "fail"}}})["id"])
    assert bad["status"] == "failed" and "exit 3" in bad["error"]
    call("/api/hub/artifact", {"name": "escape", "path": "/etc/passwd", "source": "c"}, expect=403)


def test_gpu_guard_waits_for_renders():
    g = {"util_max": 40, "vram_free_min_mib": 20000, "block_processes": ["blender.exe"]}
    idle = lambda: {"util_pct": 3, "vram_free_mib": 22000}
    assert H.gpu_busy(g, idle, lambda: {"python.exe"}) is None
    assert "blender.exe is running" in H.gpu_busy(g, idle, lambda: {"blender.exe"})
    assert "busy" in H.gpu_busy(g, lambda: {"util_pct": 90, "vram_free_mib": 22000}, set)
    assert "VRAM" in H.gpu_busy(g, lambda: {"util_pct": 3, "vram_free_mib": 5000}, set)
    assert H.gpu_busy(g, lambda: None, set) is None          # no nvidia-smi: nothing to wait for


def test_health_reports_backends_and_failures(hub):
    call, _ = hub
    bad = wait(call, call("/api/hub/task", {"title": "bad", "kind": "exec", "source": "c", "spec": {"runner": "demo", "params": {"mode": "fail"}}})["id"])
    h = call("/api/hub/health")
    by = {b["id"]: b for b in h["backends"]}
    assert by["tower"]["ready"] and by["claude_code"]["ready"] and not by["codex"]["ready"] and not by["opus"]["ready"]
    assert h["tasks"]["failed"] >= 1 and h["runners"]["demo"]["enabled"] and "ollama" in h
    assert "sk-should-not-leak" not in json.dumps(h)


def test_chat_job_can_be_cancelled(hub):
    call, app = hub
    cfg = app.conf.load(); cfg["backends"]["slow"] = {"kind": "mock", "label": "Slow", "billing": "free", "price": [0, 0], "delay": 0.2}
    app.conf.save(cfg)
    import threading
    box = {}
    th = threading.Thread(target=lambda: box.update(ev=call("/api/send", {"prompt": "x" * 150, "backend": "slow"})))
    th.start()
    end = time.time() + 5
    while not app.jobs and time.time() < end:
        time.sleep(0.05)
    jid = next(iter(app.jobs))
    assert call("/api/cancel", {"id": jid}, expect=200)["ok"]
    th.join(10)
    assert box["ev"][-1] == {"t": "err", "msg": "cancelled"}


def test_plan_cli_is_not_ready_until_signed_in(tmp_path):
    from phlasma.router import backends as B
    ok, no = tmp_path / "ok.py", tmp_path / "no.py"
    ok.write_text("import sys; print('secret-token-123'); sys.exit(0)")
    no.write_text("import sys; print('secret-token-123'); sys.exit(1)")
    b = {"kind": "command", "argv": [sys.executable], "billing": "plan", "auth_check": [sys.executable, str(no)]}
    B._auth.clear()
    assert B.ready("x", b, None) == (False, "not signed in")
    b["auth_check"] = [sys.executable, str(ok)]
    B._auth.clear()
    assert B.ready("x", b, None) == (True, "")


def test_codex_model_is_read_from_its_stderr_header():
    from phlasma.router import backends as B
    out, done = B.command_result({"billing": "plan"}, "codex", "p", "hello", "OpenAI Codex v0.172\nmodel: gpt-5.5-codex\nprovider: openai\n")
    assert out == "hello" and done["model"] == "gpt-5.5-codex"
    assert B.command_result({}, "codex", "p", "x", "")[1]["model"] == "codex"


FAKE_KIT = r'''
import argparse, json, os, time
ap = argparse.ArgumentParser()
for f in ("--out", "--rounds", "--tasks", "--only", "--port"): ap.add_argument(f)
ap.add_argument("--exit-when-done", action="store_true")
a = ap.parse_args()
for rnd in range(1, int(a.rounds) + 1):
    for tid in a.only.split(","):
        d = os.path.join(a.out, "r%02d" % rnd, tid, "a1"); os.makedirs(d)
        ok = tid != "bad-part"
        json.dump({"task": tid, "pass": ok}, open(os.path.join(d, "result.json"), "w"))
        open(os.path.join(d, "model.py"), "w").write("part = 1  # " + tid)
        open(os.path.join(d, "part.step"), "w").write("STEP " + tid)
        with open(os.path.join(a.out, "results.jsonl"), "a") as f:
            f.write(json.dumps({"task": tid, "round": rnd, "pass": ok, "attempts": 1}) + "\n")
        print("round", rnd, tid, "PASS" if ok else "REJECT", flush=True)
        time.sleep(0.3)
'''


def test_cad_loop_runner_through_the_hub(hub, tmp_path):
    call, app = hub
    kit = tmp_path / "kit"; kit.mkdir()
    (kit / "cadloop.py").write_text(FAKE_KIT)
    (kit / "tasks.json").write_text(json.dumps([{"id": "link-plate"}, {"id": "bad-part"}, {"id": "spacer"}]))
    cfg = app.conf.load()
    cfg["hub"]["runners"]["cad_loop"] = {
        "enabled": True, "gpu": False, "timeout_s": 60, "out_dir": str(tmp_path / "cad-out"),
        "argv": [sys.executable, str(Path(H.__file__).parent / "runners" / "cadloop_job.py"), "--kit", str(kit), "--only", "{only}", "--rounds", "{rounds}"],
        "params": {"only": "[a-z0-9,-]{1,120}", "rounds": "[1-3]"}}
    app.conf.save(cfg)
    call("/api/hub/note", {"kind": "goal", "text": "robot arm parts", "source": "alican"})
    t = call("/api/hub/task", {"title": "cad", "kind": "exec", "source": "claude:organon", "run_id": "ask-7",
                               "spec": {"runner": "cad_loop", "params": {"only": "link-plate,bad-part,spacer", "rounds": "1"}}}, expect=201)
    t = wait(call, t["id"], secs=30)
    assert t["status"] == "done", t
    names = {a["name"]: a for a in t["artifacts"]}
    run = f"{t['id']}.1"
    assert f"{run}/summary.json" in names and f"{run}/r01/link-plate/a1/model.py" in names and f"{run}/r01/spacer/a1/part.step" in names
    assert not any("bad-part" in n for n in names)                       # rejected parts register nothing
    assert all(a["run_id"] == run and a["source"] == "runner:cad_loop" and len(a["sha256"]) == 64 for a in t["artifacts"])
    summary = json.loads(call.raw(names[f"{run}/summary.json"]["link"]).read())
    assert (summary["passed"], summary["rejected"], summary["planned"]) == (2, 1, 3)
    assert "cad_loop" in call("/api/hub/context?format=md") or t["id"] in call("/api/hub/context?format=md")


def test_hubctl_wrap_registers_a_job_with_progress_and_artifacts(hub, tmp_path, monkeypatch, capsys):
    from phlasma.router import hubctl
    call, app = hub
    out = tmp_path / "renders"; out.mkdir()
    cfg = app.conf.load(); cfg["hub"]["roots"] = [str(out)]; app.conf.save(cfg)
    script = tmp_path / "job.py"
    script.write_text(f"import sys\nprint('ORGANON progress 0.5 halfway', flush=True)\nopen(r'{out}/frame.png','wb').write(b'png')\n"
                      f"print('ORGANON artifact {out}/frame.png', flush=True)\nsys.exit(int(sys.argv[1]))")
    monkeypatch.setenv("ORGANON_URL", call.url); monkeypatch.setenv("ORGANON_CODE", app.code)
    assert hubctl.main(["wrap", "--title", "Glove render", "--source", "claude:glove", "--run-id", "gl-1", "--", sys.executable, str(script), "0"]) == 0
    t = [x for x in call("/api/hub/tasks") if x["title"] == "Glove render"][0]
    assert (t["status"], t["owner"], t["run_id"], t["kind"]) == ("done", "claude:glove", "gl-1", "manual")
    arts = call(f"/api/hub/task?id={t['id']}")["artifacts"]
    assert [(a["name"], a["source"], a["run_id"]) for a in arts] == [("frame.png", "claude:glove", "gl-1")]
    assert hubctl.main(["wrap", "--title", "Bad job", "--source", "claude:glove", "--", sys.executable, str(script), "3"]) == 3
    assert [x for x in call("/api/hub/tasks") if x["title"] == "Bad job"][0]["status"] == "failed"
    assert app.code not in capsys.readouterr().out


def test_hubctl_never_blocks_a_job_when_the_hub_is_down(monkeypatch, capsys):
    from phlasma.router import hubctl
    monkeypatch.setenv("ORGANON_URL", "http://127.0.0.1:9"); monkeypatch.setenv("ORGANON_CODE", "x")
    assert hubctl.main(["wrap", "--title", "t", "--source", "s", "--", sys.executable, "-c", "print('ran')"]) == 0
    assert "ran" in capsys.readouterr().out


def test_kiosk_page_is_served_and_data_needs_the_code(hub):
    call, app = hub
    html = urllib.request.urlopen(call.url + "/kiosk.html", timeout=5).read().decode()
    assert "kiosk.js" in html
    assert urllib.request.urlopen(call.url + "/kiosk.js", timeout=5).status == 200
    call("/api/hub/health", code="wrong", expect=401)
    assert "gpu_apps" in call("/api/hub/health")


def test_tower_screen_patch_is_all_or_nothing(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("apply_ts", Path(H.__file__).parent / "kiosk" / "apply_to_tower_screen.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    root = tmp_path / "ts"; (root / "screen").mkdir(parents=True)
    (root / "collector.py").write_text("STATE = {}\nclass H(SimpleHTTPRequestHandler):\n    def do(self):\n            return self.send_json(STATE)\n"
                                       "def main():\n    threading.Thread(target=fast_loop, daemon=True).start()\n")
    (root / "screen" / "index.html").write_text("<script>no anchors here</script>")
    before = (root / "collector.py").read_text()
    with pytest.raises(SystemExit):
        m.main([str(root)])
    assert (root / "collector.py").read_text() == before and not list(root.glob("*.bak-hub"))   # nothing written on a miss
