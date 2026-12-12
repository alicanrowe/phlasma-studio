"""Infer mates from a STEP assembly, so a design made in outside CAD can go through `phlasma verify`.

Rules (geometry only; nothing here reads the source CAD's own mates, which STEP does not carry):
  1. Every cylindrical face is a pin (material inside, outward normal away from the axis) or a hole (the reverse), with a world axis, radius and axial extent.
  2. A pin in a hole of another part is a pairing when the axes coincide (distance <= axis_tol_mm, angle <= axis_tol_deg), the axial extents overlap, and the
     radial gap hole_radius - pin_radius lies in [-thread_max_mm, clearance_max_mm].
        gap < -press_max_mm    -> threaded engagement (a screw drawn at its major diameter in a tap hole) or heavy interference: `fixed`
        gap <= press_max_mm    -> press or shrink fit: `fixed`
        otherwise              -> running fit: `revolute` (continuous) about the common axis
     Two or more pairings between the same two parts on different axes lock all rotation: `fixed` (a hinge has one axis).
  3. Parts that touch only on parallel, opposed, overlapping planar faces and share no cylindrical pairing are `fixed` with basis "planar contact": a bolted joint is
     assumed, because a plane contact alone cannot tell a bolt from a slide. These are listed so a person can correct them.
  4. The ground is the largest part by volume (or the one named). A tree is grown from it by breadth first search; any mate left over closes a loop and is reported, and a
     part that no mate reaches is reported as unmated and fixed to the ground so the model still builds.
`build_mech` writes the tree as a Mech whose part frames sit on their joint origins (a translation only; axes are world axes), so the mate solver, the clash check
and every other verb run on it unchanged. Limits of travel are not in STEP: revolutes are continuous, so limit checks need the limits added by hand.
"""
import math
import numpy as np

AXIS_TOL_MM, AXIS_TOL_DEG, CLEARANCE_MAX_MM, PRESS_MAX_MM, THREAD_MAX_MM = 0.05, 0.5, 0.6, 0.02, 0.5


def _cylinders(shape):
    """[(point on axis, unit axis, radius, is_hole, (t0, t1) extent along the axis)] for the cylindrical faces of a shape in world coordinates"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_REVERSED
    out = []
    for f in shape.faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        ax = cyl.Axis()
        p = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()])
        d = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
        d /= np.linalg.norm(d)
        t = [float(np.dot(np.array([v.X, v.Y, v.Z]) - p, d)) for v in f.vertices()]
        if not t:
            bb = f.bounding_box()
            pts = [np.array([x, y, z]) for x in (bb.min.X, bb.max.X) for y in (bb.min.Y, bb.max.Y) for z in (bb.min.Z, bb.max.Z)]
            t = [float(np.dot(q - p, d)) for q in pts]
        out.append((p, d, float(cyl.Radius()), f.wrapped.Orientation() == TopAbs_REVERSED, (min(t), max(t))))
    return out


def _planes(shape):
    """[(unit outward normal, offset n.x, face)] of the planar faces in world coordinates"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED
    out = []
    for f in shape.faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        n = np.array([pl.Axis().Direction().X(), pl.Axis().Direction().Y(), pl.Axis().Direction().Z()])
        if f.wrapped.Orientation() == TopAbs_REVERSED:
            n = -n
        p = np.array([pl.Location().X(), pl.Location().Y(), pl.Location().Z()])
        bb = f.bounding_box()
        out.append((n / np.linalg.norm(n), float(np.dot(n, p)), (np.array([bb.min.X, bb.min.Y, bb.min.Z]), np.array([bb.max.X, bb.max.Y, bb.max.Z]))))
    return out


def _line_gap(p1, d1, p2, d2):
    """distance between two parallel-ish axes, measured from p2 to line 1"""
    w = p2 - p1
    return float(np.linalg.norm(w - np.dot(w, d1) * d1))


