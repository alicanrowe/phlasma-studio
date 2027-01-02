"""What OpenCascade gets wrong, caught and worked round in one place: booleans on surfaces that nearly or exactly coincide, a kernel call that kills the process, and a solid that is only called sound
after its STEP file has been read back and every face of it has taken a mesh.

  combine(solid, tools, op)   add, cut or intersect. The plain result is taken only if it is valid, each of its faces is valid by itself and takes a mesh, and its volume agrees with the volume the two bodies share. Merging
                              the faces that run on into each other is undone when it breaks the solid or changes its volume (three pieces of one cylinder met where a wall runs into a boss: 2 % of volume came
                              from nowhere). If the boolean itself fails, it is done again taking surfaces within 1e-5, 1e-4, 1e-3 mm of each other as one, and the history says so. Where circles only just touch, the solid is right in memory and its STEP file is not: then the tool is moved by
                              1e-7 mm, whichever way gives a sound file with the same faces and volume, and the history says that too.
  guarded(fn)                 fn in a forked child: a segmentation fault or a call that never returns is an answer ("died", "slow"), not the end of the run. Without os.fork (Windows) fn runs in place.
  faults(shape)               what is wrong with a solid; gate(step) the same for a file, at two mesh sizes; first_broken(states) the feature after which it is wrong."""
import math
import os
import pickle
import signal
import tempfile

from ._occ import STL_MM, STL_RAD, occ

MERGE_MM = (1e-5, 1e-4, 1e-3)          # MY CHOICE: 0.001 is what coordinates written to three digits are off by


class KernelError(ValueError):
    pass


def one(x):
    """boolean results come back as Part, Compound or a list; always one shape"""
    from build123d import Compound
    return Compound(list(x)) if isinstance(x, (list, tuple)) else x


def _valid(shape):
    return bool(occ("BRepCheck").BRepCheck_Analyzer(shape.wrapped).IsValid())


def _where(f):
    b = f.bounding_box()
    return [round(float((p + q) / 2), 3) for p, q in zip(tuple(b.min), tuple(b.max))]


def faults(shape, mesh=((STL_MM, STL_RAD),)):
    """[what is wrong], empty for a sound solid. A face can fail alone although the whole solid passes the kernel's own check, and a face without triangles is a hole for everybody who reads the file"""
    out = [] if _valid(shape) else ["the solid is not valid (the kernel's own check)"]
    faces = list(shape.faces())
    if not faces:
        return ["there is no face"]
    for sh in shape.shells():
        if not occ("BRep").BRep_Tool.IsClosed_s(sh.wrapped):
            out.append("a shell is not closed")
    out += [f"the {f.geom_type.name.lower()} face at {_where(f)} ({f.area:.3g} mm2) is not valid by itself" for f in faces if not _valid(f)]
    Tool, Clean, loc = occ("BRep").BRep_Tool, occ("BRepTools").BRepTools.Clean_s, occ("TopLoc").TopLoc_Location
    for mm, rad in mesh:
        Clean(shape.wrapped)
        occ("BRepMesh").BRepMesh_IncrementalMesh(shape.wrapped, mm, False, rad, False)
        for f in faces:
            t = Tool.Triangulation_s(f.wrapped, loc())
            if t is None or not t.NbTriangles():
                out.append(f"the {f.geom_type.name.lower()} face at {_where(f)} ({f.area:.3g} mm2) takes no mesh")
    if mesh:
        Clean(shape.wrapped)
    return list(dict.fromkeys(out))


def gate(step, fine=True):
    """(shape read back, faults) of a STEP file: meshed as coarse as the STL and, with fine, about as fine as 1/30000 of its size"""
    from build123d import import_step
    s = import_step(step)
    bad = faults(s, ((STL_MM, STL_RAD), *([(min(STL_MM / 2, max(.005, s.bounding_box().diagonal * 3e-5)), .1)] if fine else [])))
    return s, bad or ([LOST] if lost(s) else [])


