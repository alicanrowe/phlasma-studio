"""The hardware drawn around each part: closed meshes at the maker's sizes, nothing inside anything else anywhere in its travel, and every check placed on the part it is about."""
import itertools
import json
import math
import os

import numpy as np
import pytest

pytest.importorskip("build123d")
trimesh = pytest.importorskip("trimesh")
from phlasma.app import anchors, assembly, catalog, checks as CK, hardware as H, parse, view  # noqa: E402

CAT = catalog.CATALOG


def solid(m):
    t = trimesh.Trimesh(m[0], m[1], process=False)
    t.merge_vertices(merge_norm=True)
    return t


@pytest.mark.parametrize("name, m", [("iso thread", H.thread(6, 1, 30)), ("four-start thread", H.thread(8, 2, 60, "trap", 4)), ("hex head", H.head(6)), ("nut", H.nut(6)), ("washer", H.washer(8)), ("rail", H.rail("MGN12H", 200)[0]), ("block", H.block("MGN9H")[0]),
                                     ("bearing", H.bearing(17, 35, 10)), ("half a tube", H.pipe(30, 32, -5, 5, a0=0, a1=math.pi)), ("retaining ring", H.snap_ring(35, 37, 1.5)), ("keyed shaft", assembly.keyed_bar(6, {"b": 4, "h": 4, "L": 8, "t2": 1.8}, 30, 12)), ("shaft with a closed seat", assembly.keyed_bar(6, {"b": 4, "h": 4, "L": 8, "t2": 1.8}, 30, 12, 20))])
def test_meshes_are_closed_and_face_outwards(name, m):
    V, F, N = m
    assert solid(m).is_watertight and H.volume(m) > 0 and np.isfinite(N).all()
    assert np.einsum("ij,ij->i", np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), N[F[:, 0]]).min() > -1e-9


def test_threads_have_the_standard_depth_and_climb_one_lead_per_turn():
    V, _, _ = H.thread(6, 1, 20)
    r = np.hypot(V[:, 0], V[:, 1])
    mid = (V[:, 2] > 3) & (V[:, 2] < 17)
    assert r[mid].max() == pytest.approx(3.0) and r[mid].min() == pytest.approx(3.0 - 0.5413, abs=1e-3)
    V, _, _ = H.thread(8, 2, 60, "trap", 4)
    a, r = np.arctan2(V[:, 1], V[:, 0]), np.hypot(V[:, 0], V[:, 1])

    def crest(t):
        k = (np.abs(a - t) < 1e-6) & (r > 3.99) & (V[:, 2] > 10) & (V[:, 2] < 50)
        return np.unique(np.round(V[k, 2], 4))[0] % 2
    assert (crest(math.pi / 2) - crest(0)) % 2 == pytest.approx(0, abs=1e-3)          # a quarter turn of an 8 mm lead is one whole 2 mm pitch


def test_blocks_and_rails_have_the_catalogue_sizes():
    b = np.array([np.ptp(np.concatenate([m[0] for m in H.block("MGN12H")]), axis=0), np.ptp(H.block("MGN12H")[0][0], axis=0)])
    assert b[0][0] == pytest.approx(45.4) and b[1].tolist() == pytest.approx([32.4, 27, 10])
    assert np.ptp(H.rail("MGN12H", 200)[0][0], axis=0).tolist() == pytest.approx([200, 12, 8])


