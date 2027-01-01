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
import json
import math
import numpy as np

AXIS_TOL_MM, AXIS_TOL_DEG, CLEARANCE_MAX_MM, PRESS_MAX_MM, THREAD_MAX_MM = 0.05, 0.5, 0.6, 0.02, 0.5


def _cylinders(shape, area=False):
    """[(point on axis, unit axis, radius, is_hole, (t0, t1) extent along the axis)] for the cylindrical faces of a shape in world coordinates.
    area: one more entry with the area of that face (rounded corners are left out, so the list is shorter than the shape's cylindrical faces)"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_REVERSED
    out, ar = [], []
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
        x = cyl.XAxis().Direction()
        out.append((p, d, float(cyl.Radius()), f.wrapped.Orientation() == TopAbs_REVERSED, (min(t), max(t)),
                    (np.array([x.X(), x.Y(), x.Z()]), float(s.FirstUParameter()), float(s.LastUParameter()), 1.0 if cyl.Direct() else -1.0)))
        ar.append(f.area if area else None)
    return [c[:5] + ((a,) if area else ()) for c, a in zip(out, ar) if _wrap_deg(c, out) >= 170.0]


def _wrap_deg(c, cyls):
    """how far round its axis the surface of cylinder `c` goes, taking all faces of the part on the same cylinder together (many CAD systems write a
    bore as two halves). A pin or a hole goes at least half way round; a rounded corner goes a quarter and holds nothing."""
    p, d, r, hole = c[:4]
    u = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    w = np.cross(d, u)
    bins = np.zeros(72, bool)
    for q, e, r2, h2, _, (x, u0, u1, hand) in cyls:
        if h2 != hole or abs(r2 - r) > 1e-4 or abs(np.dot(e, d)) < 1 - 1e-6 or _line_gap(p, d, q, e) > 1e-3:
            continue
        y = np.cross(e, x) * hand
        for a in np.linspace(u0, u1, max(2, int((u1 - u0) / math.radians(2)) + 1))[:-1] + math.radians(0.5):
            v = math.cos(a) * x + math.sin(a) * y
            bins[int(math.degrees(math.atan2(np.dot(v, w), np.dot(v, u))) % 360 // 5) % 72] = True
    return 5.0 * bins.sum()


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
        out.append((n / np.linalg.norm(n), float(np.dot(n, p)), _Box((np.array([bb.min.X, bb.min.Y, bb.min.Z]), np.array([bb.max.X, bb.max.Y, bb.max.Z])), f.wrapped)))
    return out


class _Box(tuple):
    """(low corner, high corner) of a face, carrying the face itself"""
    def __new__(cls, lohi, face):
        b = super().__new__(cls, lohi)
        b.face = face
        return b


def _common_area(a, b, shift):
    """area two planar faces really share, after moving face b by `shift` into a's plane (their boxes can overlap where the faces do not)"""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*[float(x) for x in shift]))
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(BRepAlgoAPI_Common(a, b.Moved(TopLoc_Location(t))).Shape(), g)
    return g.Mass()


def _line_gap(p1, d1, p2, d2):
    """distance between two parallel-ish axes, measured from p2 to line 1"""
    w = p2 - p1
    return float(np.linalg.norm(w - np.dot(w, d1) * d1))


import re
_ACTUATOR = re.compile(r"servo|motor|stepper|actuator|gearbox|reducer|sts\d|dynamixel|mg9|sg90|nema", re.I)
_FASTENER = re.compile(r"screw|bolt|nut\b|washer|rivet|din ?\d|iso ?\d|standoff|spacer|nail|circlip|retaining", re.I)
_NOT_ACTUATOR = re.compile(r"holder|bracket|mount|cover|cap\b|plate|spacer|clamp|frame|board", re.I)
_PIVOT = re.compile(r"hinge|pivot|axle|trunnion|pin\b", re.I)


