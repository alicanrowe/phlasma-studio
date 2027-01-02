""""How to make it" in the window: asked for on a click, in a process of its own, kept with the run, and never able to change the part.

A stand-in for the verb (same worker, same files) keeps most tests quick; the last ones run the verb itself on invented parts."""
import json
import os
import sys
import textwrap
import time

import pytest
from phlasma.app import howto, runs, units
from tests.test_app_server import ROOT, ask, serve, until

WORKER = textwrap.dedent('''
    import json, os, subprocess, sys, threading, time
    from phlasma.app import runs, worker
    from phlasma.cad import howto as H
    def toy(job, out, log, **opts):
        how = runs._obj(os.path.join(os.path.dirname(job["run"]), "app.json"))["job"].get("toy")
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, "half.nc"), "w").write("G0")
        log("progress", text="Checking whether a laser can cut it.")
        log("noise", text="not for people")
        if how == "slow":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            open(os.path.join(os.path.dirname(out), "pids"), "w").write(f"{os.getpid()} {child.pid}")
            log("progress", text="Choosing sides and cutters.")
            time.sleep(60)
        if how == "crash": os._exit(7)
        if how == "raise": raise ValueError("internal_key went wrong")
        open(os.path.join(out, "cut.dxf"), "w").write("lines")
        doc = {"result": "laser", "headline": "Laser cut it from 6.35 mm A36 steel.", "why": ["Every wall and hole passes the cutting rules."], "machine": {"name": "Laser", "source": "assumed; bed size from its maker"}, "tools": [{"name": "flat 6", "source": "given"}],
               "assumes": ["The outline is the finished size."], "warnings": ["no STEP given: thickness and counterbores not checked"], "by_hand": ["Tap 2 holes M5. The file makes the hole at 4.2 mm, the tapping drill size."], "spots": [], "suggest": [], "label": "simulation only: nothing has been cut",
               "tried": [{"way": "cnc3", "ok": False, "why": ["2 hole(s) too narrow at 0.7874015748031497 in"]}, {"way": "laser", "ok": True, "why": []}],
               "files": [{"path": p, "name": "cut.dxf", "group": "cut", "label": "DXF cutting file", "about": "Run it again with `phlasma cad x`."} for p in ("cut.dxf", "../app.json", "/etc/passwd", "gone.dxf")]}
        json.dump(doc, open(os.path.join(out, "howto.json"), "w"))
    H.howto = toy
    root = sys.stdin.readline().strip()
    if root.startswith("howto "):
        threading.Thread(target=worker._quit_with_parent, daemon=True).start()
        from phlasma.app import howto
        howto.work(root[6:])
''')


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path / "home"))
    (tmp_path / "toy.py").write_text(WORKER)
    monkeypatch.setattr(runs, "command", lambda *a: ([sys.executable, str(tmp_path / "toy.py")], {**os.environ, "PYTHONPATH": ROOT}))
    s = serve()
    yield s
    s.close()


def part(verb="make", status="verified", step=True, **job):
    """a finished run, as a worker leaves it"""
    rid, root = runs.new_run("cad", verb, job, title="Plate")
    runs.set_state(root, state="done", run_status="ok")
    os.makedirs(os.path.join(root, "view"))
    with open(os.path.join(root, "view", "view.json"), "w") as f:
        json.dump({"id": rid, "verb": verb, "module": "cad", "title": "Plate", "status": status, "headline": "All 3 checks pass", "checks": [], "parts": [], "inputs": [], "files": []}, f)
    with open(os.path.join(root, "out", "make.json"), "w") as f:
        json.dump({"status": status, "files": {"step": "/elsewhere/part.step"}}, f)
    if step:
        with open(os.path.join(root, "out", "part.step"), "w") as f:
            f.write("solid")
    runs.release(root)
    return rid, root


def at(s, rid):
    return ask(s, "GET", f"/api/runs/{rid}/howto")[1]


def begin(s, rid, **b):
    return ask(s, "POST", f"/api/runs/{rid}/howto", b)


def answered(s, rid):
    return until(lambda: (lambda a: a["state"] not in howto.LIVE and a)(at(s, rid)))


def untouched(root):
    return {p: open(os.path.join(root, p), "rb").read() for p in ("app.json", "view/view.json", "out/make.json", "out/part.step")}


