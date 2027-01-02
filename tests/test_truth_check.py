"""Checks every drape gets without a spec, on small made-up shapes with a known answer. The whole-garment cases are in tests/breakit/cases_garment.py."""
import numpy as np
import pytest

from phlasma.garment import truth_check as G


def sheet(n=9, size=0.4, z=1.2, tilt=0.0):
    u = np.linspace(-size / 2, size / 2, n)
    uv = np.array([[a, b] for b in u for a in u])
    X = np.c_[uv, np.full(len(uv), z)]
    c, s = np.cos(tilt), np.sin(tilt)
    X = (X - [0, 0, z]) @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]) + [0, 0, z]
    i = np.arange(n * n).reshape(n, n)
    T = np.vstack([np.c_[i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel()], np.c_[i[:-1, :-1].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()]])
    return X, uv, T


def two(dz=0.02, tilt=0.0, pairs=()):
    A, B = sheet(), sheet(n=8, z=1.2 + dz, tilt=tilt)
    n = len(A[0])
    return np.vstack([A[0], B[0]]), np.vstack([A[2], B[2] + n]), np.r_[np.zeros(n, int), np.ones(len(B[0]), int)], np.array(pairs, int).reshape(-1, 2)


def test_crossing_is_found_and_layers_are_not():
    assert G.crossings(*two()) == {}
    hit = G.crossings(*two(dz=0.0, tilt=0.6))
    assert hit[(0, 1)][0] > 3 and hit[(1, 0)][0] > 3


def test_crossing_at_a_sewn_vertex_is_left_out():
    X, T, pid, _ = two(dz=0.0, tilt=0.6)
    a, b = np.flatnonzero(pid == 0), np.flatnonzero(pid == 1)
    sew = [(i, b[np.argmin(np.linalg.norm(X[b] - X[i], axis=1))]) for i in a if abs(X[i, 0]) < 0.11]
    assert G.crossings(X, T, pid, np.array(sew)) == {}


def test_lengths_of_a_known_sheet():
    X, uv, T = sheet()
    assert G.piece_length(X, uv, T) == pytest.approx(400, abs=0.1)
    X2 = np.c_[X[:, 0], np.zeros(len(X)), 1 + X[:, 1]]
    assert G.girth(X2, T, 0.5) == pytest.approx(400, abs=0.1)


JOB = dict(patterns=[dict(name="a", points=[[0, 0, 0], [400, 0, 0], [400, 400, 0], [0, 400, 0]])], seams=[])


def test_no_spec_is_reported_not_passed_and_unknown_key_is_refused():
    X, uv, T = sheet()
    st = dict(X=X, uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    checks, unseen = G.for_drape(JOB, st, None, None, None, None)
    assert all(c["pass"] for c in checks.values())
    assert {"pieces", "seam_graph", "measurements", "collar", "settled", "worn"} <= {u["check"] for u in unseen}
    with pytest.raises(ValueError, match="sizes"):
        G.for_drape({**JOB, "spec": {"sizes": {}}}, st, None, None, None, None)


def test_moving_and_spiked_cloth_fail():
    X, uv, T = sheet()
    st = dict(X=X, uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    assert not G.for_drape(JOB, st, None, X + [0, 0, -0.05], 0.125, 10)[0]["settled"]["pass"]
    assert G.for_drape(JOB, st, None, X + [0, 0, -0.001], 0.125, 10)[0]["settled"]["pass"]
    Y = X.copy()
    Y[40, 2] += 0.12
    assert not G.for_drape(JOB, {**st, "X": Y}, None, None, None, None)[0]["stretch"]["pass"]


def test_a_clean_run_with_nothing_stated_is_not_ok(tmp_path):
    from phlasma.core.jobs import EXIT, run_verb
    verb = lambda checks, unseen: lambda job, out, log: {"checks": checks, "not_checked": [{"check": c, "why": "not stated"} for c in unseen], "must_check": list(G.MUST_STATE)}
    good, bad = {"seams_closed": {"pass": True}}, {"seams_closed": {"pass": False}}
    r = run_verb("garment", "x", verb(good, ["measurements", "fabric"]), {}, tmp_path, echo=False)
    assert r["status"] == "not_fully_checked" and r["must_state"] == ["measurements"] and EXIT[r["status"]] not in (0, None)
    assert run_verb("garment", "x", verb(good, ["fabric"]), {}, tmp_path, echo=False)["status"] == "ok"
    assert run_verb("garment", "x", verb(bad, ["measurements"]), {}, tmp_path, echo=False)["status"] == "check_failed"


def upright(flip=1, y=0.1):
    """a sheet hung in front of (y > 0) a ball-shaped body, laid as `place` lays a front"""
    X, uv, T = sheet()
    return dict(X=np.c_[flip * X[:, 0], np.full(len(X), y), 1.2 + X[:, 1]], uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))


def ball():
    V = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], float) * 0.05 + [0, 0, 1.2]
    return V, np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]])