# ---- whole assemblies, made from numbers alone (the preview's way), so that no run is needed
JOB = {"stage": {"x_travel_mm": 200, "y_travel_mm": 150, "payload_kg": 2}, "clamp": {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5}, "spur_gear": {}, "pressure_vessel": {"length_mm": 150, "inner_diameter_mm": 60}, "screw_jack": {"stroke_mm": 150}, "shaft_bearing": {"span_mm": 120}, "shaft_key": {"shaft_diameter_mm": 25, "hub_length_mm": 40}}
SUM = {"stage": {"chosen": {"x": {"motor": "17HS19-2004S1", "lead_mm": 8.0}, "y": {"motor": "23HS30-2804S", "lead_mm": 2.0}}, "rail_blocks": {"x": "MGN9C", "y": "MGN15H"}},
       "spur_gear": {"module_mm": 1.0, "pinion_teeth": 20, "gear_teeth": 60, "face_width_mm": 15, "centre_distance_mm": 40}, "pressure_vessel": {"outer_radius_mm": 32, "wall_mm": 2, "cap_thickness_mm": 4, "bolt_circle_radius_mm": 41, "bolts": 6},
       "screw_jack": {"geometry": {"d": 10, "P": 2}, "screw": "Tr10x2", "motor": "23HS30-2804S"}, "shaft_bearing": {"bearing": "6003", "bearing_data": {"d": 17, "D": 35, "B": 10}, "shaft_diameter_mm": 17, "reactions_n": [400, 400]},
       "shaft_key": {"key_width_mm": 8, "key_height_mm": 7, "key_length_mm": 20}}


def summary(verb):
    """the sizes above, with what the generator works out from them"""
    s, job = dict(SUM.get(verb, {})), JOB.get(verb, {})
    if verb == "shaft_bearing":
        from phlasma.cad.shaft_bearing import housing_size
        s["housing"] = housing_size(s["bearing_data"], job["span_mm"], s["shaft_diameter_mm"])
    if verb == "pressure_vessel":
        from phlasma.cad.pressure_vessel import gland
        s.update(flange_thickness_mm=8.0, flange_root_mm=2.0, cap_radius_mm=50.0, bolt_hole_mm=6.6, seal=gland(30, 41 - 3.3))
    if verb == "spur_gear":
        from phlasma.cad.spur_gear import wheels
        s["wheels"] = wheels(job, 1.0, 20, 60, 15, 5)
    return s


def whole(verb):
    if verb == "clamp":
        from phlasma.cad import clamp as C
        job = JOB[verb]
        screw = C.pick_screw(2000, 5)
        return assembly.from_design(C.build_jobs(job, screw)[0], {"a": 30.5, "t": 16}, None, verb, job, {"screw": screw})
    if verb == "stage":
        from phlasma.cad import stage as S
        design, cuts = S.undrilled(JOB[verb], SUM[verb]["rail_blocks"], {a: c["motor"] for a, c in SUM[verb]["chosen"].items()})
        return assembly.from_design(design, None, None, verb, JOB[verb], {**SUM[verb], "drill": cuts})
    return (*assembly.PLACED[verb](JOB[verb], summary(verb), {}, assembly.Files()), {})


def moved(parts, joints, k):
    """each part's pose with every free joint at the fraction k of its travel, moved as the window moves it"""
    J, by = {j["id"]: j for j in joints}, {j["child"]: j for j in joints}

    def val(j):
        if "ratio_of" in j:
            q = J[j["ratio_of"]["joint"]]
            return j["value"] + (val(q) - q["value"]) * j["ratio_of"]["ratio"]
        return j["min"] + k * (j["max"] - j["min"]) if k is not None else j["value"]

    def motion(i):
        j = by.get(i)
        if not j:
            return np.eye(4)
        d, a = val(j) - j["value"], np.array(j["axis"])
        M = trimesh.transformations.translation_matrix(a * d) if j["kind"] == "prismatic" else trimesh.transformations.rotation_matrix(math.radians(d), a, j["origin"])
        return motion(j["parent"]) @ M if j["parent"] else M
    return {p["id"]: motion(p["id"]) @ np.array(p["pose"]).reshape(4, 4) for p in parts}


def test_the_jacks_top_support_stands_on_something():
    parts = {p["id"]: p for p in whole("screw_jack")[0]}
    f = parts["guide_frame"]
    assert f["context"] and "not designed here" in f["name"] and "isn't designed here" in assembly.notes("screw_jack", {}, None)


