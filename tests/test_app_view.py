"""What the window draws: every verb run once for real, then its parts, dimensions, checks, joints and previews measured against the run's own files."""
import io
import itertools
import json
import os
import re
import threading
import time

import numpy as np
import pytest

pytest.importorskip("build123d")
pytest.importorskip("trimesh")
from phlasma.app import anchors, assembly, catalog, checks as CK, parse, preview, runs, view, worker  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

CAT = catalog.CATALOG
EXTRA = {"clamp": {"a_mm": [30.5, 30.5], "t_mm": [16.0, 16.0]}}          # both sizes pinned: no search, and a test that pins are honoured


def base(verb):
    return {**{i["key"]: i["default"] for i in CAT[verb]["inputs"] if i["required"]}, **parse.parse(CAT[verb]["example"])["job"], **EXTRA.get(verb, {})}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """verb -> (run root, view), each made on first use by the same code the window's worker runs"""
    mp = pytest.MonkeyPatch()
    mp.setenv("PHLASMA_APP_HOME", str(tmp_path_factory.mktemp("home")))
    done = {}

    def get(verb, **kw):
        key = (verb, json.dumps(kw, sort_keys=True))
        if key not in done:
            _, root = runs.new_run("cad", verb, {**base(verb), **kw}, title=CAT[verb]["title"])
            worker.work(root)
            done[key] = root, json.load(open(os.path.join(root, "view", "view.json")))
        return done[key]
    yield get
    mp.undo()


VERBS = [v for v, c in CAT.items() if c["module"] == "cad" and not c.get("free")]  # a free request has no fixed inputs and its example takes minutes: tests/test_app_make.py  # garments: tests/test_garment_block.py


@pytest.mark.parametrize("verb", VERBS)
def test_example_is_verified_and_everything_is_drawn(made, verb):
    root, v = made(verb)
    assert v["status"] == "verified" and v["view_error"] is None
    assert v["parts"] and 3 <= len(v["results"]) <= 6
    for p in v["parts"]:
        assert os.path.exists(os.path.join(root, p["glb"])) and p["volume_mm3"] > 0
        assert "_" not in p["name"] and p["material"]["label"] and "_" not in p["material"]["label"]
    for r in v["results"]:
        assert r["value"] not in (None, "") and "_" not in r["label"]


@pytest.mark.parametrize("verb", VERBS)
def test_dimensions_are_true_tied_to_real_keys_and_never_meet(made, verb):
    _, v = made(verb)
    keys = {i["key"] for i in CAT[verb]["inputs"]}
    lines = {}
    for d in v["dims"]:
        a, b, off = (np.array(d[k]) for k in ("a", "b", "off"))
        assert np.linalg.norm(b - a) == pytest.approx(d["value"], abs=2e-3), d["id"]
        assert d["input"] is None or d["input"] in keys
        if d["input"] and not d.get("at_least"):
            assert d["value"] == pytest.approx(float({i["key"]: i for i in v["inputs"]}[d["input"]]["value"]), abs=2e-3)
        assert abs(off @ (b - a)) < 1e-9, f"{d['id']} is pushed along itself"
        t = np.linspace(0, 1, 60)[:, None]
        lines[d["id"]] = a + off + t * (b - a)
    for (i, p), (j, q) in itertools.combinations(lines.items(), 2):
        assert np.linalg.norm(p[:, None] - q[None], axis=-1).min() > 1.5, f"{i} meets {j}"


@pytest.mark.parametrize("verb", VERBS)
def test_dimension_ends_lie_on_what_is_drawn(made, verb):
    _, v = made(verb)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for p in v["parts"]:
        M, (l, h) = np.array(p["pose"]).reshape(4, 4), np.array(p["bbox"])
        c = np.array([(*q, 1) for q in itertools.product(*zip(l, h))]) @ M.T
        lo, hi = np.minimum(lo, c[:, :3].min(0)), np.maximum(hi, c[:, :3].max(0))
    for d in v["dims"]:
        if d["id"] == "hole":                                    # the hole a spring must fit is wider than the spring, and isn't drawn
            continue
        for e in (d["a"], d["b"]):
            assert (np.array(e) > lo - 0.01).all() and (np.array(e) < hi + 0.01).all(), d["id"]