def infer(parts, ground=None, overrides=None, axis_tol_mm=AXIS_TOL_MM, axis_tol_deg=AXIS_TOL_DEG, clearance_max_mm=CLEARANCE_MAX_MM, press_max_mm=PRESS_MAX_MM, thread_max_mm=THREAD_MAX_MM, plane_tol_mm=0.02):
    """parts: [{"name", "shape" (build123d, world coordinates)}]. Returns {"ground", "mates", "tree", "loops", "unmated"}"""
    names = [p["name"] for p in parts]
    cyl = {p["name"]: _cylinders(p["shape"]) for p in parts}
    pl = {p["name"]: _planes(p["shape"]) for p in parts}
    from .nx import _shape_props
    vol = {p["name"]: float(_shape_props(p["shape"])["volume_mm3"]) for p in parts}
    pairs = {}
    cosmax = math.cos(math.radians(axis_tol_deg))
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            for (pa, da, ra, ha, ta) in cyl[a]:
                for (pb, db, rb, hb, tb) in cyl[b]:
                    if ha == hb or abs(np.dot(da, db)) < cosmax:
                        continue
                    if _line_gap(pa, da, pb, db) > axis_tol_mm:
                        continue
                    d = da
                    sb = (float(np.dot(pb - pa, d)) + tb[0], float(np.dot(pb - pa, d)) + tb[1]) if np.dot(da, db) > 0 else (float(np.dot(pb - pa, d)) - tb[1], float(np.dot(pb - pa, d)) - tb[0])
                    if min(ta[1], sb[1]) - max(ta[0], sb[0]) <= 0:
                        continue
                    hole_r, pin_r = (ra, rb) if ha else (rb, ra)
                    gap = hole_r - pin_r
                    if gap < -thread_max_mm or gap > clearance_max_mm:
                        continue
                    pairs.setdefault((a, b), []).append({"axis": d.tolist(), "point": pa.tolist(), "hole_radius_mm": hole_r, "pin_radius_mm": pin_r, "gap_mm": round(gap, 4),
                                                         "hole_in": a if ha else b})
    mates = []
    for (a, b), ps in pairs.items():
        axes = []
        for q in ps:                              # distinct axes
            if not any(abs(np.dot(q["axis"], r["axis"])) > cosmax and _line_gap(np.array(q["point"]), np.array(q["axis"]), np.array(r["point"]), np.array(r["axis"])) <= axis_tol_mm for r in axes):
                axes.append(q)
        q = min(ps, key=lambda r: r["gap_mm"])
        if len(axes) >= 2:
            kind, why = "fixed", f"{len(axes)} pin and hole pairs on different axes lock all rotation"
        elif q["gap_mm"] < -press_max_mm:
            kind, why = "fixed", f"threaded engagement or heavy interference (pin {-q['gap_mm']:.3f} mm larger in radius than its hole: a screw modelled at its major diameter in a tap hole)"
        elif q["gap_mm"] <= press_max_mm:
            kind, why = "fixed", f"press fit (radial gap {q['gap_mm']} mm)"
        else:
            kind, why = "revolute", f"pin in hole, radial clearance {q['gap_mm']} mm"
        mates.append({"a": a, "b": b, "kind": kind, "basis": why, "axis": q["axis"], "point": q["point"], "pairs": len(ps), "gap_mm": q["gap_mm"]})
    for m in mates:      # a pin that is also locked into another part on the same axis may be a clamped fastener, not a hinge pin: geometry cannot tell the two apart
        m["ambiguous"] = False
    for m in mates:
        if m["kind"] != "revolute":
            continue
        for o in mates:
            if o is not m and o["kind"] == "fixed" and (o["a"] in (m["a"], m["b"]) or o["b"] in (m["a"], m["b"])) and o["basis"].startswith(("threaded", "press")):
                if abs(np.dot(o["axis"], m["axis"])) > cosmax and _line_gap(np.array(o["point"]), np.array(o["axis"]), np.array(m["point"]), np.array(m["axis"])) <= axis_tol_mm:
                    m["ambiguous"] = True
    for k, v in (overrides or {}).items():       # "partA|partB": "fixed" or "revolute" after a person has looked
        a, b = k.split("|")
        for m in mates:
            if {m["a"], m["b"]} == {a, b}:
                m["kind"], m["ambiguous"], m["basis"] = v, False, f"set by hand (was: {m['basis']})"
    have = {frozenset((m["a"], m["b"])) for m in mates}
    for i, a in enumerate(names):                 # planar contact between parts that have no pin/hole mate
        for b in names[i + 1:]:
            if frozenset((a, b)) in have:
                continue
            hit = None
            for (na, oa, ba) in pl[a]:
                for (nb, ob, bb) in pl[b]:
                    if np.dot(na, nb) < -0.9999 and abs(oa + ob) <= plane_tol_mm:
                        lo, hi = np.maximum(ba[0], bb[0]), np.minimum(ba[1], bb[1])
                        ext = hi - lo
                        if np.sum(ext > 1e-6) >= 2 and np.all(ext > -plane_tol_mm):
                            hit = (na, lo, hi)
                            break
                if hit:
                    break
            if hit:
                mates.append({"a": a, "b": b, "kind": "fixed", "basis": "planar contact (a bolted joint is assumed; a slide would look the same)", "axis": hit[0].tolist(),
                              "point": ((hit[1] + hit[2]) / 2).tolist(), "pairs": 0, "gap_mm": 0.0})
    g = ground or max(vol, key=vol.get)
    adj = {n: [] for n in names}
    for i, m in enumerate(mates):
        adj[m["a"]].append((m["b"], i))
        adj[m["b"]].append((m["a"], i))
    seen, order, used = {g}, [g], set()
    tree = []
    q = [g]
    while q:
        u = q.pop(0)
        for v, i in sorted(adj[u]):
            if v in seen:
                continue
            seen.add(v)
            used.add(i)
            tree.append({"parent": u, "child": v, "mate": i})
            q.append(v)
    loops = [mates[i] for i in range(len(mates)) if i not in used]
    unmated = [n for n in names if n not in seen]
    return {"ground": g, "mates": mates, "tree": tree, "loops": [{"a": m["a"], "b": m["b"], "kind": m["kind"], "basis": m["basis"]} for m in loops], "unmated": unmated,
            "volumes_mm3": vol}