def written(shape, step, fine=True):
    """(shape read back, faults, shape as written). When the file does not come back sound, the curves on its faces are made to agree with the edges in space (a round that runs out to nothing leaves them
    0.04 mm apart, and the reader then loses the face) and it is written again; a repair counts only if it is sound and the volume is the same to 1e-6"""
    import copy
    from build123d import Compound, export_step
    export_step(shape, step)
    back, bad = gate(step, fine)
    if not bad:
        return back, bad, shape

    def agree():
        s = copy.deepcopy(shape)
        occ("BRepLib").BRepLib.SameParameter_s(s.wrapped, 1e-7, True)
        return s

    def healed():
        f = occ("ShapeFix").ShapeFix_Shape(back.wrapped)
        f.SetPrecision(1e-6)
        f.SetMaxTolerance(1e-3)
        f.Perform()
        got = list(Compound([back.__class__.cast(f.Shape())]).solids())
        return got[0] if len(got) == 1 else Compound(got)
    for mend in (agree, healed):
        try:
            s = mend()
            if abs(s.volume - shape.volume) > 1e-6 * shape.volume:
                continue
            export_step(s, step)
            b, f = gate(step, fine)
            if not f:
                return b, f, s
        except Exception:          # no repair: the first file and its faults stand
            continue
    export_step(shape, step)
    return back, bad, shape


def settled(shape):
    """(shape that survives being written to STEP and read, or None, the first fault)"""
    with tempfile.TemporaryDirectory() as d:
        back, bad, s = written(shape, os.path.join(d, "s.step"), False)
    if bad:
        return None, bad[0]
    if lost(s):          # the file is sound and the body in memory is not: go on with the file
        return (back.solids()[0], "") if not lost(back) and len(back.solids()) == 1 and abs(back.volume - s.volume) <= 1e-6 * s.volume else (None, LOST)
    return s, ""


LOST = "the kernel cannot tell the inside of the solid from the outside"


def lost(shape):
    """True when a point 0.001 mm behind one of the largest faces is not inside. A body can pass the kernel's own check, take a mesh and have the right volume, and still be empty to every cut and join after it
    (seen after 146 small rounds at once)"""
    for f in sorted(shape.faces(), key=lambda f: -f.area)[:12]:
        try:
            c = f.center()
            if not f.is_inside(c, 1e-6):
                continue
            n = f.normal_at(c)
        except Exception:          # no plain middle on this face: the others say enough
            continue
        if not inside(shape, c - n * 1e-3):
            return True
    return False


def sound_file(shape, fine=False):
    """faults of a shape once written to STEP and read again"""
    with tempfile.TemporaryDirectory() as d:
        return written(shape, os.path.join(d, "s.step"), fine)[1]


def first_broken(states):
    """states [(feature id, body after it)], the last one broken -> (id, its faults): the feature that took a sound body and left a broken one, found by halving"""
    lo, hi, why = -1, len(states) - 1, None
    fine = bool(states) and not sound_file(states[-1][1])          # the coarse mesh is quicker; the fine one only where it takes that to see the fault
    while hi - lo > 1:
        m = (lo + hi) // 2
        try:
            bad = sound_file(states[m][1], fine)
        except Exception as e:          # a body the STEP writer chokes on is broken too
            bad = [str(e)[:80]]
        lo, hi, why = (lo, m, bad) if bad else (m, hi, why)
    return (states[hi][0], why) if states else (None, None)


# ------------------------------------------------------------------------------------------------ booleans
def _solids(x):
    return sum(1 for _ in x.solids())


def _raw(solid, tools, op, tol):
    from build123d import SkipClean
    B = occ("BRepAlgoAPI")
    with SkipClean():
        if tol is None:
            return one(solid + tools if op == "add" else solid - tools if op == "cut" else solid & tools[0])
        o = {"add": B.BRepAlgoAPI_Fuse, "cut": B.BRepAlgoAPI_Cut, "intersect": B.BRepAlgoAPI_Common}[op]()
        o.SetFuzzyValue(tol)
        o.SetNonDestructive(True)          # else the wider tolerance stays behind on the two bodies, and the next try starts from a spoilt one
        return one(solid._bool_op((solid,), tools, o))