@pytest.mark.parametrize("verb", VERBS)
def test_checks_read_plainly_and_carry_their_numbers_and_sources(made, verb):
    root, v = made(verb)
    keys = {i["key"] for i in CAT[verb]["inputs"]}
    names = [c["name"] for c in v["checks"]]
    assert names and len(set(names)) == len(names)
    for c in v["checks"]:
        assert not re.search(r"[\d<>='\"_()]", c["name"].replace("n't", "nt")) and len(c["name"]) <= 42, c["name"]
        assert c["question"].endswith("?") and c["source"] and c["method"]
        assert c["limit"] is not None and c["op"] in (">=", "<=") and c["value"] is not None
        assert set(c["inputs"]) <= keys
        assert (c["value"] >= c["limit"]) == (c["op"] == ">=") or c["value"] == c["limit"]
    rec = json.load(open(os.path.join(root, "out/verify/seal/sealed_record.json")))
    assert len(v["checks"]) + len(v["record"]["skipped"]) == len(rec["requirements"])
    assert v["record"]["digest"] == rec["seal"]["digest"]
    # a book or standard is named only when the run's own record names it
    text = json.dumps(rec) + "".join(open(os.path.join(root, "out/verify/work", f)).read() for f in os.listdir(os.path.join(root, "out/verify/work")) if f.endswith(".json"))
    for c in v["checks"]:
        for word in re.findall(r"Shigley|ISO \d+(?:-\d)?|VDI \d+|Roark|Timoshenko|ASTM A\d+|DIN \d+|HIWIN|NSK|Palmgren|Lewis", c["source"]):
            assert word in text, (c["name"], word)


@pytest.mark.parametrize("verb", [v for v in VERBS if v != "spring"])
def test_drawn_parts_are_the_parts_in_the_files(made, verb):
    from build123d import import_step
    root, v = made(verb)
    seen = 0
    for p in {p["step"]: p for p in v["parts"] if p["step"]}.values():
        if verb == "spur_gear" and p["id"] == "gear":            # reading a gear back takes half a minute; the pinion proves the outline
            continue
        s = import_step(os.path.join(root, "out", p["step"]))
        assert p["volume_mm3"] / p.get("copies", 1) == pytest.approx(float(s.volume), rel=2e-3), p["id"]          # alike parts are drawn together and share one file
        seen += 1
    assert seen


def test_pins_hold_the_solvers_sizes(made):
    _, v = made("clamp")
    pins = {d["pin"]: d["value"] for d in v["dims"] if d.get("pin")}
    assert pins == {"a_mm": 30.5, "t_mm": 16.0}


# ---- the catalog and the tables against the generators themselves
def _reads(verb):
    src = open(os.path.join(os.path.dirname(catalog.__file__), "..", "cad", verb + ".py")).read()
    return {m[1]: m[2].strip() for m in re.finditer(r"req\.get\(\"(\w+)\", ([^(),\[\]]+)\)", src)}, src


@pytest.mark.parametrize("verb", VERBS)
def test_defaults_are_the_generators_own(verb):
    got, src = _reads(verb)
    for i in CAT[verb]["inputs"]:
        assert f'"{i["key"]}"' in src, f"{i['key']} is not read by the generator"
        if not i["required"]:
            assert i["key"] in got, i["key"]
            assert i["default"] == eval(got[i["key"]], {"__builtins__": {}}), i["key"]


ROWTEXT = {"bearing": "bearing 'bearing'", "fatigue": "load point, rotating", "proof": "joint' proof", "separation": "joint' separation"}