def name_class(name):
    """Coarse class of a part from its name: fastener, actuator (servo/motor), pivot (hinge/axle/pin) or None. A hint only: it never overrides geometry that says a pin is a fastener."""
    n = name
    if _FASTENER.search(n):
        return "fastener"
    if _ACTUATOR.search(n) and not _NOT_ACTUATOR.search(n):
        return "actuator"
    if _PIVOT.search(n):
        return "pivot"
    return None


def servo_groups(mates, labels=None):
    """Group actuator-named parts that are mated to each other into one servo each (a servo is often exported as 3 to 5 loose pieces), and list what else touches each
    group. Returns [{"parts", "attached_to"}]. A group is evidence of how many actuators there are; which attachment is the rotating output is NOT decided here."""
    lab = lambda n: (labels or {}).get(n, n)
    act = {n for m in mates for n in (m["a"], m["b"]) if name_class(lab(n)) == "actuator"}
    par = {n: n for n in act}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for m in mates:
        if m["a"] in act and m["b"] in act:
            par[find(m["a"])] = find(m["b"])
    groups = {}
    for n in act:
        groups.setdefault(find(n), []).append(n)
    out = []
    for g in groups.values():
        gs = set(g)
        ext = sorted({(m["a"] if m["b"] in gs else m["b"]) for m in mates if (m["a"] in gs) != (m["b"] in gs)
                      and name_class(lab(m["a"] if m["b"] in gs else m["b"])) not in ("fastener", "actuator")})
        out.append({"parts": sorted(g), "attached_to": ext})
    return sorted(out, key=lambda x: x["parts"][0])


def apply_hints(mates, motion_hints=None, labels=None):
    """Second pass using names and stated motion. (1) a planar-contact mate between an actuator-named part (servo, motor) and a part that is not an actuator or a fastener is flagged `candidate_revolute` with the contact normal as the axis: a servo output turns about the normal of the face its horn sits on. It is a candidate, not an assertion. (2) `motion_hints` [{"a": substring, "b": substring, "kind": "revolute"|"prismatic"|"fixed", "axis": [x,y,z] optional}] set the mate between the first parts whose names contain a and b; this is the person saying what moves, recorded as such."""
    for m in mates:
        la, lb = (labels or {}).get(m["a"], m["a"]), (labels or {}).get(m["b"], m["b"])
        ca, cb = name_class(la), name_class(lb)
        if m["kind"] == "fixed" and m["basis"].startswith("planar contact") and {ca, cb} & {"actuator"} and not ({ca, cb} & {"fastener"}) and ca != cb:
            m["candidate_revolute"], m["hint"] = True, "actuator named: " + (la if ca == "actuator" else lb)
            m["basis"] += " [one part is named as an actuator, so the face it sits on may be a rotating output]"
    for h in motion_hints or []:
        for m in mates:
            la, lb = (labels or {}).get(m["a"], m["a"]), (labels or {}).get(m["b"], m["b"])
            ok = (h["a"] in la and h["b"] in lb) or (h["a"] in lb and h["b"] in la)
            if ok:
                m["kind"], m["hint"] = h["kind"], "stated: " + json.dumps(h)
                if h.get("axis"):
                    m["axis"] = list(h["axis"])
                if h.get("limits"):
                    m["limits"] = list(h["limits"])
                m["ambiguous"] = False
                m["basis"] = f"set by motion hint {h['kind']} (was: {m['basis']})"
    return mates


