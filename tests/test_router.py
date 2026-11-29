"""Router: policy, fallback, the HTTP API end to end against stand-in backends, and the savings ledger."""
import json, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from phlasma.router import policy as P
from phlasma.router.config import DEFAULTS, Config, validate
from phlasma.router.server import App, make_handler

POL = DEFAULTS["policy"]


@pytest.mark.parametrize("prompt,tier", [
    ("summarize this email: hi team, lunch is at noon", "easy"),
    ("what is a dovetail joint", "easy"),
    ("translate 'good morning' to Turkish", "easy"),
    ("Compare these two pricing plans and explain why one is better for a small studio with uneven monthly revenue", "medium"),
    ("Write a function that parses this log format and add tests", "medium"),
    ("Debug this race condition, think carefully step by step and find the root cause:\n```\nlock.acquire()\n```", "hard"),
    ("Prove that the algorithm terminates, then review the architecture trade-offs rigorously", "hard"),
])
def test_classify(prompt, tier):
    assert P.classify(prompt, POL)["tier"] == tier


def test_defaults_valid():
    assert validate(DEFAULTS) == []


def test_route_fallback_and_limits():
    cfg = json.loads(json.dumps(DEFAULTS))
    up = {"tower": (False, "not reachable"), "gemini": (True, ""), "haiku": (True, ""), "sonnet": (True, ""), "opus": (True, "")}
    ready = lambda b, need=0: up.get(b, (False, "no address set"))
    r = P.route("summarize this note", cfg, ready)
    assert r["backend"] == "gemini" and r["chain"][:2] == ["gemini", "haiku"]
    assert ["tower", "not reachable"] in r["skipped"]
    assert P.route("summarize this note", cfg, ready, forced="opus")["mode"] == "manual"
    # a follow-up stays put, unless it scores into a higher tier
    assert P.route("shorten it", cfg, ready, sticky_backend="haiku")["backend"] == "haiku"
    hard = "Prove the bound, think carefully, and audit the architecture trade-offs"
    assert P.route(hard, cfg, ready, sticky_backend="haiku")["backend"] == "opus"
    assert P.route("x", cfg, lambda b, need=0: (False, "no key"))["backend"] is None


def test_override_prefix():
    assert P.split_override("/opus why", DEFAULTS["backends"]) == ("opus", "why")
    assert P.split_override("/usr/bin is a path", DEFAULTS["backends"]) == (None, "/usr/bin is a path")