@pytest.mark.parametrize("verb", [v for v in assembly.PLACED])
def test_each_check_lists_every_input_that_moves_it(verb, tmp_path, monkeypatch):
    """run the sizing with one input changed at a time and compare the rows; the judge is stubbed, only its inputs matter here"""
    from phlasma.cad import deliver as DL, lifecycle as LC, verbs as VB, verify as VF
    monkeypatch.setattr(VF, "verify", lambda *a, **k: {"outputs": {}, "checks": {"no_requirement_failed": {"pass": True}, "sealed_and_accepted": {"pass": True}}, "metrics": {"record_status": "verified"}})
    monkeypatch.setattr(DL, "step", lambda shape, path, *a, **k: path)
    from phlasma.cad import spur_gear as SG
    whole = SG.wheel_solid
    monkeypatch.setattr(SG, "wheel_solid", lambda w, m, F, teeth=True: whole(w, m, F, teeth=False))          # cutting the teeth takes seconds a gear, and no row reads them
    n = itertools.count()

    def rows(job):
        o = tmp_path / str(next(n))
        o.mkdir()
        VB.VERBS[verb](job, str(o), lambda *a, **k: None)
        st = json.load(open(next(o.glob("*.verify.json"))))["stages"]
        R = {re.sub(r"\(.*?\)", "", f["name"]): (f["value"], f["limit"]) for f in LC.eval_formulas(st["formulas"], {})}
        for b in st.get("bearing", []):
            r = LC.bearing_life(b)
            R[ROWTEXT["bearing"]] = (r["L10h"], r["required_h"])
        for b in st.get("fatigue", []):
            R[ROWTEXT["fatigue"]] = (LC.fatigue_check(b)["min_safety_factor"],)
        for b in st.get("bolted", []):
            r = LC.bolted_joint(b)["rows"]
            R[ROWTEXT["proof"]], R[ROWTEXT["separation"]] = (r["proof"]["value"],), (r["separation"]["value"],)
        return R
    job = {**{i["key"]: i["default"] for i in CAT[verb]["inputs"]}, **base(verb)}
    if verb == "shaft_bearing":
        job["torque_nm"] = 4
    first = rows(job)
    table = {k: next((set(ins or []) for rx, _, _, ins in CK.ROWS[verb] if re.search(rx, k, re.I)), None) for k in first}
    assert None not in table.values(), [k for k, t in table.items() if t is None]
    missing = set()
    for i in CAT[verb]["inputs"]:
        for x in ([c["value"] for c in i["choices"]] if i["type"] == "choice" else [job[i["key"]] * f or 1 for f in (0.6, 1.25, 1.6)]):
            try:
                R = rows({**job, i["key"]: x})
            except BadJob:
                continue
            for k in first.keys() & R.keys():
                if any(abs(p - q) > 1e-9 * max(1, abs(p)) for p, q in zip(first[k], R[k])) and i["key"] not in table[k]:
                    missing.add(f"{i['key']} moves {k}")
    assert not missing, "\n".join(sorted(missing))


# ---- text
@pytest.mark.parametrize("text, want", [("base sag: 0.0073 mm <= 0.01", (0.0073, "<=", 0.01, "mm")), ("bearing 'b': 49912 h against 20000 h", (49912.0, ">=", 20000.0, "h")), ("safety factor 2.23 somewhere is at least 1.5", (2.23, ">=", 1.5, "x")), ("nothing here", None)])
def test_numbers_are_read_out_of_text(text, want):
    assert CK.numbers(text) == want


def test_an_unknown_row_still_gets_a_plain_name():
    n = CK.fallback_name("'flange_bolt spacing (ISO 1234) at 12.5 mm' >= 3")
    assert n == "Flange bolt spacing"


def test_a_refusal_names_inputs_as_the_window_does():
    assert view.plain("clamp: requirements need 'hand_torque_nm'", "clamp") == "This needs a value for hand torque."


def test_method_splits_at_its_own_bracket():
    assert CK.split_method("a + b (see (1) and (2))") == ("a + b", "see (1) and (2)")
    assert CK.split_method("plain") == ("plain", "")


# ---- shapes made without the CAD kernel
def test_gear_mesh_is_closed_and_full():
    import trimesh
    from phlasma.cad.gear_profile import tooth_outline
    (V, F, N), vol = assembly.prism(tooth_outline(2.0, 21), 12.0)
    m = trimesh.Trimesh(V, F, process=False)
    m.merge_vertices(merge_norm=True)
    assert m.is_watertight and m.volume == pytest.approx(vol, rel=1e-6)
    assert np.einsum("ij,ij->i", np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), N[F[:, 0]]).min() > -1e-9


