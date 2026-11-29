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
    cfg["backends"]["haiku"] = {"kind": "mock", "label": "Haiku", "price": [0.10, 0.50], "fail": "boom"}
    cfg["backends"]["sonnet"] = {"kind": "mock", "label": "Sonnet", "price": [2.0, 10.0]}
    cfg["backends"]["opus"] = {"kind": "mock", "label": "Opus", "price": [4.0, 20.0]}
    cfg["backends"]["openai"]["key"] = "TEST_ONLY_OPENAI"
    Config(tmp_path).save(cfg)
    app = App(tmp_path)
    srv, url = _serve(make_handler(app))

    def call(path, body=None, code=app.code, method=None):
        req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Router-Code": code, "Content-Type": "application/json"}, method=method)
        raw = urllib.request.urlopen(req, timeout=10).read().decode()
        return [json.loads(l) for l in raw.splitlines() if l] if path == "/api/send" else json.loads(raw)
    yield call, app
    srv.shutdown(); fake.shutdown()


def test_auth_and_static(router):
    call, app = router
    with pytest.raises(urllib.error.HTTPError) as e:
        call("/api/state", code="wrong")
    assert e.value.code == 401
    call("/api/keys", {"TEST_ONLY_OPENAI": "sk-secret-value"})
    state = call("/api/state")
    assert state["keys"]["TEST_ONLY_OPENAI"] is True
    assert "sk-secret-value" not in json.dumps(state) + json.dumps(call("/api/config"))
    assert (app.conf.keys_path.stat().st_mode & 0o777) == 0o600


def test_send_local_then_stronger_and_ledger(router):
    call, app = router
    ev = call("/api/send", {"prompt": "summarize this note about lunch"})
    done = ev[-1]
    assert done["t"] == "done" and done["msg"]["backend"] == "tower" and done["msg"]["content"] == "local answer"
    assert (done["msg"]["tok_in"], done["msg"]["tok_out"], done["msg"]["cost"]) == (1000, 500, 0)
    assert done["msg"]["baseline"] == pytest.approx(0.014)          # 1000 in + 500 out on Opus
    assert done["stats"]["saved"] == pytest.approx(0.014)
    # Stronger: one tier up from the tower is medium -> Sonnet. The first answer is kept as spend only.
    ev = call("/api/send", {"redo_of": done["msg"]["id"]})
    again = ev[-1]["msg"]
    assert again["backend"] == "sonnet" and again["route"]["mode"] == "stronger"
    rows = call(f"/api/conv?id={again['conv']}")
    assert [r["role"] for r in rows] == ["user", "assistant", "assistant"] and rows[1]["superseded"] == 1
    s = ev[-1]["stats"]
    assert s["redone"] == 1 and s["saved"] == pytest.approx(s["baseline"] - s["spent"])
    # follow-up in the same thread sticks to Sonnet and carries the kept history only
    ev = call("/api/send", {"prompt": "shorten it", "conv": again["conv"]})
    assert ev[-1]["msg"]["backend"] == "sonnet" and ev[0]["route"]["mode"] == "sticky"


def test_failing_backend_falls_through(router):
    call, app = router
    cfg = app.conf.load()
    cfg["tiers"]["easy"] = ["haiku", "tower"]                       # haiku is set to fail
    app.conf.save(cfg)
    ev = call("/api/send", {"prompt": "what is a mortise"})
    assert [e["t"] for e in ev][:2] == ["route", "fallback"] and ev[-1]["msg"]["backend"] == "tower"
    assert ["haiku", "boom"] in ev[-1]["msg"]["route"]["skipped"]


def test_manual_and_nothing_ready(router):
    call, app = router
    ev = call("/api/send", {"prompt": "what is a tenon", "backend": "opus"})
    assert ev[-1]["msg"]["backend"] == "opus" and ev[-1]["msg"]["route"]["mode"] == "manual"
    ev = call("/api/send", {"prompt": "hello", "backend": "gemini"})
    assert ev[-1]["t"] == "err" and "no key" in ev[-1]["msg"]