@pytest.mark.parametrize("verb", ["clamp", "stage", "spur_gear", "pressure_vessel", "screw_jack", "shaft_bearing", "shaft_key"])
def test_nothing_sits_inside_anything_else(verb):
    parts, joints, _ = whole(verb)
    rng = np.random.default_rng(0)
    M = {}
    for p in parts:
        s = p["solid"]
        if not isinstance(s, tuple):
            v, f = s.tessellate(0.05, 0.15)
            s = np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f), None
        M[p["id"]] = trimesh.Trimesh(s[0], s[1], process=False)
        M[p["id"]].merge_vertices(merge_norm=True)
    free = {frozenset(x[:2]) for x in assembly.OVERLAPS.get(verb, [])}
    if verb == "stage":                                             # forty parts: the shared volume of every pair, not points
        import manifold3d as m3
        body = {i: m3.Manifold(m3.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32))) for i, m in M.items()}
        assert all(b.status() == m3.Error.NoError and b.volume() > 0 for b in body.values())
        for k in (None, 0.0, 0.5, 1.0):
            T = moved(parts, joints, k)
            B = {i: b.transform(T[i][:3]) for i, b in body.items()}
            assert [(a, b) for a, b in itertools.combinations(B, 2) if frozenset((a, b)) not in free and (B[a] ^ B[b]).volume() > 0.05] == [], k
        return
    skins = {}
    for i, m in M.items():                                          # points just under each part's own skin
        q, f = trimesh.sample.sample_surface(m, 1500, seed=int(rng.integers(1 << 30)))
        skins[i] = q - 0.12 * m.face_normals[f]
    for k in (None, 0.0, 1.0) if joints else (None,):
        T = moved(parts, joints, k)
        for a in M:
            w = trimesh.transform_points(skins[a], T[a])
            for b in M:
                if a == b or frozenset((a, b)) in free or not M[b].is_watertight or {a, b} == {"pinion", "gear"}:      # the two gears have their own test
                    continue
                q = trimesh.transform_points(w, np.linalg.inv(T[b]))
                q = q[((q > M[b].bounds[0]) & (q < M[b].bounds[1])).all(1)]
                if len(q):
                    bad = int(M[b].contains(q).sum())                 # a point beside a sharp edge can slip across it; a real overlap is many points
                    assert bad <= 6, f"{a} is inside {b} at {k}: {bad} of {len(w)} points"


def test_the_clamp_pad_slides_while_the_screw_turns_at_its_pitch():
    parts, joints, n = whole("clamp")
    tip = np.array([0, 0, 0, 1.0])
    home, shut = moved(parts, joints, None), moved(parts, joints, 0.0)
    drop = (home["screw"] @ tip - shut["screw"] @ tip)[1]
    assert n["start"] <= 0 and drop == pytest.approx(n["O"] + n["start"]) and (home["pad"] @ tip)[1] == pytest.approx(n["a"] + n["O"] + n["start"]) and (home["pad"] @ tip - shut["pad"] @ tip)[1] == pytest.approx(drop)
    turn = next(j for j in joints if j["id"] == "screw_turn")
    assert turn["ratio_of"]["ratio"] == pytest.approx(288.0)        # M8: 1.25 mm a turn, right-handed: in as it turns clockwise seen from the handle
    assert turn["axis"][1] == pytest.approx(1)


@pytest.mark.parametrize("verb", ["clamp", "stage", *assembly.PLACED])
def test_every_check_has_a_place_on_a_real_part(verb):
    if verb == "spring":
        parts, n, job, s = [{"id": "spring"}], {}, {"max_od_mm": 20}, {"wire_mm": 1.2, "mean_diameter_mm": 10.2, "free_length_mm": 28}
    else:
        parts, _, n = whole(verb)
        job, s = JOB.get(verb, {}), {**summary(verb), **({"pitch_diameters_mm": [20, 60]} if verb == "spur_gear" else {})}
    where = anchors.places(verb, job, s, n, parts)
    names = {name for _, name, _, _ in CK.ROWS[verb] if "{" not in name}
    assert names <= set(where), names - set(where)
    assert {w["part"] for w in where.values()} <= {p["id"] for p in parts}
    assert all(np.isfinite(w["at"]).all() for w in where.values())