def test_coil_keeps_its_length_and_bends_to_the_squeezed_shape():
    V, F, N = assembly.coil(1.2, 10.2, 7, 28.0)
    W, G, _ = assembly.coil(1.2, 10.2, 7, 13.0)
    assert V.shape == W.shape and (F == G).all()                  # same mesh, so the window can go from one to the other
    assert (V[:, 2].min(), V[:, 2].max()) == pytest.approx((0, 28.0)) and W[:, 2].max() == pytest.approx(13.0)
    assert np.hypot(V[:, 0], V[:, 1]).max() == pytest.approx(5.7, abs=0.02)
    assert np.isfinite(N).all()


# ---- motion
@pytest.mark.parametrize("verb", VERBS)
def test_joints_move_real_parts(made, verb):
    root, v = made(verb)
    ids, js = {p["id"] for p in v["parts"]}, {j["id"]: j for j in v["joints"]}
    for j in js.values():
        assert j["child"] in ids and (j["parent"] is None or j["parent"] in ids)
        assert j["min"] <= j["value"] <= j["max"] and np.linalg.norm(j["axis"]) == pytest.approx(1)
        if "ratio_of" in j:
            k = js[j["ratio_of"]["joint"]]
            ends = sorted((j["ratio_of"]["ratio"] * k["min"], j["ratio_of"]["ratio"] * k["max"]))
            assert ends == pytest.approx([j["min"], j["max"]])
        if "blend" in j:
            assert os.path.exists(os.path.join(root, j["blend"]["glb"]))


def test_gears_stay_out_of_each_other_while_they_turn(made):
    shapely = pytest.importorskip("shapely.geometry")
    from shapely import affinity
    from phlasma.cad.gear_profile import cut_outline
    root, v = made("spur_gear")
    s = json.load(open(os.path.join(root, "out", "spur_gear.json")))
    g, j = v["parts"][1], v["joints"][1]
    M = np.array(g["pose"]).reshape(4, 4)
    a, b = (shapely.Polygon(cut_outline(s["module_mm"], n)) for n in (s["pinion_teeth"], s["gear_teeth"]))
    b = affinity.affine_transform(b, [*M[0, :2], *M[1, :2], M[0, 3], M[1, 3]])
    for t in np.linspace(0, 360 / s["pinion_teeth"], 9):
        p, q = affinity.rotate(a, t, origin=(0, 0)), affinity.rotate(b, t * j["ratio_of"]["ratio"], origin=(M[0, 3], 0))
        assert p.intersection(q).area == 0


# ---- previews
@pytest.fixture(scope="module")
def previewer():
    p = preview.Previewer()
    yield p
    p.close()


CHANGE = {"clamp": ("opening_mm", 110, "opening"), "stage": ("x_travel_mm", 260, "x_travel"), "spring": ("deflection_mm", 18, "squeeze"), "shaft_bearing": ("span_mm", 160, "span"), "screw_jack": ("stroke_mm", 220, "stroke"),
          "spur_gear": ("ratio", 2, None), "pressure_vessel": ("inner_diameter_mm", 80, "inside"), "shaft_key": ("hub_length_mm", 50, "hub")}


@pytest.mark.parametrize("verb", VERBS)
def test_preview_changes_the_shape_and_makes_no_claim(made, previewer, verb):
    root, v = made(verb)
    key, x, d = CHANGE[verb]
    previewer.ask(root, verb, base(verb))
    t = time.time()
    a = previewer.ask(root, verb, {**base(verb), key: x})
    took = time.time() - t
    assert set(a) == {"parts", "joints", "dims"}, a.get("why")
    assert [p["id"] for p in a["parts"]] == [p["id"] for p in v["parts"]] and [q["id"] for q in a["dims"]] == [q["id"] for q in v["dims"]]
    if d:
        assert {q["id"]: q["value"] for q in a["dims"]}[d] == x
    assert all(p["glb"].startswith("preview/") and os.path.exists(os.path.join(root, p["glb"])) for p in a["parts"])
    assert took < 4, took                                          # 0.4 s is the aim on a quiet machine; this only catches a search creeping in


