"""Router: policy, fallback, the HTTP API end to end against stand-in backends, and the savings ledger."""
import json, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from phlasma.router import brain as BR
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
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": "fake-1"}]}).encode(), "application/json")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/embeddings"):      # a stand-in local embeddings server: one axis per topic word
            vec = lambda s: [float(w in s.lower()) for w in ("walnut", "glue", "tailscale")] + [0.01]
            return self._send(200, json.dumps({"data": [{"index": i, "embedding": vec(s)} for i, s in enumerate(body["input"])]}).encode(), "application/json")
        FakeOpenAI.seen.append(body)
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


HARD = "Prove the bound, think carefully, and audit the architecture trade-offs"
PLAN = {"kind": "mock", "label": "Claude (plan)", "billing": "plan", "price": [0, 0], "enabled": True}
DEAD = "http://127.0.0.1:9/v1"


def test_auto_is_the_default_local_for_routine_subscription_for_harder(router):
    call, app = router
    assert call("/api/state")["auto"] is True
    m = call("/api/send", {"prompt": "what is a mortise"})[-1]["msg"]            # no model named anywhere
    assert (m["backend"], m["route"]["mode"], m["billing"], m["cost"]) == ("tower", "auto", "free", 0)
    assert m["route"]["why"] == "Routine task, kept on your own machine."
    assert (m["content"], m["tok_in"], m["tok_out"], m["status"]) == ("local answer", 1000, 500, "done")
    # harder work with no subscription route set up stays local and says so
    m = call("/api/send", {"prompt": HARD})[-1]["msg"]
    assert m["backend"] == "tower" and m["route"]["tier"] == "hard" and "stayed on your own machine" in m["route"]["why"]
    set_cfg(app, lambda c: c["backends"].update(claude_code=dict(PLAN)))
    m = call("/api/send", {"prompt": HARD})[-1]["msg"]
    assert (m["backend"], m["billing"], m["cost"]) == ("claude_code", "plan", 0) and "on your subscription" in m["route"]["why"]
    # routine work does not touch the subscription even when it is ready
    assert call("/api/send", {"prompt": "what is a tenon"})[-1]["msg"]["backend"] == "tower"
    # a private prompt stays local however hard it is, from the tick box or from its own wording
    m = call("/api/send", {"prompt": HARD, "private": True})[-1]["msg"]
    assert m["backend"] == "tower" and m["route"]["private"] and ["claude_code", "private prompt stays on your own machines"] in m["route"]["skipped"]
    m = call("/api/send", {"prompt": HARD + " for my bank account password"})[-1]["msg"]
    assert m["backend"] == "tower" and m["route"]["why"] == "Private, kept on your own machine."
    # plain arithmetic never reaches a model
    m = call("/api/send", {"prompt": "what is 18% of 2450?"})[-1]["msg"]
    assert (m["backend"], m["content"], m["cost"], m["tok_out"]) == ("calc", "18% of 2450 = 441", 0, 0)


def test_manual_override_is_explicit_and_respects_local_only(router):
    call, app = router
    set_cfg(app, lambda c: c["spend"].update(paid_enabled=True))
    m = call("/api/send", {"prompt": "what is a mortise", "backend": "sonnet"})[-1]["msg"]
    assert (m["backend"], m["route"]["mode"], m["route"]["auto_pick"], m["billing"]) == ("sonnet", "manual", "tower", "metered")
    assert m["route"]["why"] == "You picked this model." and m["cost"] > 0
    assert m["baseline"] == pytest.approx(P.cost([4.0, 20.0], m["tok_in"], m["tok_out"]))
    set_cfg(app, lambda c: c["auto"].update(local_only=True))
    ev = call("/api/send", {"prompt": "hi", "backend": "sonnet"})
    assert ev[0]["t"] == "err" and "Local-only is on" in ev[0]["msg"]
    assert call("/api/send", {"prompt": "hi", "backend": "tower"})[-1]["msg"]["backend"] == "tower"


def test_local_provider_unavailable(router):
    call, app = router
    set_cfg(app, lambda c: (c["backends"]["tower"].update(base_url=DEAD), c["spend"].update(paid_enabled=True)))
    ev = call("/api/send", {"prompt": "what is a mortise"})
    assert ev[0]["t"] == "err" and "Check that the local model is running" in ev[0]["msg"] and "Nothing was charged" in ev[0]["msg"]
    assert call("/api/convs") == [] and call("/api/state")["spend"]["today"] == 0
    ev = call("/api/send", {"prompt": HARD, "private": True})
    assert ev[0]["t"] == "err" and "private" in ev[0]["msg"]
    # the subscription may stand in for work above routine, never a paid model
    set_cfg(app, lambda c: c["backends"].update(claude_code=dict(PLAN)))
    assert call("/api/send", {"prompt": "what is a mortise"})[0]["t"] == "err"
    m = call("/api/send", {"prompt": "Write a function that parses these dates"})[-1]["msg"]
    assert m["backend"] == "claude_code" and m["route"]["why"].startswith("No local model was available")
    assert call("/api/state")["spend"]["today"] == 0


