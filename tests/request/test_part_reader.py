"""the reader that asks a real model: the conversations it holds, its limit on tries, and the router's own HTTP client against a small local server"""
import http.server
import json
import threading

import pytest
from test_describe import FACTS, SPEC, T

from phlasma.router import part_reader as P


def script(*bad):
    """a model that answers well, apart from the calls numbered in bad"""
    sent = []

    def call(bid, messages):
        sent.append(messages[0]["content"])
        return "sorry" if len(sent) in bad else json.dumps(FACTS if "list the facts" in sent[-1] else SPEC)
    return sent, call


def test_two_conversations_and_the_second_never_sees_the_spec():
    sent, call = script()
    steps = []
    r = P.read(T, "any", call=call, step=lambda *a: steps.append(a))
    assert r["refused"] is None and r["tries"] == r["job"]["try"] == 1 and steps == [("spec", 1), ("facts", 1)]
    assert len(sent) == 2 and json.dumps(SPEC) not in sent[1]


def test_a_failed_part_goes_back_only_to_the_reader_it_concerns():
    sent, call = script()
    r = P.read(T, "any", call=call)
    r2 = P.again(T, "any", r, {"status": "failed", "feedback": ["the bore came out 1 mm small"], "feedback_facts": []}, call=call)
    assert len(sent) == 3 and "the bore came out 1 mm small" in sent[2] and "Your last answer was" in sent[2] and r2["job"]["try"] == 2
    sent.clear()
    r3 = P.again(T, "any", r2, {"status": "failed", "feedback": [], "feedback_facts": ["this fact did not hold"]}, call=call)
    assert len(sent) == 1 and "list the facts" in sent[0] and r3["job"]["try"] == 3
    assert P.again(T, "any", r3, {"status": "failed", "feedback": ["x"]}, call=call) is None          # three tries are all there are
    assert P.again(T, "any", r, {"status": "verified", "feedback": ["x"]}, call=call) is None
    assert P.again(T, "any", r, {"status": "failed", "feedback": []}, call=call) is None          # nothing to read again


def test_slips_and_failed_parts_share_the_tries():
    sent, call = script(1)
    r = P.read(T, "any", call=call)
    assert r["tries"] == 2 and len(sent) == 3
    assert P.again(T, "any", r, {"status": "failed", "feedback": ["x"]}, tries=2, call=call) is None


@pytest.fixture
def server(tmp_path, monkeypatch):
    state = {"reply": None, "bodies": []}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data": []}')

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["bodies"].append(b)
            self.send_response(200)
            self.end_headers()
            said = state["reply"] if state["reply"] is not None else json.dumps(FACTS if "list the facts" in b["messages"][0]["content"] else SPEC)
            for delta in ({"reasoning_content": "{let me think}"}, {"content": said[:40]}, {"content": said[40:]}):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("PHLASMA_ROUTER_DATA", str(tmp_path))
    (tmp_path / "config.json").write_text(json.dumps({"backends": {"spark": {"base_url": f"http://127.0.0.1:{s.server_port}/v1", "model": "mothron", "extra": {"max_tokens": 12000, "temperature": 0}}}}))
    yield state
    s.shutdown()
    s.server_close()


def test_through_the_router(server):
    r = P.read(T, "spark")
    assert r["refused"] is None and r["job"]["spec"]["name"] == "block"
    assert [b["model"] for b in server["bodies"]] == ["mothron"] * 2 and server["bodies"][0]["max_tokens"] == 12000 and "think" not in r["answers"]["spec"]


def test_no_answer_is_not_a_verdict_on_the_request(server):
    server["reply"] = ""
    with pytest.raises(P.NotReady, match="empty answer"):
        P.read(T, "spark")
    with pytest.raises(P.NotReady, match="not ready"):
        P.read(T, "tower")
    with pytest.raises(P.NotReady, match="no backend"):
        P.read(T, "nobody")