def _merged(raw, v):
    """faces and edges that run on into each other made one, as far as the solid survives it: all, then only flat faces, then only edges, then none"""
    from build123d import Compound, Solid
    U = occ("ShapeUpgrade").ShapeUpgrade_UnifySameDomain
    for how in ("all", "flat", "edges"):
        try:
            u = U(raw.wrapped, True, how != "edges", True)
            u.AllowInternalEdges(False)
            if how == "flat":
                for f in raw.faces():
                    if f.geom_type.name != "PLANE":
                        for e in f.edges():
                            u.KeepShape(e.wrapped)
            u.Build()
            got = list(Compound(u.Shape()).solids()) if u.Shape().ShapeType().name != "TopAbs_SOLID" else [Solid.cast(u.Shape())]
            new = got[0] if len(got) == 1 else Compound(got)
            if len(got) == _solids(raw) and abs(new.volume - v) <= 1e-6 * abs(v) and not faults(new):
                return new
        except Exception:          # nothing merged is still the right solid
            continue
    return raw


NUDGE = 1e-7          # mm; the kernel's own smallest length


def _loose(shape):
    """where the kernel had to call points further apart than 1e-6 mm one corner: two circles that just touch cross 0.0001 mm away from the corner drawn. STEP does not carry that, and the reader sees them cross"""
    T = occ("BRep").BRep_Tool.Tolerance_s
    return {tuple(round(float(c), 2) + 0.0 for c in (v.X, v.Y, v.Z)) for v in shape.vertices() if T(v.wrapped) > 1e-6}


def _nudges(tools):
    """the tools moved by NUDGE, square to their round faces, six ways: enough to decide whether two touching circles cross or not, and nothing anybody can measure"""
    from build123d import Pos
    ax = [f.axis_of_rotation.direction for t in tools for f in t.faces().filter_by(lambda f: f.geom_type.name == "CYLINDER")]
    flat = [[1, 2], [0, 2], [0, 1]]
    planes = [flat[k] for k in range(3) if ax and all(abs(abs(tuple(d)[k]) - 1) < 1e-9 for d in ax)] or [flat[2], flat[1], flat[0]]
    for i, j in planes:
        for k in range(6):
            d = [0.0, 0.0, 0.0]
            d[i], d[j] = NUDGE * math.cos(.3 + k * math.pi / 3), NUDGE * math.sin(.3 + k * math.pi / 3)
            yield [Pos(*d) * t for t in tools]


def combine(solid, tools, op, quick=False):
    """(new body, None or {"merged_within_mm": tolerance}). quick leaves out the looks that only ever matter when surfaces coincide; the caller checks the finished solid"""
    tools = list(tools)
    if solid is None:
        return one(tools[0] + tools[1:] if tools[1:] else tools[0]), None
    if quick:
        from build123d import Part
        solid = Part([solid]) if type(solid).__name__ == "Solid" else solid          # a plain Solid read back from a worker takes another path through build123d: same volume, but the next round at the joint is refused
        return one(solid + tools if op == "add" else solid - tools if op == "cut" else solid & tools[0]), None
    v0, n0 = solid.volume, _solids(solid)
    both, first = None, None
    alone = len(tools) == 1
    for tol in (None, *MERGE_MM):
        try:
            raw = _raw(solid, tools, op, tol)
            if raw is None or not raw.solids():
                return raw if raw is not None else one([]), None
            v = raw.volume
        except Exception:          # the kernel gives up on this tolerance
            continue
        first = first or (raw, v)
        if alone and both is None and op != "intersect":
            try:
                c = _raw(solid, tools, "intersect", None)          # unmerged as well: merging the faces of a shared piece has lost all of it
                both = sum(s.volume for s in c.solids()) if c is not None else 0.0
            except Exception:
                both = math.nan
        slack = 1e-6 * (v0 + v) + (tol or 1e-6) * sum(t.area for t in tools)
        want = (v0 + tools[0].volume - both if op == "add" else v0 - both) if alone and op != "intersect" and both == both else v
        if abs(v - want) > slack or op == "add" and _solids(raw) > n0 or faults(raw):
            continue
        new, note = _merged(raw, v), ({"merged_within_mm": tol} if tol else None)
        if (fresh := _loose(new) - _loose(solid)) and sound_file(new) and not sound_file(solid):
            for q in _nudges(tools):
                try:
                    r2 = _raw(solid, q, op, tol)
                    if abs(r2.volume - v) > 1e-7 * (v0 + v) or len(r2.faces()) != len(raw.faces()) or _solids(r2) != _solids(raw) or faults(r2):
                        continue
                    n2 = _merged(r2, r2.volume)
                    if not sound_file(n2):
                        return n2, {**(note or {}), "nudged_mm": NUDGE, "because": f"circles that only just touch at {sorted(fresh)[:3]}"}
                except Exception:          # this direction does not help
                    continue
        return new, note
    if first is None:
        raise KernelError("the kernel cannot combine the two bodies")
    return _merged(*first), None          # as it came; whatever is wrong with it is found by the checks that follow