def build_mech(parts, inferred, name="step_assembly"):
    """a Mech from the inferred tree. Each part's frame sits on its joint's origin (translation only), so the shape is moved back by that origin."""
    from build123d import Location
    from .mech import Mech, T
    m = Mech(name)
    shape = {p["name"]: p["shape"] for p in parts}
    org = {inferred["ground"]: np.zeros(3)}
    jt = {t["child"]: t for t in inferred["tree"]}
    for t in inferred["tree"]:                    # origin of a child frame: a point on the mate axis nearest the parent's frame origin, else the mate point
        mt = inferred["mates"][t["mate"]]
        p = np.array(mt["point"])
        if mt["kind"] == "revolute":
            d = np.array(mt["axis"])
            o = org[t["parent"]]
            p = p + np.dot(o - p, d) * d             # the point of the axis that is closest to the parent frame origin
        org[t["child"]] = p
    m.add(inferred["ground"], shape=shape[inferred["ground"]])
    todo = [t for t in inferred["tree"]]
    placed = {inferred["ground"]}
    for t in todo:                                # the tree list is in breadth-first order, so a parent is always placed first
        c = t["child"]
        o = org[c]
        m.add(c, shape=shape[c].moved(Location((-o[0], -o[1], -o[2]))))
        mt = inferred["mates"][t["mate"]]
        rel = o - org[t["parent"]]
        if mt["kind"] == "revolute":
            m.joint(f"{t['parent']}_{c}", "continuous", t["parent"], c, origin=T(*rel), axis=tuple(mt["axis"]))
        else:
            m.fixed(f"{t['parent']}_{c}", t["parent"], c, origin=T(*rel))
        placed.add(c)
    for n in inferred["unmated"]:
        o = np.zeros(3)
        m.add(n, shape=shape[n])
        m.fixed(f"{inferred['ground']}_{n}", inferred["ground"], n)
    return m


def load_parts(path):
    from . import nx
    a = nx.read_assembly(path)
    return [{"name": p["name"], "shape": p["shape"].moved(nx._loc_from(p["M"]))} for p in a["parts"]]


def mech_from_step(path, ground=None, name=None, **tol):
    """STEP file -> (Mech, inferred). Duplicate part names get a numeric suffix."""
    import os
    parts = load_parts(path)
    seen = {}
    for p in parts:
        n = p["name"]
        seen[n] = seen.get(n, 0) + 1
        if seen[n] > 1:
            p["name"] = f"{n}_{seen[n]}"
    inf = infer(parts, ground=ground, **tol)
    return build_mech(parts, inf, name or os.path.splitext(os.path.basename(path))[0]), inf


def report_text(inf):
    L = [f"Ground: {inf['ground']} (largest part unless named).", "", "Mates inferred from geometry:"]
    for m in inf["mates"]:
        L.append(f"- {m['a']} / {m['b']}: {m['kind']}{' (AMBIGUOUS: the same pin is locked into another part, so this may be a clamped fastener, not a hinge)' if m.get('ambiguous') else ''}; {m['basis']}")
    if inf["loops"]:
        L += ["", "Extra mates that close a loop (not used in the tree):"] + [f"- {m['a']} / {m['b']}: {m['kind']}; {m['basis']}" for m in inf["loops"]]
    if inf["unmated"]:
        L += ["", "No mate found, fixed to the ground so the model builds (please check): " + ", ".join(inf["unmated"])]
    return "\n".join(L)


def infer_verb(job, out, log, **opts):
    """verb step_mates: {"step": file.step, "ground": optional part name} -> inferred_mates.json and inferred_mates.txt (and the tree as a mech summary)"""
    import json
    import os
    from ..core.jobs import BadJob
    sp = job.get("step")
    if not sp:
        raise BadJob("step_mates: needs 'step'")
    sp = sp if os.path.isabs(sp) else os.path.join(job.get("_dir", "."), sp)
    if not os.path.exists(sp):
        raise BadJob(f"step_mates: no such file {sp}")
    mech, inf = mech_from_step(sp, ground=job.get("ground"), **job.get("infer", {}))
    os.makedirs(out, exist_ok=True)
    json.dump(inf, open(os.path.join(out, "inferred_mates.json"), "w"), indent=1, default=float)
    open(os.path.join(out, "inferred_mates.txt"), "w").write(report_text(inf))
    return {"outputs": {"mates": os.path.join(out, "inferred_mates.json"), "text": os.path.join(out, "inferred_mates.txt")},
            "checks": {"every_part_mated": {"pass": not inf["unmated"], "unmated": inf["unmated"]}},
            "metrics": {"parts": len(mech.parts), "mates": len(inf["mates"]), "revolute": sum(m["kind"] == "revolute" for m in inf["mates"]), "loops": len(inf["loops"])}}
