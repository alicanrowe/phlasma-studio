"""Operations on named faces of the body, for features.py: `shell` and `draft`.

  shell   {"t": 2, "open": [face, ...], "walls": [{"face": face, "t": 5}, ...]}: hollow the body to a wall of t behind every face, except the open ones; `walls` gives single faces their own thickness.
          "open": [] makes a closed hollow.
  draft   {"faces": [face, ...], "deg": a, "neutral": {"normal": "+z", "offset": h}, "pull": "+z"}: each face turns by a degrees about the line where it meets the neutral plane. Metal goes on the
          pull side of that plane (a negative angle adds it there). The draft runs on over faces that join a named one smoothly. pull is the neutral plane's normal unless said.
  face    {"of": feature, "cap": "start"|"end"}, {"of": feature, "lines"|"arcs"|"circles": [names]} (what those sketch entities sweep), {"of": feature, "normal": "+x"},
          {"normal": "+z"} (the furthest flat face that way) or {"normal": "+z", "offset": h} (flat faces at that height along the normal). A name that fits no face stops the rebuild.

OpenCascade's offset and draft can return a plausible wrong solid, so neither is believed. A shell is measured twice: rays from the old skin into the wall, and points thrown through the old body,
each of which must be metal exactly when it lies within t of a face that was kept. A drafted face must pass through the points trigonometry gives, and no other face may have moved the wrong way."""
import math

import numpy as np

from ._occ import occ
from .edges_ext import beside
from .features_ext import ExtError

DIRS = {s + a: np.eye(3)[i] * (-1 if s == "-" else 1) for i, a in enumerate("xyz") for s in ("+", "-", "")}
SPEC = {"of", "cap", "lines", "arcs", "circles", "normal", "offset"}


def direction(v, what):
    if isinstance(v, str) and v in DIRS:
        return DIRS[v]
    if isinstance(v, (list, tuple)) and len(v) == 3 and np.linalg.norm(np.array(v, float)) > 1e-9:
        return np.array(v, float) / np.linalg.norm(np.array(v, float))
    raise ExtError(f"{what} must be one of +x -x +y -y +z -z or [x, y, z], got {v!r}")


def _tol(solid):
    s = solid.bounding_box().size
    return 1e-5 * max(s.X, s.Y, s.Z) + 1e-6


def samples(face, n=3):
    """[(point, outward normal)] well inside a face, never in a hole of it"""
    A, B, C = occ("BRepAdaptor").BRepAdaptor_Surface, occ("BRepTopAdaptor").BRepTopAdaptor_FClass2d, occ("TopAbs").TopAbs_State.TopAbs_IN
    s, c, P2 = A(face.wrapped), B(face.wrapped, 1e-7), occ("gp").gp_Pnt2d
    u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
    out = []
    for k in (n, 3 * n, 9 * n):
        for i in range(k):
            for j in range(k):
                u, v = u0 + (u1 - u0) * (i + .5) / k, v0 + (v1 - v0) * (j + .5) / k
                if c.Perform(P2(u, v)) == C:
                    p, a, b = occ("gp").gp_Pnt(), occ("gp").gp_Vec(), occ("gp").gp_Vec()
                    s.D1(u, v, p, a, b)
                    m = np.cross([a.X(), a.Y(), a.Z()], [b.X(), b.Y(), b.Z()])
                    if np.linalg.norm(m) > 1e-12:
                        m = m / np.linalg.norm(m) * (-1 if face.wrapped.Orientation() == occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED else 1)
                        out.append((np.array([p.X(), p.Y(), p.Z()]), m))
        if out:
            return out
    return out


def gap(p, shape):
    """(distance from a point to a shape, True when the nearest point lies inside a face rather than on an edge or corner)"""
    from build123d import Vertex
    d = occ("BRepExtrema").BRepExtrema_DistShapeShape(Vertex(*[float(x) for x in p]).wrapped, shape.wrapped)
    return d.Value(), d.NbSolution() > 0 and d.SupportTypeShape2(1) == occ("BRepExtrema").BRepExtrema_SupportType.BRepExtrema_IsInFace


def _flat(f):
    return f.geom_type.name == "PLANE"