def gone(solid, tool, points=600):
    """True when none of the tool's metal is in the solid. The kernel sometimes answers "nothing" for two bodies that plainly share metal (many small rounds on one of them), so that answer
    is put to points: one point strictly inside both is proof that something is left"""
    left = _raw(solid, [tool], "intersect", None)
    if sum(s.volume for s in (left.solids() if left is not None else [])) > 1e-6 * tool.volume:
        return False
    import random
    from build123d import Vector
    b, rnd, seen = tool.bounding_box(), random.Random(1), 0
    for _ in range(40 * points):
        p = Vector(*(rnd.uniform(getattr(b.min, a), getattr(b.max, a)) for a in "XYZ"))
        if inside(tool, p):
            seen += 1
            if inside(solid, p):
                return False
            if seen == points:
                break
    return True


def inside(shape, p):
    """p is strictly inside one of the shape's solids"""
    gp = occ("gp").gp_Pnt(p.X, p.Y, p.Z)
    return any(occ("BRepClass3d").BRepClass3d_SolidClassifier(s.wrapped, gp, 1e-6).State() == occ("TopAbs").TopAbs_State.TopAbs_IN for s in shape.solids())


# ------------------------------------------------------------------------------------------------ a call that may kill the process
def guarded(fn, seconds=120):
    """(state, shape, info) of fn() -> (shape or None, info): state is "ok", "died" (with the signal as info), "slow" or "error" (with the message)"""
    if not hasattr(os, "fork"):
        try:
            return ("ok", *fn())
        except Exception as e:
            return "error", None, str(e)[:160]
    import select
    import warnings
    Bin = occ("BinTools").BinTools
    fd, path = tempfile.mkstemp(suffix=".brep")
    os.close(fd)
    r, w = os.pipe()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        pid = os.fork()
    if not pid:
        try:
            import faulthandler
            faulthandler.disable()          # the parent reports the crash; a stack dump from here would look like its own
            os.close(r)
            try:
                shape, info = fn()
                if shape is not None:
                    Bin.Write_s(shape.wrapped, path)
                out = ("ok", shape is not None, info)
            except Exception as e:
                out = ("error", False, str(e)[:160])
            os.write(w, pickle.dumps(out)[:60000])
        finally:
            os._exit(0)
    os.close(w)
    try:
        ready = select.select([r], [], [], seconds)[0]
        data = b""
        while ready and (part := os.read(r, 65536)):
            data += part
        if not ready:
            os.kill(pid, signal.SIGKILL)
        code = os.waitpid(pid, 0)[1]
        if not ready:
            return "slow", None, seconds
        if not data:
            return "died", None, os.WTERMSIG(code) if os.WIFSIGNALED(code) else code
        state, has, info = pickle.loads(data)
        return state, _read(path) if has else None, info
    finally:
        os.close(r)
        os.unlink(path)


def _read(path):
    from build123d import Compound, Solid
    s = occ("TopoDS").TopoDS_Shape()
    occ("BinTools").BinTools.Read_s(s, path)
    got = list(Compound(s).solids()) if s.ShapeType().name != "TopAbs_SOLID" else [Solid.cast(s)]
    return got[0] if len(got) == 1 else Compound(got)