class FakeOpenAI(BaseHTTPRequestHandler):
    """Speaks just enough of the OpenAI chat API: /models and a streamed /chat/completions with usage."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": "fake-1"}]}).encode(), "application/json")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["stream"] and body["messages"][-1]["role"] == "user"
        ev = [{"choices": [{"delta": {"content": "local "}}]}, {"choices": [{"delta": {"content": "answer"}}]},
              {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}]
        self._send(200, "".join(f"data: {json.dumps(e)}\n\n" for e in ev).encode() + b"data: [DONE]\n\n", "text/event-stream")

    def _send(self, code, data, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)


def _serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture
def router(tmp_path):
    fake, fake_url = _serve(FakeOpenAI)
    cfg = json.loads(json.dumps(DEFAULTS))
    cfg["backends"]["tower"].update(base_url=fake_url, model="fake-1")
    cfg["backends"]["gemini"]["key"] = "TEST_ONLY_GEMINI"          # no key set, so not ready
    cfg["backends"]["haiku"] = {"kind": "mock", "label": "Haiku", "billing": "metered", "price": [0.10, 0.50], "max_tokens": 4000, "fail": "boom"}
    cfg["backends"]["sonnet"] = {"kind": "mock", "label": "Sonnet", "billing": "metered", "price": [2.0, 10.0], "max_tokens": 8000}
    cfg["backends"]["opus"] = {"kind": "mock", "label": "Opus", "billing": "metered", "price": [4.0, 20.0], "max_tokens": 16000}
    cfg["backends"]["slow"] = {"kind": "mock", "label": "Slow", "billing": "free", "price": [0, 0], "delay": 0.15}
    cfg["backends"]["openai"]["key"] = "TEST_ONLY_OPENAI"
    cfg["policy"]["default"] = "tower"
    Config(tmp_path).save(cfg)
    app = App(tmp_path)
    srv, url = _serve(make_handler(app))

    def call(path, body=None, code=app.code, method=None):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Router-Code": code, "Content-Type": "application/json"}, method=method)
        raw = urllib.request.urlopen(req, timeout=10).read().decode()
        return [json.loads(l) for l in raw.splitlines() if l] if path.startswith(("/api/send", "/api/job")) else json.loads(raw)
    call.url, call.tmp = url, tmp_path
    yield call, app
    srv.shutdown(); fake.shutdown()


def set_cfg(app, fn):
    cfg = app.conf.load(); fn(cfg); app.conf.save(cfg)


def test_auth_and_keys(router):
    call, app = router
    with pytest.raises(urllib.error.HTTPError) as e:
        call("/api/state", code="wrong")
    assert e.value.code == 401
    call("/api/keys", {"TEST_ONLY_OPENAI": "sk-secret-value"})
    state = call("/api/state")
    assert state["keys"]["TEST_ONLY_OPENAI"] is True
    assert "sk-secret-value" not in json.dumps(state) + json.dumps(call("/api/config"))
    assert (app.conf.keys_path.stat().st_mode & 0o777) == 0o600


def test_manual_is_the_default_and_local_is_free(router):
    call, app = router
    assert call("/api/state")["auto"] is False
    ev = call("/api/send", {"prompt": "Prove the bound and audit the architecture trade-offs rigorously"})
    m = ev[-1]["msg"]
    # hard prompt, but nobody chose a paid model: it goes to the default, and the record keeps what auto would pick
    assert m["backend"] == "tower" and m["route"]["mode"] == "manual" and m["route"]["auto_pick"] == "opus"
    assert (m["content"], m["tok_in"], m["tok_out"], m["cost"], m["billing"], m["status"]) == ("local answer", 1000, 500, 0, "free", "done")
    assert m["baseline"] == pytest.approx(0.014)                    # 1000 in + 500 out on Opus


def test_paid_is_off_then_gated_then_capped(router):
    call, app = router
    ev = call("/api/send", {"prompt": "hi", "backend": "opus"})
    assert ev == [{"t": "err", "msg": "Not ready. Opus: paid calls are off"}]
    assert call("/api/convs") == []                                 # a refused prompt leaves nothing behind
    set_cfg(app, lambda c: c["spend"].update(paid_enabled=True))
    ev = call("/api/send", {"prompt": "hi", "backend": "opus"})
    assert ev[0]["t"] == "confirm" and ev[0]["worst"] == pytest.approx(0.32, abs=0.001) and call("/api/convs") == []
    ev = call("/api/send", {"prompt": "hi", "backend": "opus", "confirm": True})
    assert ev[-1]["msg"]["backend"] == "opus" and ev[-1]["msg"]["billing"] == "metered" and ev[-1]["msg"]["cost"] > 0
    assert ev[-1]["spend"]["today"] == pytest.approx(ev[-1]["msg"]["cost"])
    ev = call("/api/send", {"prompt": "hi", "backend": "sonnet"})   # worst case 0.08, under the ask-first line
    assert ev[-1]["t"] == "done"
    set_cfg(app, lambda c: c["spend"].update(daily_usd=0.01))
    ev = call("/api/send", {"prompt": "hi", "backend": "sonnet"})
    assert ev[-1]["t"] == "err" and "Daily limit" in ev[-1]["msg"]


def test_redo_rating_and_cost_per_success(router):
    call, app = router
    set_cfg(app, lambda c: c["spend"].update(paid_enabled=True))
    first = call("/api/send", {"prompt": "summarize this note"})[-1]["msg"]
    ev = call("/api/send", {"redo_of": first["id"], "backend": "sonnet"})
    again = ev[-1]["msg"]
    assert again["backend"] == "sonnet" and again["route"]["mode"] == "redo"
    rows = call(f"/api/conv?id={again['conv']}")
    assert [r["role"] for r in rows] == ["user", "assistant", "assistant"] and rows[1]["superseded"] == 1
    by = ev[-1]["stats"]["by_backend"]
    assert (by["tower"]["success"], by["tower"]["redone"]) == (0, 1)
    assert by["sonnet"]["cost_per_success"] == pytest.approx(again["cost"])
    by = call("/api/rate", {"id": again["id"], "ok": 0})["stats"]["by_backend"]
    assert by["sonnet"]["bad"] == 1 and by["sonnet"]["success"] == 0 and by["sonnet"]["cost_per_success"] is None
    # a follow-up carries only the kept history
    ev = call("/api/send", {"prompt": "shorten it", "conv": again["conv"], "backend": "tower"})
    assert ev[-1]["msg"]["backend"] == "tower"


def test_auto_falls_through_but_never_into_unapproved_spend(router):
    call, app = router
    def on(c):
        c["policy"]["auto"] = True
        c["spend"]["paid_enabled"] = True
        c["tiers"]["easy"] = ["haiku", "tower"]                     # haiku is set to fail
        c["tiers"]["hard"] = ["haiku", "opus"]
    set_cfg(app, on)
    ev = call("/api/send", {"prompt": "what is a mortise"})
    assert [e["t"] for e in ev][:2] == ["job", "fallback"] and ev[-1]["msg"]["backend"] == "tower"
    assert ["haiku", "boom"] in ev[-1]["msg"]["route"]["skipped"]
    # hard prompt: haiku fails, opus would need approval (0.32 > 0.10), so the chain moves on without spending
    ev = call("/api/send", {"prompt": "Prove the bound, think carefully, audit the architecture trade-offs"})
    m = ev[-1]["msg"]
    assert m["backend"] != "opus" and ["opus", "needs approval or is over a limit"] in m["route"]["skipped"]


def test_job_survives_disconnect_and_can_be_reattached(router):
    import socket, time
    call, app = router
    host, port = call.url[7:].split(":")
    body = json.dumps({"prompt": "x" * 150, "backend": "slow"}).encode()
    s = socket.create_connection((host, int(port)))
    s.sendall(b"POST /api/send HTTP/1.0\r\nX-Router-Code: " + app.code.encode() + b"\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
    first = b""
    while b'"t": "job"' not in first:
        first += s.recv(4096)
    s.close()                                                       # the phone goes away mid-answer
    job = json.loads(first.split(b"\r\n\r\n", 1)[1].splitlines()[0])
    rows = call(f"/api/conv?id={job['conv']}")
    assert rows[-1]["status"] == "running" and rows[-1]["job"] == job["id"]
    ev = call(f"/api/job?id={job['id']}&from=0")                    # another client attaches and gets everything
    assert ev[0]["t"] == "job" and ev[-1]["t"] == "done"
    text = "".join(e["v"] for e in ev if e["t"] == "d")
    rows = call(f"/api/conv?id={job['conv']}")
    assert rows[-1]["status"] == "done" and rows[-1]["content"] == text and len(text) > 150


def test_restart_marks_unfinished_answers(router):
    call, app = router
    conv = app.store.new_conv("t")
    mid = app.store.add(conv, "assistant", "partial", backend="tower", status="running")
    App(call.tmp)                                                   # the host restarts
    assert app.store.message(mid)["status"] == "interrupted" and app.store.message(mid)["content"] == "partial"


def test_usage_dashboard(router):
    import time
    call, app = router
    set_cfg(app, lambda c: (c["spend"].update(paid_enabled=True), c["spend"]["included_credit_usd"].update(TEST_KEY=5),
                            c["backends"]["sonnet"].update(key="TEST_KEY")))
    call("/api/keys", {"TEST_KEY": "x"})
    call("/api/send", {"prompt": "summarize this"})
    paid = call("/api/send", {"prompt": "hi", "backend": "sonnet"})[-1]["msg"]
    old = app.store.add(paid["conv"], "assistant", "old", backend="tower", billing="free", tok_in=10, tok_out=10, cost=0, status="done")
    app.store.update(old, ts=time.time() - 3 * 86400)
    u = call("/api/usage?days=7")
    assert len(u["days"]) == 7 and u["days"][-1]["free"]["n"] == 1 and u["days"][-1]["metered"]["n"] == 1
    assert u["days"][-1]["metered"]["cost"] == pytest.approx(paid["cost"]) and u["days"][-4]["free"]["n"] == 1
    assert u["days"][-1]["models"]["sonnet"]["n"] == 1 and sum(d["free"]["n"] for d in u["days"]) == 2
    cred = {c["key"]: c for c in u["credits"]}
    assert cred["TEST_KEY"]["credit"] == 5 and cred["TEST_KEY"]["spent"] == pytest.approx(paid["cost"])
    assert cred["ANTHROPIC_API_KEY"] == {"key": "ANTHROPIC_API_KEY", "spent": 0.0, "credit": 0}


def test_paid_claude_always_asks_while_plan_is_ready(router):
    call, app = router
    set_cfg(app, lambda c: (c["spend"].update(paid_enabled=True),
                            c["backends"].update(claude_code={"kind": "mock", "label": "Claude (plan)", "billing": "plan", "price": [0, 0], "enabled": True})))
    set_cfg(app, lambda c: c["backends"]["sonnet"].update(key="ANTHROPIC_API_KEY", max_tokens=100))
    call("/api/keys", {"ANTHROPIC_API_KEY": "x"})
    ev = call("/api/send", {"prompt": "hi", "backend": "sonnet"})     # far under the ask-first line, still asks
    assert ev[0]["t"] == "confirm" and ev[0]["plan"] == "claude_code" and call("/api/convs") == []
    done = call("/api/send", {"prompt": "hi", "backend": "claude_code"})[-1]["msg"]
    assert done["billing"] == "plan" and done["cost"] == 0
    u = call("/api/usage?days=7")
    assert u["plan_week"] == [{"backend": "claude_code", "n": 1, "tok": done["tok_in"] + done["tok_out"]}]
    assert u["credits"][0]["spent"] == 0 and u["spend"]["today"] == 0
