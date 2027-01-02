"""What OpenCascade gets wrong, caught and worked round in one place: booleans on surfaces that nearly or exactly coincide, a kernel call that kills the process, and a solid that is only called sound
after its STEP file has been read back and every face of it has taken a mesh.

  combine(solid, tools, op)   add, cut or intersect. The plain result is taken only if it is valid, each of its faces is valid by itself and takes a mesh, and its volume agrees with the volume the two bodies share. Merging
                              the faces that run on into each other is undone when it breaks the solid or changes its volume (three pieces of one cylinder met where a wall runs into a boss: 2 % of volume came
                              from nowhere). If the boolean itself fails, it is done again taking surfaces within 1e-5, 1e-4, 1e-3 mm of each other as one, and the history says so.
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


def gate(step):
    """(shape read back, faults) of a STEP file: meshed as coarse as the STL and about as fine as 1/30000 of its size"""
    from build123d import import_step
    s = import_step(step)
    return s, faults(s, ((STL_MM, STL_RAD), (min(STL_MM / 2, max(.005, s.bounding_box().diagonal * 3e-5)), .1)))


def written(shape, step):
    """(shape read back, faults, shape as written). When the file does not come back sound, the curves on its faces are made to agree with the edges in space (a round that runs out to nothing leaves them
    0.04 mm apart, and the reader then loses the face) and it is written again; a repair counts only if it is sound and the volume is the same to 1e-6"""
    import copy
    from build123d import Compound, export_step
    export_step(shape, step)
    back, bad = gate(step)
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
            b, f = gate(step)
            if not f:
                return b, f, s
        except Exception:          # no repair: the first file and its faults stand
            continue
    export_step(shape, step)
    return back, bad, shape


def settled(shape):
    """(shape that survives being written to STEP and read, or None, the first fault)"""
    with tempfile.TemporaryDirectory() as d:
        _, bad, s = written(shape, os.path.join(d, "s.step"))
    return (None, bad[0]) if bad else (s, "")


def sound_file(shape):
    """faults of a shape once written to STEP and read again"""
    with tempfile.TemporaryDirectory() as d:
        return written(shape, os.path.join(d, "s.step"))[1]


def first_broken(states):
    """states [(feature id, body after it)], the last one broken -> (id, its faults): the feature that took a sound body and left a broken one, found by halving"""
    lo, hi, why = -1, len(states) - 1, None
    while hi - lo > 1:
        m = (lo + hi) // 2
        try:
            bad = sound_file(states[m][1])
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


def combine(solid, tools, op, quick=False):
    """(new body, None or {"merged_within_mm": tolerance}). quick leaves out the looks that only ever matter when surfaces coincide; the caller checks the finished solid"""
    tools = list(tools)
    if solid is None:
        return one(tools[0] + tools[1:] if tools[1:] else tools[0]), None
    if quick:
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
        return _merged(raw, v), ({"merged_within_mm": tol} if tol else None)
    if first is None:
        raise KernelError("the kernel cannot combine the two bodies")
    return _merged(*first), None          # as it came; whatever is wrong with it is found by the checks that follow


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