def _same_skin(f, tools, tol):
    """does face f of the body lie on one of these faces of a tool, over every sampled point"""
    S = samples(f)
    return bool(S) and any(all(gap(p, t)[0] <= tol for p, _ in S) for t in tools)


def named_faces(solid, q, made, names):
    """faces of the body a face name stands for"""
    if not isinstance(q, dict) or set(q) - SPEC or not q:
        raise ExtError(f"face {q!r}: a face is named by 'of' with cap, lines, arcs, circles or normal, or by normal and offset")
    tol, F, fn = _tol(solid), list(solid.faces()), q.get("of")
    if fn is not None:
        if fn not in made:
            raise ExtError(f"face {q}: no earlier solid feature named {fn!r}")
        T = [f for t in made[fn]["tools"] for f in t.faces()]
        ent = [(k, n) for k in ("lines", "arcs", "circles") for n in q.get(k, [])]
        if ("cap" in q) + bool(ent) + ("normal" in q) > 1:
            raise ExtError(f"face {q}: give one of cap, lines/arcs/circles, or normal")
        if "cap" in q or ent:
            x = names.get(fn, {})
            if "sketch" not in x:
                raise ExtError(f"face {q}: {fn!r} was not drawn in a sketch; name its faces by normal")
            pl, s = x["plane"], x["sketch"]
            o, ex, ey, n = (np.array(tuple(v)) for v in (pl.origin, pl.x_dir, pl.y_dir, pl.z_dir))
            at = lambda h: [f for f in T if _flat(f) and abs(abs(np.array(tuple(f.normal_at())) @ n) - 1) < 1e-9 and abs((np.array(tuple(f.center())) - o) @ n - h) < tol]
            if "cap" in q:
                if q["cap"] not in ("start", "end"):
                    raise ExtError(f"face cap must be 'start' or 'end', got {q['cap']!r}")
                T = at(x["z0"] + (x["depth"] if q["cap"] == "end" else 0.0))
            else:
                caps, keep = at(x["z0"]) + at(x["z0"] + x["depth"]), []
                for k, name in ent:
                    if name not in getattr(s, k):
                        raise ExtError(f"face {q}: the sketch has no such {k[:-1]} {name!r}")
                    if k == "lines":
                        a, b = (np.array(s.get(p)) for p in s.lines[name])
                        m = (a + b) / 2
                    elif k == "arcs":
                        c, r, a0, a1 = s.arc_geom(name)
                        w = math.radians(a0 + ((a1 - a0) % 360) / 2)
                        m = np.array(c) + r * np.array([math.cos(w), math.sin(w)])
                    else:
                        m = np.array(s.get(s.circles[name][0])) + [s.r(name), 0]
                    p = o + m[0] * ex + m[1] * ey + x["z0"] * n          # the middle of the entity, on the edge where its wall leaves the sketch
                    keep += [f for f in T if gap(p, f)[0] < tol and not any(f is c for c in caps)]
                T = keep
        elif "normal" in q:
            d = direction(q["normal"], "face normal")
            T = [f for f in T if _flat(f) and np.array(tuple(f.normal_at())) @ d > 1 - 1e-9]
        hit = [f for f in F if _same_skin(f, T, tol)]
        if "normal" in q:
            hit = [f for f in hit if np.array(tuple(f.normal_at())) @ d > 1 - 1e-9]
    else:
        d = direction(q.get("normal"), "face normal")
        flat = [(f, float(np.array(tuple(f.center())) @ d)) for f in F if _flat(f) and np.array(tuple(f.normal_at())) @ d > 1 - 1e-9]
        h = float(q["offset"]) if "offset" in q else max((h for _, h in flat), default=0.0)
        hit = [f for f, a in flat if abs(a - h) <= max(tol, 1e-4)]
    if not hit:
        raise ExtError(f"face {q}: no face of the body fits that name")
    return hit


def _index(F, faces):
    return [i for i, f in enumerate(F) if any(f.wrapped.IsSame(g.wrapped) for g in faces)]