def test_wrong_side_out_and_back_to_front_are_found():
    job = {"patterns": [{**JOB["patterns"][0], "name": "front"}], "seams": []}
    run = lambda st, **k: G.check_state(job, {"pieces": {"front": {}}, **k}, st, body=ball())
    c = run(upright())
    assert c["faces"]["status"] == c["sides"]["status"] == "pass"
    assert run(upright(-1))["faces"]["status"] == "fail"
    assert run(upright(-1), face_down=["front"])["faces"]["status"] == "pass"
    st = upright()
    st["X"] = np.vstack([st["X"], st["X"] - [0, 0.2, 0]])       # a back hung behind, both called front
    st.update(uv=np.vstack([st["uv"]] * 2), tris=np.vstack([st["tris"], st["tris"] + 81]), piece=np.repeat([0, 1], 81))
    two_ = {"patterns": [job["patterns"][0], {**job["patterns"][0], "name": "front_2"}], "seams": []}
    bad = G.check_state(two_, {"pieces": {"front": {}, "front_2": {}}}, st, body=ball())["sides"]
    assert bad["status"] == "fail" and "front_2" in bad["problems"][0] and len(bad["problems"]) == 1


def test_line_and_cut_width_measurements():
    X, uv, T = sheet()
    uv = uv + 0.2           # the drawing runs 0..400 mm
    st = dict(X=X * [1.01, 1.02, 1], uv=uv, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    m = {"edge": {"kind": "line", "lines": [["a", 1]], "mm": 408, "tol_mm": 1}, "wide": {"kind": "cut_width", "pieces": ["a"], "mm": 400, "tol_mm": 1}}
    c = G.check_state(JOB, {"measurements": m}, st)["measurements"]
    assert c["status"] == "pass", c
    m["edge"]["mm"] = 420
    assert G.check_state(JOB, {"measurements": m}, st)["measurements"]["status"] == "fail"


def test_a_job_drawn_from_the_right_side_is_judged_that_way():
    def run(st, **k):
        job = {"patterns": [{**JOB["patterns"][0], "name": "front", **k.pop("piece", {})}], "seams": [], **k}
        return G.check_state(job, {"pieces": {"front": {}}}, st, body=ball())["faces"]["status"]
    drawn = dict(view="right side of the leather, up", piece={"start": {"uv": []}})
    assert run(upright(-1), **drawn) == "pass" and run(upright(1), **drawn) == "fail"
    assert run(upright(-1), view=drawn["view"]) == "fail"       # laid by `place`: its drawing is towards the skin whatever the job says


def test_a_straight_line_over_a_piece_is_added_to_the_lines():
    X, uv, T = sheet()
    st = dict(X=X * [1.01, 1.02, 1], uv=uv + 0.2, tris=T, piece=np.zeros(len(X), int), pairs=np.zeros((0, 2), int))
    m = {"edge and diagonal": {"kind": "line", "lines": [["a", 1]], "across": [["a", 0, 2]], "mm": 408 + 400 * np.hypot(1.01, 1.02), "tol_mm": 1}}
    c = G.check_state(JOB, {"measurements": m}, st)["measurements"]
    assert c["status"] == "pass", c