def test_the_clamps_throat_is_measured_inside_its_mouth():
    parts, _, n = whole("clamp")
    dims, _ = anchors.clamp(JOB.get("clamp", {}), summary("clamp"), n, parts)[:2]
    d = next(d for d in dims if d["id"] == "throat")
    line = [d[e][1] + d["off"][1] for e in "ab"]
    assert d["mouth"] and all(n["a"] < y < n["a"] + n["O"] for y in line)          # the line stands between the jaws, so it takes no room under the clamp


def test_what_is_only_drawn_says_so(tmp_path):
    parts, joints, _ = whole("clamp")
    P, _ = view.write_parts(parts, joints, str(tmp_path))
    P = {p["id"]: p for p in P}
    assert P["handle_balls"]["shown"] == "context" and not any("shown" in P[k] for k in ("frame", "screw", "pad", "handle_hub", "handle_bar"))          # what is made has a file; only the bought knobs don't
    assert "aren't checked" in assembly.notes("clamp", {}, {})
    assert sum(os.path.getsize(tmp_path / p["glb"]) for p in P.values()) < 3e6
    assert P["screw"]["thread"]["pitch"] == 1.25 and P["screw"]["volume_mm3"] == pytest.approx(math.pi * 16 * P["screw"]["thread"]["length"], rel=0.015)          # the groove for the pad takes 1 %
    json.dumps(P)


def test_a_gears_key_runs_its_width_and_keeps_the_margin_asked_for():
    """an 8 mm key sat in a 19 mm gear and was held to twice the load where the sentence said three times"""
    from phlasma.cad import spur_gear as SG
    w = SG.wheel("gear", 1.5, 84, 19.0, 15.0, 276.0, 3.0)
    k = w["key"]
    assert w["kind"] == "bore" and k["factor"] == 3.0 and k["L"] == 18 and k["crush"] == pytest.approx(4000 * 15 / (w["shaft_mm"] * k["h"] * 18)) and k["crush"] <= k["allow"]


def test_a_turned_bar_is_bigger_than_the_finished_wheel():
    from build123d import Cylinder
    from phlasma.cad import deliver as DL
    asked, turned = (DL.stock(Cylinder(22.5, 19), "1018_cold_drawn", turned=t)["say"] for t in (False, True))
    assert asked.startswith("45 mm across") and turned.startswith("50 mm across")


@pytest.mark.parametrize("m, a, b, F, T", [(1.5, 28, 84, 19, 5), (2, 20, 60, 20, 20)])
def test_the_large_gear_is_drawn_and_weighed_as_it_is_cut(m, a, b, F, T):
    """the web, the hub and the broken tooth tips are in the STEP file, so the picture and the weight have them too"""
    from phlasma.cad import gear_profile as GP, spur_gear as SG
    w = SG.wheels({}, m, a, b, F, T)["gear"]
    web = w["web"]
    assert web and web["shear"] <= web["allow"] and web["thick"] + 2 * web["depth"] == pytest.approx(F) and web["r_out"] < m * (b - 2.5) / 2
    mesh, said = assembly.toothed(GP.cut_outline(m, b), F, w)
    s = SG.wheel_solid(w, m, F)
    assert s.is_valid and len(s.solids()) == 1
    assert solid(mesh).is_watertight and H.volume(mesh) == pytest.approx(said, rel=0.005) and said == pytest.approx(s.volume, rel=0.005)
    old = {k: v for k, v in w.items() if k not in ("web", "tip")}          # a run saved before gears had a web still opens, solid
    assert assembly.toothed(GP.cut_outline(m, b), F, old)[1] > said


def test_a_small_gear_keeps_its_full_thickness():
    from phlasma.cad import spur_gear as SG
    assert all(w["web"] is None for w in SG.wheels({}, 1.0, 18, 20, 10, 0.5).values())