# ------------------------------------------------------------------------------------------------ shell
def shell(solid, t, open_, walls):
    """(hollow body, what was measured). open_: faces; walls: [(faces, t)]"""
    from build123d import Compound, Solid
    F, tol = list(solid.faces()), _tol(solid)
    gone = set(_index(F, open_))
    T = {i: t for i in range(len(F)) if i not in gone}
    for fs, w in walls:
        for i in _index(F, fs):
            if i in gone:
                raise ExtError("shell: a face is listed as open and also has a wall thickness")
            T[i] = w
    if not T or min(T.values()) <= 0:
        raise ExtError("shell: every wall thickness must be positive, and at least one face must be kept")
    why, J, SKIN = [], occ("GeomAbs").GeomAbs_JoinType.GeomAbs_Intersection, occ("BRepOffset").BRepOffset_Mode.BRepOffset_Skin
    for cross in (False, True):
        try:
            m = occ("BRepOffset").BRepOffset_MakeOffset()
            m.Initialize(solid.wrapped, -t, min(1e-4, tol), SKIN, cross, False, J, False, False)
            for i in gone:
                m.AddFace(F[i].wrapped)
            for i, w in T.items():
                if w != t:
                    m.SetOffsetOnFace(F[i].wrapped, -w)
            (m.MakeThickSolid if gone else m.MakeOffsetShape)()
            if not m.IsDone():
                raise ExtError("the kernel's offset failed: " + m.Error().name.replace("BRepOffset_", ""))
            got = Compound(m.Shape()).solids() or [Solid(occ("BRepBuilderAPI").BRepBuilderAPI_MakeSolid(s.wrapped).Solid()) for s in Compound(m.Shape()).shells()]
            new = got[0] if len(got) == 1 else Compound(got)
            if new.volume < 0:
                new = -new
            if not gone:
                new = solid - new
            return new, _walls(solid, F, T, gone, new, tol)
        except ExtError as e:
            why.append(str(e))
        except Exception as e:          # OpenCascade throws from deep inside an offset that cannot be
            why.append(f"the kernel's offset failed: {type(e).__name__} {str(e)[:60]}")
    raise ExtError(f"shell t={t:g}: " + "; then ".join(dict.fromkeys(why)) + " (a wall thicker than the room there is, or than a rounding can take?)")


def _walls(old, F, T, gone, new, tol):
    from .part_check import Inside
    if len(new.solids()) != 1 or not new.is_valid or not 1e-9 * old.volume < new.volume < old.volume * (1 - 1e-9):
        raise ExtError("the kernel returned no single valid hollow body")
    hit = occ("IntCurvesFace").IntCurvesFace_ShapeIntersector()
    hit.Load(new.wrapped, 1e-7)
    gp, lo, hi, full, eps = occ("gp"), math.inf, 0.0, [], max(100 * tol, 1e-3)
    for i, w in T.items():
        seen = []
        for p, n in samples(F[i]):
            a = p + n * w
            hit.Perform(gp.gp_Lin(gp.gp_Pnt(*a.tolist()), gp.gp_Dir(*(-n).tolist())), 0.0, 1e9)
            s = sorted(hit.WParameter(k) for k in range(1, hit.NbPnt() + 1))
            s = [x for x in s if x >= w - eps]
            if not s or abs(s[0] - w) > eps:
                raise ExtError(f"the outside moved at {[round(float(x), 2) for x in p]}")
            seen.append(next((x - w for x in s if x - w > eps), math.inf))
        if seen and min(seen) < w - eps:
            raise ExtError(f"the wall is {min(seen):.3f} thick for {w:g} at the face round {[round(float(x), 2) for x in F[i].center()]}")
        if any(abs(x - w) <= eps for x in seen):
            lo, hi = min(lo, w), max(hi, w)
        elif seen:
            full.append([round(float(x), 2) for x in F[i].center()])
    if hi == 0.0:
        raise ExtError("nothing was hollowed: no face has its wall thickness behind it")
    was, now, bb, rng, n, used = Inside(old), Inside(new), old.bounding_box(), np.random.default_rng(0), 0, 0
    a, b = np.array(tuple(bb.min)), np.array(tuple(bb.max))
    mine = [f for f in new.faces() if (S := samples(f, 1)) and not any(gap(S[0][0], g)[0] < tol for g in F)]
    P = [p - m * s * min(T.values()) * .05 for f in mine for p, m in samples(f, 2)[:6] for s in (1, -1)]          # just either side of each new wall face, then anywhere
    while len(P) < 4000 and n < 120:
        p = a + (b - a) * rng.random(3)
        P, n = P + [p], n + was(p)
    for p in P:
        if not was(p):
            continue
        D = [(gap(p, F[i]), w) for i, w in T.items()]
        near = min((d - w, face) for (d, face), w in D)
        if abs(near[0]) < eps:
            continue
        metal = now(p)
        if metal == (near[0] < 0):
            used += 1
        elif not (metal and any(0 < d - w < w and not face for (d, face), w in D)):          # a square inside corner behind a re-entrant edge holds more metal than a round one: allowed
            raise ExtError(f"at {[round(float(x), 2) for x in p]} there is {'metal' if metal else 'no metal'}, {near[0]:+.3f} mm from where the wall should end")
    return {"wall_mm": [lo, hi], "points_checked": used, "opened": len(gone), **({"solid_behind": full} if full else {})}