def test_claude_allowance_exhausted(router):
    call, app = router
    set_cfg(app, lambda c: (c["backends"].update(claude_code=dict(PLAN)), c["auto"]["plan_caps"].update(claude_code={"day": 1, "week": 50}),
                            c["spend"].update(paid_enabled=True)))
    assert call("/api/send", {"prompt": HARD})[-1]["msg"]["backend"] == "claude_code"
    m = call("/api/send", {"prompt": HARD})[-1]["msg"]                           # the router's own cap is reached
    assert m["backend"] == "tower" and any(b == "claude_code" and "today's subscription allowance" in w for b, w in m["route"]["skipped"])
    # the provider itself says the allowance is gone: fall back to an allowed route, then leave the subscription alone
    set_cfg(app, lambda c: (c["backends"]["claude_code"].update(fail="usage limit reached", fail_limit=True),
                            c["auto"]["plan_caps"].update(claude_code={"day": 99, "week": 99})))
    ev = call("/api/send", {"prompt": HARD})
    m = ev[-1]["msg"]
    assert [e["t"] for e in ev][:2] == ["job", "fallback"] and m["backend"] == "tower" and m["route"]["why"].endswith("Claude (plan) failed first.")
    assert call("/api/state")["plan_use"]["claude_code"]["limited_until"]
    m = call("/api/send", {"prompt": HARD})[-1]["msg"]
    assert m["backend"] == "tower" and any(b == "claude_code" and "used up" in w for b, w in m["route"]["skipped"])
    assert call("/api/state")["spend"]["today"] == 0 and "sonnet" not in call("/api/state")["stats"]["by_backend"]


def test_auto_never_falls_back_to_paid(router):
    call, app = router
    def cfg(c):
        c["spend"].update(paid_enabled=True, confirm_over_usd=100)               # paid is switched on and would not even ask
        c["auto"]["allow"] = ["calc", "tower", "claude_code", "sonnet", "opus"]    # and someone listed paid models for Auto
        c["backends"].update(claude_code=dict(PLAN, fail="usage limit reached", fail_limit=True))
        c["backends"]["tower"].update(base_url=DEAD)
    set_cfg(app, cfg)
    ev = call("/api/send", {"prompt": HARD})
    assert ev[-1]["t"] == "err" and "nothing was charged" in ev[-1]["msg"].lower()
    r = call("/api/route", {"prompt": HARD})
    assert r["backend"] is None and ["sonnet", "separately billed, never used by Auto"] in r["skipped"]
    st = call("/api/state")
    assert st["spend"]["today"] == 0 and not any(b in st["stats"]["by_backend"] for b in ("sonnet", "opus", "haiku"))


def test_ledger_matches_what_ran(router):
    call, app = router
    set_cfg(app, lambda c: (c["backends"].update(claude_code=dict(PLAN)), c["spend"].update(paid_enabled=True)))
    call("/api/send", {"prompt": "what is a mortise"}); call("/api/send", {"prompt": "what is a tenon"})
    call("/api/send", {"prompt": "2+2"})
    plan = call("/api/send", {"prompt": HARD})[-1]["msg"]
    assert call("/api/send", {"prompt": "hi", "backend": "sonnet"})[0]["plan"] == "claude_code"     # asks first, nothing recorded
    paid = call("/api/send", {"prompt": "hi", "backend": "sonnet", "confirm": True})[-1]["msg"]
    u = call("/api/usage?days=7")
    today = u["days"][-1]
    assert (today["free"]["n"], today["plan"]["n"], today["metered"]["n"]) == (3, 1, 1)
    assert {k: v["n"] for k, v in today["models"].items()} == {"tower": 2, "calc": 1, "claude_code": 1, "sonnet": 1}
    assert today["free"]["cost"] == 0 and today["plan"]["cost"] == 0 and today["metered"]["cost"] == pytest.approx(paid["cost"])
    assert u["spend"]["today"] == pytest.approx(paid["cost"]) and paid["cost"] == pytest.approx(P.cost([2.0, 10.0], paid["tok_in"], paid["tok_out"]))
    assert u["plan_use"]["claude_code"]["day"] == 1 and u["plan_week"] == [{"backend": "claude_code", "n": 1, "tok": plan["tok_in"] + plan["tok_out"]}]
    by = u["stats"]["by_backend"]
    assert (by["tower"]["n"], by["calc"]["n"], by["claude_code"]["n"], by["sonnet"]["n"]) == (2, 1, 1, 1)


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