def infer(parts, ground=None, overrides=None, axis_tol_mm=AXIS_TOL_MM, axis_tol_deg=AXIS_TOL_DEG, clearance_max_mm=CLEARANCE_MAX_MM, press_max_mm=PRESS_MAX_MM, thread_max_mm=THREAD_MAX_MM, plane_tol_mm=0.02, motion_hints=None):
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
    pinpart = {}      # which part owns the pin of a pairing, so cues can look at that part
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
        mates.append({"a": a, "b": b, "kind": kind, "basis": why, "axis": q["axis"], "point": q["point"], "pairs": len(ps), "gap_mm": q["gap_mm"],
                      "pin_part": b if q["hole_in"] == a else a, "hole_part": q["hole_in"]})
    cosx = cosmax
    seat_tol = 0.1
    vol_round = {n: round(vol[n] / max(vol[n], 1e-9), 2) for n in names}
    for m in mates:
        m["ambiguous"], m["cues"] = False, []
    rev0 = [x for x in mates if x["kind"] == "revolute"]       # snapshot: deciding one must not change the count for the next
    for m in rev0:
        pin, hole, ax, pt = m["pin_part"], m["hole_part"], np.array(m["axis"]), np.array(m["point"])
        cues = []
        # 1. a head or flange of the pin part seated on a face of the hole part, normal along the axis (a clamped fastener, not a free pin)
        for (na, oa, ba) in pl[pin]:
            if abs(abs(np.dot(na, ax)) - 1.0) > 1e-3:
                continue
            for (nb, ob, bb) in pl[hole]:
                if np.dot(na, nb) < -0.9999 and abs(oa + ob) <= seat_tol:
                    ext = np.minimum(ba[1], bb[1]) - np.maximum(ba[0], bb[0])
                    if np.sum(ext > 1e-6) >= 2:
                        cues.append("head seated on the other part")
                        break
            if cues:
                break
        # 2. the same pin is locked into another part on its axis (thread or press), so the far end is held
        for o in mates:
            if o is not m and o["kind"] == "fixed" and o["basis"].startswith(("threaded", "press")) and pin in (o["a"], o["b"]):
                if abs(np.dot(o["axis"], ax)) > cosx and _line_gap(np.array(o["point"]), np.array(o["axis"]), pt, ax) <= axis_tol_mm:
                    cues.append("locked into another part on the same axis")
                    break
        # 3. a pattern: three or more identical pin parts (same volume to 1 %) with the same pin radius in clearance holes
        same = [x for x in rev0 if x["hole_part"] == hole and abs(vol[x["pin_part"]] - vol[pin]) <= 0.01 * vol[pin]]
        if len(same) >= 3:      # decisive on its own: hinge pins sit in different leaves, a bolt pattern goes through one plate
            cues += [f"one of {len(same)} identical pins through the same part (a fastener pattern)"] * 2
        m["cues"] = cues
    shaft_pairs = set()
    # decide: a pin is a hinge pin only if two different parts ride on it and nothing says it is a fastener; one part alone gives nothing to rotate against
    byparts = {}
    for m in rev0:
        byparts.setdefault(m["pin_part"], set()).add(m["hole_part"])
    for m in rev0:
        if m["cues"]:
            m["kind"], m["basis"] = "fixed", "fastener, not a hinge pin (" + "; ".join(dict.fromkeys(m["cues"])) + "); was: " + m["basis"]
            if set(m["cues"]) == {"locked into another part on the same axis"}:     # no head, no pattern: a screw, or a rod another part slides or turns on (held-out E0-ARM guide rods)
                m["candidate_revolute"] = True
                m["basis"] += " [only cue: the far end is held; with no head this may be a rod the part slides or turns on, so it is listed as a candidate]"
        elif len(byparts[m["pin_part"]]) < 2:
            m["kind"], m["candidate_revolute"] = "fixed", True
            m["basis"] = "clearance fit pin in one part only: nothing else rides on it, so it is not shown to be a hinge (set it revolute with mate_overrides if it is); was: " + m["basis"]
    for pin, holes in byparts.items():                       # a shaft through two or more parts: the largest holds it, the others turn on it
        live = [m for m in rev0 if m["pin_part"] == pin and m["kind"] == "revolute"]
        if len(live) >= 2:
            live.sort(key=lambda m: -vol[m["hole_part"]])
            live[0]["kind"], live[0]["basis"] = "fixed", "shaft held by the largest part it passes through (the others turn on it); was: " + live[0]["basis"]
            hp = sorted({m["hole_part"] for m in live})
            shaft_pairs.update(frozenset((x, y)) for i, x in enumerate(hp) for y in hp[i + 1:])    # leaves of a hinge touch face to face and slide: no planar mate
    for k, v in (overrides or {}).items():       # "partA|partB": "fixed" or "revolute" after a person has looked
        a, b = k.split("|")
        for m in mates:
            if {m["a"], m["b"]} == {a, b}:
                m["kind"], m["ambiguous"], m["basis"] = v, False, f"set by hand (was: {m['basis']})"
    have = {frozenset((m["a"], m["b"])) for m in mates} | shaft_pairs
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
                        if np.sum(ext > 1e-6) >= 2 and np.all(ext > -plane_tol_mm) and _common_area(ba.face, bb.face, (oa + ob) * na) > 1e-6:
                            hit = (na, lo, hi)
                            break
                if hit:
                    break
            if hit:
                mates.append({"a": a, "b": b, "kind": "fixed", "basis": "planar contact (a bolted joint is assumed; a slide would look the same)", "axis": hit[0].tolist(),
                              "point": ((hit[1] + hit[2]) / 2).tolist(), "pairs": 0, "gap_mm": 0.0})
    _labels = {p["name"]: p["name"] + " " + p.get("product", "") for p in parts}
    apply_hints(mates, motion_hints, _labels)
    _servos = servo_groups(mates, _labels)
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
            "sliding_contacts": [sorted(x) for x in shaft_pairs], "volumes_mm3": vol, "servo_groups": _servos}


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
        elif mt["kind"] == "prismatic":                # only from a stated motion hint; the stroke is swept later
            m.joint(f"{t['parent']}_{c}", "prismatic", t["parent"], c, origin=T(*rel), axis=tuple(mt["axis"]), limits=tuple(mt["limits"]) if mt.get("limits") else None)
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
    return [{"name": p["name"], "product": p.get("product", ""), "shape": p["shape"].moved(nx._loc_from(p["M"]))} for p in a["parts"]]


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
        amb = f" (AMBIGUOUS: one fastener cue, {m['cues'][0]}; this may be a clamped fastener, not a hinge)" if m.get("ambiguous") else ""
        L.append(f"- {m['a']} / {m['b']}: {m['kind']}{amb}; {m['basis']}")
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