# ------------------------------------------------------------------------------------------------ draft on faces
def draft(solid, faces, deg, neutral, pull):
    """(body, what was measured). neutral: (unit normal, offset)"""
    from build123d import Compound
    if not 0 < abs(deg) < 60:
        raise ExtError(f"draft: deg must be between 0 and 60 either way, got {deg:g}")
    N, h = neutral
    if abs(abs(N @ pull) - 1) > 1e-9:
        raise ExtError("draft: the neutral plane must be square to the pull direction")
    tol, o, gp = _tol(solid), N * h, occ("gp")
    S = [(f, samples(f)) for f in faces]
    for f, pts in S:
        if f.geom_type.name not in ("PLANE", "CYLINDER") or any(abs(n @ pull) > 1e-6 for _, n in pts):
            raise ExtError(f"draft: the face round {[round(float(x), 2) for x in f.center()]} is not a flat or round wall along the pull direction")
    m = occ("BRepOffsetAPI").BRepOffsetAPI_DraftAngle(solid.wrapped)
    try:
        for f in faces:
            m.Add(f.wrapped, gp.gp_Dir(*pull.tolist()), math.radians(deg), gp.gp_Pln(gp.gp_Pnt(*o.tolist()), gp.gp_Dir(*N.tolist())), True)
            if not m.AddDone():
                raise ExtError(f"draft: the kernel cannot lean the face round {[round(float(x), 2) for x in f.center()]}")
        m.Build()
        new = Compound(m.Shape()).solids()
    except ExtError:
        raise
    except Exception as e:
        raise ExtError(f"draft {deg:g}: the kernel failed ({type(e).__name__} {str(e)[:60]})")
    if len(new) != 1 or not new[0].is_valid:
        raise ExtError(f"draft {deg:g}: the kernel returned no single valid body")
    new, t = new[0], math.tan(math.radians(deg))
    from .part_check import Inside
    inside, skin, eps = Inside(new), Compound(list(new.faces())), max(20 * tol, 2e-4)
    for f, pts in S:
        on = 0
        for p, n in pts:
            q = p - n * ((p - o) @ pull) * t
            d = gap(q, skin)[0]
            on += d <= eps
            if d > eps and inside(q):
                raise ExtError(f"draft {deg:g}: at {[round(float(x), 2) for x in q]} the leaning wall should pass, and the body goes {d:.3f} beyond it")
        if not on:
            raise ExtError(f"draft {deg:g}: the face round {[round(float(x), 2) for x in f.center()]} did not come out where its angle puts it")
    mine = _index(list(solid.faces()), faces)
    for i, f in enumerate(solid.faces()):
        if i in mine or any(g.wrapped.IsSame(f.wrapped) for x in faces for e, g in beside(solid, x) if not _flat(g) or not _flat(x)):          # a round neighbour may join smoothly and lean with it
            continue
        for p, n in samples(f, 2):
            side = (p - o) @ pull * deg
            if gap(p, skin)[0] > eps and inside(p) == (side > 0) and abs(side) > eps:
                raise ExtError(f"draft {deg:g}: a face that was not named moved, at {[round(float(x), 2) for x in p]}")
    return new, {"drafted": len(faces), "deg": deg}