def _vault(tmp_path):
    v = tmp_path / "vault"
    (v / "wiki" / "decisions").mkdir(parents=True)
    (v / ".secrets").mkdir(); (v / "raw").mkdir(); (v / "wiki" / "tower").mkdir()
    (v / "wiki" / "decisions" / "walnut-finish.md").write_text(
        "---\ntitle: x\n---\n# Walnut finish decision\n\nWe decided the walnut benches get three coats of hardwax oil, "
        "sanded to 320 grit between coats.\n\n## Glue\n\nUse hide glue for the walnut bench joints so they can be repaired later.\n")
    (v / "wiki" / "tower" / "runbook.md").write_text(
        "# Tower runbook\n\nThe router is served on the tailnet with Tailscale Serve and Funnel stays off.\n\n"
        "## Sign-in\n\nThe tower desk password: hunter2 and nothing else on this line matters much.\n\n"
        "## Card\n\nPaid with card 4242 4242 4242 4242 for the walnut order, keep for records.\n")
    (v / ".secrets" / "walnut.md").write_text("# Walnut supplier secret\n\nThe walnut supplier portal login lives here and must never be read.\n")
    (v / "wiki" / "server-logins.md").write_text("# Logins\n\nwalnut walnut walnut tower login list that must never be indexed.\n")
    (v / "wiki" / "llc-packet.md").write_text("# LLC packet\n\nwalnut walnut certificate of change pages that must never be indexed.\n")
    (v / "raw" / "clip.md").write_text("# Clip\n\nwalnut walnut walnut a saved web clipping that the exclude list leaves out.\n")
    (tmp_path / "outside.md").write_text("# Outside\n\nwalnut walnut walnut a note outside the folder that a link points at.\n")
    try:
        (v / "wiki" / "link.md").symlink_to(tmp_path / "outside.md")
    except OSError:
        pass
    return v


def test_notes_index_leaves_secrets_out(tmp_path):
    v = _vault(tmp_path)
    cfg = {"enabled": True, "paths": [str(v)], "exclude": ["raw/*"]}
    b = BR.Brain(tmp_path / "brain.db")
    st = b.sync(cfg)
    assert st["files"] == 2 and st["left_out_passages"] == 2 and st["left_out_files"] >= 4
    hits = b.search("how are the walnut benches finished", 4)
    assert hits[0]["path"] == "vault/wiki/decisions/walnut-finish.md" and hits[0]["heading"] == "Walnut finish decision"
    everything = " ".join(h["path"] + h["text"] for q in ("walnut", "walnut login password card", "tower tailnet serve") for h in b.search(q, 10))
    for banned in ("hunter2", "4242", ".secrets", "server-logins", "llc-packet", "raw/clip", "Outside", "supplier"):
        assert banned not in everything
    assert b.search("what is the capital of France") == [] and b.search("walnut zebra") == []      # one shared word is not enough
    # an edit is picked up, a removed note disappears
    (v / "wiki" / "decisions" / "walnut-finish.md").unlink()
    assert b.sync(cfg)["files"] == 1 and b.search("walnut benches hardwax") == []
    assert BR.local_address("http://127.0.0.1:11434/v1") and BR.local_address("http://100.82.171.121:8000/v1")
    assert not BR.local_address("https://api.openai.com/v1") and BR.embedder({"embed": {"base_url": "https://api.openai.com/v1", "model": "m"}}) is None