def infer_limits(mech, step_deg=2.0, max_deg=180.0, tol_mm3=0.5, resolution_deg=0.1):
    """travel limits of the continuous joints, from geometry: sweep each joint alone from home in both directions until the first overlap (volume above tol_mm3) with a part
    the pair is not allowed to touch, then bisect to resolution_deg. A joint that reaches max_deg either way without contact is left continuous. Returns {joint: {"lo", "hi", "free": bool}}
    and sets Joint.limits and kind on the mech. Pairs mated in the STEP are `allow`ed by verify, and pairs inside one rigid group never change, so neither stops a sweep."""
    out = {}
    grp = mech.groups()
    for name, j in list(mech.joints.items()):
        if j.kind != "continuous" or j.mimic is not None:
            continue
        res = {}
        for sign in (1.0, -1.0):
            def hit(a):
                for (p, c, vol, gap) in mech.interference({name: sign * a}, search=0.0, moving_only=True):
                    al = mech.allowed.get(frozenset((p, c)))
                    if vol > tol_mm3 + (al["max_mm3"] if al else 0.0):
                        return True
                return False
            a, last = 0.0, 0.0
            found = None
            while a < max_deg:
                a = min(a + step_deg, max_deg)
                if hit(a):
                    found = a
                    break
                last = a
            if found is None:
                res[sign] = None
                continue
            lo, hi = last, found
            while hi - lo > resolution_deg:
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if not hit(mid) else (lo, mid)
            res[sign] = lo
        if res[1.0] is None and res[-1.0] is None:
            out[name] = {"lo": None, "hi": None, "free": True}
            continue
        hi_a = res[1.0] if res[1.0] is not None else max_deg
        lo_a = res[-1.0] if res[-1.0] is not None else max_deg
        j.limits, j.kind = (-lo_a, hi_a), "revolute"
        out[name] = {"lo": -round(lo_a, 2), "hi": round(hi_a, 2), "free": False}
    return out