@pytest.mark.parametrize("verb", VERBS)
def test_preview_with_nothing_changed_is_the_same_part(made, previewer, verb):
    root, v = made(verb)
    a = previewer.ask(root, verb, base(verb))
    for p, q in zip(v["parts"], a["parts"]):
        assert q["volume_mm3"] == pytest.approx(p["volume_mm3"], rel=1e-3), p["id"]
        assert np.allclose(p["pose"], q["pose"], atol=1e-6) and np.allclose(p["bbox"], q["bbox"], atol=0.02)
    assert [(d["id"], d["value"]) for d in a["dims"]] == [(d["id"], d["value"]) for d in v["dims"]]


def test_clamp_preview_is_the_shape_the_run_makes(made, previewer):
    root, _ = made("clamp")
    _, v = made("clamp", opening_mm=110)
    a = previewer.ask(root, "clamp", {**base("clamp"), "opening_mm": 110})
    assert [p["volume_mm3"] for p in a["parts"]] == pytest.approx([p["volume_mm3"] for p in v["parts"]], rel=1e-6)


def test_preview_says_why_when_it_cannot(made, previewer):
    root, _ = made("clamp")
    for o in (82, 84, 86, 88, 90):          # more than are kept, whatever ran before this test
        assert previewer.ask(root, "clamp", {**base("clamp"), "opening_mm": o})["parts"]
    a = previewer.ask(root, "clamp", {**base("clamp"), "force_n": 12000, "hand_torque_nm": 0.5})
    assert a["unsupported"] and a["why"].endswith(".") and "pick_screw" not in a["why"]
    assert len(os.listdir(os.path.join(root, "preview"))) <= 4


def test_the_newest_preview_wins(made, previewer):
    root, _ = made("clamp")
    got, previewer_turn = {}, previewer.turn
    with previewer_turn:                                           # the helper is busy: three drags arrive meanwhile
        ts = []
        for i in range(3):
            n = previewer.n
            th = threading.Thread(target=lambda i=i: got.__setitem__(i, previewer.ask(root, "clamp", {**base("clamp"), "opening_mm": 90 + i})))
            th.start()
            ts.append(th)
            while previewer.n == n:
                time.sleep(0.001)
    for th in ts:
        th.join()
    assert got[0] == got[1] == {"superseded": True}
    assert got[2]["dims"][0]["value"] == 92


def test_a_dead_helper_is_replaced(made, previewer):
    root, _ = made("spring")
    previewer.warm().kill()
    previewer.proc.wait()
    assert previewer.ask(root, "spring", base("spring"))["parts"]


def test_preview_route(made):
    from http.client import HTTPConnection
    from phlasma.app import server
    root, _ = made("spring")
    s = server.Server(("127.0.0.1", 0), workers=1)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        def post(body):
            c = HTTPConnection("127.0.0.1", s.server_address[1], timeout=60)
            c.request("POST", "/api/preview", json.dumps(body), {"Content-Type": "application/json"})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        rid = os.path.basename(root)
        code, a = post({"verb": "spring", "job": {"deflection_mm": 12}, "base": rid})
        assert code == 200 and a["parts"]
        c = HTTPConnection("127.0.0.1", s.server_address[1], timeout=60)
        c.request("GET", f"/api/runs/{rid}/files/{a['parts'][0]['glb']}")
        assert c.getresponse().read(4) == b"glTF"
        assert post({"verb": "clamp", "job": {}, "base": rid})[0] == 400 and post({"verb": "spring", "job": {}, "base": "nope"})[0] == 404
    finally:
        s.close()


def test_boxdims_covers_a_part_with_no_anchors():
    p = {"bbox": [[0, 0, 0], [10, 20, 30]], "pose": assembly.at(5)}
    assert [d["value"] for d in anchors.boxdims([p])] == [10, 20, 30]
    assert view.look("no such metal")["label"]