def test_local_models_answer_with_notes_and_show_sources(router):
    call, app = router
    v = _vault(call.tmp)
    def on(c):
        c["brain"].update(enabled=True, paths=[str(v)], exclude=["raw/*"])
        c["backends"].update(claude_code=dict(PLAN))
    set_cfg(app, on)
    assert call("/api/notes/reindex", {})["files"] == 2
    FakeOpenAI.seen.clear()
    m = call("/api/send", {"prompt": "how are the walnut benches finished?"})[-1]["msg"]
    assert m["backend"] == "tower" and m["route"]["sources"][0] == {"n": 1, "path": "vault/wiki/decisions/walnut-finish.md", "heading": "Walnut finish decision"}
    sent = FakeOpenAI.seen[-1]["messages"]
    assert sent[0]["role"] == "system" and "three coats of hardwax oil" in sent[0]["content"] and "hunter2" not in json.dumps(sent)
    # nothing in the notes about it: no notes are attached and none are claimed
    m = call("/api/send", {"prompt": "what is the capital of France"})[-1]["msg"]
    assert m["route"]["sources"] == [] and FakeOpenAI.seen[-1]["messages"][0]["role"] == "user"
    # switched off for this device
    m = call("/api/send", {"prompt": "how are the walnut benches finished?", "notes": False, "memory": False})[-1]["msg"]
    assert m["route"]["sources"] == [] and FakeOpenAI.seen[-1]["messages"][0]["role"] == "user"
    # a route outside your machines never receives notes, picked by Auto or by hand
    m = call("/api/send", {"prompt": HARD + " for the walnut benches hardwax finish"})[-1]["msg"]
    assert m["backend"] == "claude_code" and m["route"]["sources"] == [] and "hardwax oil, sanded" not in m["content"]
    m = call("/api/send", {"prompt": "how are the walnut benches finished?", "backend": "claude_code"})[-1]["msg"]
    assert m["backend"] == "claude_code" and m["route"]["sources"] == []
    # the app cannot repoint the router at other folders or send embeddings elsewhere
    cfg = call("/api/config"); cfg["brain"]["paths"] = ["/"]; cfg["brain"]["embed"] = {"base_url": "https://example.com/v1", "model": "m"}
    call("/api/config", cfg)
    assert call("/api/config")["brain"]["paths"] == [str(v)] and call("/api/config")["brain"]["embed"]["base_url"] == ""
    assert call("/api/state")["notes"] is True and call("/api/notes")["ranking"] == "words"


def test_notes_with_local_embeddings(router):
    call, app = router
    v = _vault(call.tmp)
    fake_url = app.conf.load()["backends"]["tower"]["base_url"]
    set_cfg(app, lambda c: c["brain"].update(enabled=True, paths=[str(v)], exclude=["raw/*"], embed={"base_url": fake_url, "model": "fake-embed"}))
    st = call("/api/notes/reindex", {})
    assert st["with_embeddings"] == st["passages"] > 0 and call("/api/notes")["ranking"] == "words and local embeddings"
    hits = app.brain.search("which glue", 2, 6000, BR.embedder(app.conf.load()["brain"]))      # one word: meaning ranking adds the match
    assert hits and hits[0]["heading"] == "Glue"


def test_memory_saves_recalls_locally_and_deletes(router):
    call, app = router
    FakeOpenAI.seen.clear()
    a = call("/api/send", {"prompt": "what is the walnut glue open time? my api key is sk-abcdefghijklmnop1234"})[-1]["msg"]
    assert a["backend"] == "tower" and app.memory.count() == 1
    saved = call("/api/memory")["items"][0]
    assert "sk-abcdefgh" not in saved["prompt"] and saved["redactions"] >= 1
    b = call("/api/send", {"prompt": "remind me the walnut glue open time"})[-1]["msg"]       # local route: gets the memory
    assert b["route"]["memory_used"] == [saved["id"]]
    assert "memory #%d" % saved["id"] in json.dumps(FakeOpenAI.seen[-1]["messages"])
    c = call("/api/send", {"prompt": "walnut glue open time", "backend": "slow"})[-1]["msg"]            # cloud route: never
    assert c["route"]["memory_used"] == []
    n = app.memory.count()
    call("/api/send", {"prompt": "private walnut glue note", "private": True})
    assert app.memory.count() == n                                                         # private prompts are not saved
    assert saved["id"] in [m["id"] for m in call("/api/memory?q=walnut+glue")["items"]]
    assert call(f"/api/memory?id={saved['id']}", method="DELETE")["ok"]
    assert all(m["id"] != saved["id"] for m in call("/api/memory")["items"])


def test_memory_with_local_embeddings_and_host_only_config(router):
    call, app = router
    fake_url = app.conf.load()["backends"]["tower"]["base_url"]
    set_cfg(app, lambda c: c["memory"].update(embed={"base_url": fake_url, "model": "fake-embed"}))
    call("/api/send", {"prompt": "tailscale serve setup steps"})
    assert app.memory.list(1)
    assert MEM_name(app) == "srv-fake-embed"
    cfg = call("/api/config"); cfg["memory"]["embed"] = {"base_url": "https://example.com/v1", "model": "m"}
    call("/api/config", cfg)
    assert call("/api/config")["memory"]["embed"]["base_url"] == fake_url


def MEM_name(app):
    from phlasma.router import memory as M
    return M.embedder(app.conf.load())[0]