def gone(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(") ")[1][0] == "Z"
    except OSError:
        return True


def test_it_is_made_on_a_click_and_kept_with_the_run(app):
    rid, root = part()
    was, info = untouched(root), runs.info(rid)
    assert at(app, rid) == {"state": "none"} and ask(app, "GET", f"/api/runs/{rid}/view")[1]["howto"] == {"state": "none"}
    code, a, _ = begin(app, rid)
    assert code == 201 and a["state"] in (*howto.LIVE, "done")
    a = answered(app, rid)
    assert a["state"] == "done" and a["result"] == "laser" and a["headline"] == "Laser cut it from 6.35 mm A36 steel."
    assert a["label"] == "Simulation only: nothing has been cut." and a["machine"]["source"] == "Assumed; bed size from its maker." and a["tools"] == [{"name": "flat 6", "source": "Yours"}]
    assert a["instead"] == [] and a["assumes"] == ["The outline is the finished size."]
    assert untouched(root) == was and runs.info(rid) == info
    until(lambda: not app.maker.live)
    made = os.stat(os.path.join(root, "howto", "howto.json")).st_mtime_ns
    assert begin(app, rid)[1]["state"] == "done" and os.stat(os.path.join(root, "howto", "howto.json")).st_mtime_ns == made          # a second click asks nothing again
    assert ask(app, "GET", f"/api/runs/{rid}/view")[1]["howto"]["headline"] == a["headline"]


def test_the_answer_is_there_after_the_app_was_closed(app):
    rid, _ = part()
    begin(app, rid)
    a = answered(app, rid)
    app.maker.close()
    s = serve()
    try:
        assert at(s, rid) == a
    finally:
        s.close()


def test_only_its_own_files_are_listed_and_served(app, tmp_path):
    rid, root = part()
    begin(app, rid)
    a = answered(app, rid)
    assert [f["path"] for f in a["files"]] == ["howto/cut.dxf"] and a["files"][0]["about"] == "Run it again from the command line."
    f = f"/api/runs/{rid}/files/"
    code, body, h = ask(app, "GET", f + "howto/cut.dxf?download")
    assert code == 200 and body == b"lines" and "cut.dxf" in h["Content-Disposition"]
    (tmp_path / "secret").write_text("secret")
    os.symlink(tmp_path / "secret", os.path.join(root, "howto", "link.dxf"))
    for p in ("howto/../../../secret", "howto/%2e%2e/%2e%2e/%2e%2e/%2e%2e/secret", "howto/..%2f..%2f..%2f..%2fsecret", "howto/link.dxf", "howto//etc/passwd", "howto"):
        assert ask(app, "GET", f + p)[0] == 404, p


def test_stopping_ends_every_process_and_keeps_nothing(app):
    rid, root = part(toy="slow")
    was = untouched(root)
    begin(app, rid)
    a = until(lambda: (lambda x: len(x.get("steps") or []) == 2 and x)(at(app, rid)))
    assert a["state"] == "working" and a["steps"] == ["Checking whether a laser can cut it.", "Choosing sides and cutters."] and a["started"] <= time.time()
    assert ask(app, "GET", f"/api/runs/{rid}/view")[1]["howto"]["state"] == "working"          # a reload finds it at work
    pids = open(os.path.join(root, "pids")).read().split()
    assert ask(app, "POST", f"/api/runs/{rid}/howto/cancel", {})[1] == {"cancelled": True}
    if sys.platform.startswith("linux"):
        until(lambda: all(gone(p) for p in pids))
    assert at(app, rid)["state"] == "stopped" and not os.path.exists(os.path.join(root, "howto"))
    assert untouched(root) == was and runs.info(rid)["status"] == "verified"
    assert ask(app, "POST", f"/api/runs/{rid}/howto/cancel", {})[1] == {"cancelled": False}
    assert begin(app, rid)[1]["state"] in howto.LIVE          # and it can be asked again


@pytest.mark.parametrize("how", ["raise", "crash"])
def test_a_failure_leaves_the_run_alone_and_says_so_plainly(app, how):
    rid, root = part(toy=how)
    was = untouched(root)
    begin(app, rid)
    a = answered(app, rid)
    assert a["state"] == "error" and a["why"] == howto.BROKE and "internal_key" not in json.dumps(a)
    assert untouched(root) == was and runs.info(rid)["status"] == "verified" and not os.path.exists(os.path.join(root, "howto"))


def test_others_wait_their_turn_and_can_be_taken_out_of_the_queue(app):
    ids = [part(toy="slow")[0] for _ in range(3)] + [part()[0]]
    for i in ids:
        begin(app, i)
    assert [at(app, i)["state"] for i in ids] == ["working", "working", "waiting", "waiting"]
    assert ask(app, "POST", f"/api/runs/{ids[2]}/howto/cancel", {})[1]["cancelled"] and at(app, ids[2])["state"] == "stopped"
    ask(app, "POST", f"/api/runs/{ids[0]}/howto/cancel", {})
    assert answered(app, ids[3])["state"] == "done"


def test_closing_the_app_ends_it_and_the_next_start_says_so(app):
    rid, root = part(toy="slow")
    begin(app, rid)
    until(lambda: os.path.exists(os.path.join(root, "pids")))
    app.maker.close()
    assert howto.Maker(None).get(rid, root) == {"state": "stopped", "why": howto.CLOSED}
    runs._write(howto._state(root), {"state": "working", "steps": []})          # it was killed, and had no time to say anything
    assert howto.Maker(None).get(rid, root) == {"state": "stopped", "why": howto.CLOSED}


def test_a_finished_part_says_how_it_is_made_without_being_asked(app):
    """the way chosen with its files, the stock of its shopping list and the steps of the files window, for a requested part and for a thing with a generator of its own"""
    for verb, way in (("make", {"way": "laser", "headline": "Laser cut it from 6 mm A36 steel.", "why": [], "machine": {"name": "Laser", "source": "a list"}, "also": "cnc3"}), ("clamp", None)):
        rid, root = part(verb=verb)
        if way:
            runs._write(os.path.join(root, "out", "make.json"), {"status": "verified", "way": way, "files": {"step": "/elsewhere/part.step"}})
        runs._write(os.path.join(root, "out", "buy.json"), [{"name": "Plate, A36 steel", "qty": 1, "spec": "6 mm thick", "note": ""}, {"name": "Screw M6", "qty": 2, "spec": "M6", "note": ""}])
        runs._write(os.path.join(root, "out", "todo.json"), ["Cut it.", "File the edges."])
        a = at(app, rid)
        assert a["state"] == "done" and a["given"] and len(a["steps"]) == 2 and a["start"] == [{"name": "Plate, A36 steel", "spec": "6 mm thick", "qty": 1}]
        assert (a["headline"], a["also"]) == ((way["headline"], "cnc3") if way else (howto.MADE["clamp"], None))


@pytest.mark.parametrize("kw", [{"verb": "clamp"}, {"status": "failed"}, {"status": "refused"}, {"step": False}])
def test_it_is_offered_only_for_a_checked_part_of_one_piece(app, kw):
    rid, root = part(**kw)
    assert ask(app, "GET", f"/api/runs/{rid}/howto")[0] == begin(app, rid)[0] == ask(app, "POST", f"/api/runs/{rid}/howto/cancel", {})[0] == 409
    assert "howto" not in ask(app, "GET", f"/api/runs/{rid}/view")[1] and not os.path.exists(howto._state(root))


def test_sizes_follow_the_request_and_a_drill_keeps_its_own(tmp_path):
    u = units.Units(common={"mm": "in"})
    doc = {"result": "refused", "headline": "Laser cut it from 6.35 mm A36 steel.", "why": [], "by_hand": ["Tap 2 holes M5. The file makes the hole at 4.2 mm, the tapping drill size."], "spots": [{"at": [25.4, -50.8, 3.175], "text": "Hidden place at x 25.4, y -50.8, z 3.17 mm. It takes a cutter of 1.27 mm or less."}]}
    a = howto.dress(doc, str(tmp_path), str(tmp_path), u)
    assert a["headline"] == "Laser cut it from 1/4 in A36 steel." and "4.2 mm (0.165 in), the tapping drill size" in a["by_hand"][0]
    assert a["spots"] == [{"at": [25.4, -50.8, 3.175], "text": "Hidden place at x 1, y -2, z 1/8 in. It takes a cutter of 0.05 in or less."}]
    assert howto.dress(doc, str(tmp_path), str(tmp_path))["spots"][0]["text"] == doc["spots"][0]["text"]


def test_the_verb_itself_answers_through_the_worker(tmp_path, monkeypatch):
    """a plate, as `cad make` leaves it, asked about the way the server's process does it"""
    pytest.importorskip("build123d")
    from build123d import Box, export_step
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path / "home"))
    rid, root = part(step=False)
    export_step(Box(80, 50, 6.35), os.path.join(root, "out", "part.step"))
    with open(os.path.join(root, "out", "make.json"), "w") as f:
        json.dump({"status": "verified", "process": "cnc", "files": {"step": "part.step"}, "spec": {"material": "A36", "name": "plate"}, "threads": [], "assumed": [{"key": "process"}]}, f)
    howto.work(root)
    a = howto.Maker(None).get(rid, root)
    assert a["result"] == "laser" and [f["path"] for f in a["files"]] == ["howto/cut.dxf"] and a["label"].startswith("Simulation only")


def test_no_method_of_the_window_hides_another_of_the_same_name():
    """the mark on a place went missing when a second `spot` was added to the same class: the later one wins, in silence"""
    import glob
    import re
    for f in glob.glob(os.path.join(ROOT, "phlasma", "app", "static", "js", "**", "*.js"), recursive=True):
        with open(f, encoding="utf-8") as fh:
            for body in re.split(r"^(?:export )?class ", fh.read(), flags=re.M)[1:]:
                names = re.findall(r"^  (?:static |async )*((?:get |set )?\w+)\([^)]*\) \{", re.split(r"^}", body, flags=re.M)[0], re.M)
                twice = {n for n in names if names.count(n) > 1}
                assert not twice, (os.path.basename(f), twice)
