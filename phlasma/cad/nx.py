"""NX-ready interchange: STEP AP242 assemblies out, STEP assemblies in, and a checker that does not need NX.

Siemens NX (Designcenter NX) opens STEP AP242 natively, so this is the open path: PHLASMA never drives NX or needs a
licence. What a downstream NX user gets from write_assembly():
  - schema AP242 (AP242_MANAGED_MODEL_BASED_3D_ENGINEERING), length unit millimetre
  - a real assembly: one product per unique part (in its own local frame) + one placed instance per use, so NX shows a
    part tree, not one fused body, and repeated parts are one part file with several instances
  - product and instance names, surface colour, material name + density, and user properties (BOM, process, mass...)
    as STEP properties
  - a sidecar <name>.nx.json with what STEP cannot carry through OCC: joints (kind, axis, limits, parent/child), mates,
    fits, and per-part validation values (volume, centroid, bbox) to compare against what NX reports after import

Not claimed: no PMI / GD&T, no kinematic joints inside the STEP itself, no Parasolid. A real NX open has NOT been
verified from here (no NX in the build environment). check_step() verifies the file with an independent Part 21 parser
and an OCC re-read instead; see README "NX" for the exact list.
"""
import json
import math
import os
import re

import numpy as np

from ..core.jobs import BadJob

SCHEMA_MARK = "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING"
MATERIAL_RGB = {
    "aluminium": (0.72, 0.74, 0.77), "aluminum": (0.72, 0.74, 0.77), "steel": (0.45, 0.47, 0.50),
    "stainless": (0.62, 0.64, 0.66), "titanium": (0.55, 0.56, 0.58), "brass": (0.78, 0.62, 0.25),
    "bronze": (0.62, 0.45, 0.25), "printed": (0.82, 0.82, 0.80), "composite": (0.10, 0.10, 0.11),
    "rubber": (0.08, 0.08, 0.08), "copper": (0.72, 0.45, 0.30), "": (0.6, 0.6, 0.6),
}
DENSITY_G_CC = {"aluminium": 2.70, "aluminum": 2.70, "steel": 7.85, "stainless": 8.0, "titanium": 4.43, "brass": 8.5,
                "bronze": 8.8, "printed": 1.25, "composite": 1.6, "rubber": 1.1, "copper": 8.96}
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def part_name(s):
    """a name NX is happy with as a part name: ASCII, no path characters, <= 64 chars"""
    s = _BAD_NAME.sub("_", str(s)).encode("ascii", "replace").decode().replace("?", "_").strip() or "part"
    return s[:64]


# ------------------------------------------------------------------------------------------------ adapters
def from_mech(mech, q=None):
    """phlasma.cad.mech.Mech -> list of part dicts (shape in its own local frame, world pose M, metadata) + joints"""
    W = mech.pose(q)
    parts = []
    for n, p in mech.parts.items():
        if p.shape is None:
            continue
        meta = {k: v for k, v in (p.meta or {}).items() if isinstance(v, (str, int, float, bool))}
        for k, v in (p.bom or {}).items():
            if isinstance(v, (str, int, float, bool)):
                meta[f"bom_{k}"] = v
        if p.process:
            meta["process"] = p.process if isinstance(p.process, str) else json.dumps(p.process)
        meta["role"] = p.role
        look = (p.meta or {}).get("look")
        col = tuple(look[1]) if isinstance(look, (tuple, list)) and len(look) == 2 and len(look[1]) == 3 else None
        parts.append({"name": n, "shape": p.shape, "M": W[n], "material": p.material or "", "meta": meta, "color": col})
    joints = [{"name": j.name, "kind": j.kind, "parent": j.parent, "child": j.child,
               "origin": np.asarray(j.origin).round(6).tolist(), "axis": np.asarray(j.axis).round(6).tolist(),
               "limits": list(j.limits) if j.limits else None, "home": j.home,
               "mimic_of": getattr(getattr(j, "mimic", None), "of", None)} for j in mech.joints.values()]
    extra = {"mates": [{"a": a, "b": b, "max_gap_mm": g, "why": w} for a, b, g, w in getattr(mech, "mates", [])],
             "fits": list(mech.fits)}
    return parts, joints, extra


def from_model(model):
    """phlasma.cad.model.Model (exact parts only) -> part dicts, in mm"""
    from build123d import scale
    parts = []
    for p in model.parts:
        b = p.brep()
        if b is None:
            continue
        if model.mm != 1.0:
            b = scale(b, model.mm)
        parts.append({"name": p.name, "shape": b, "M": np.eye(4), "material": p.material or "",
                      "meta": {"role": getattr(p, "role", "part")}})
    return parts, [], {}


# ------------------------------------------------------------------------------------------------ constraints
def check_constraints(names, joints, mates=()):
    """an assembly of more than one part must be constrained: at least one joint, and exactly one root (every other part
    has a parent joint, so nothing floats). `joints`: [{name, parent, child, kind}]. Fails an empty joint list."""
    names = list(names)
    if len(names) <= 1:
        return {"pass": True, "parts": len(names), "joints": len(joints), "roots": names}
    kids = {j["child"] for j in joints}
    unknown = sorted({x for j in joints for x in (j["parent"], j["child"]) if x not in names})
    roots = [n for n in names if n not in kids]
    dup = sorted({j["child"] for j in joints if [k["child"] for k in joints].count(j["child"]) > 1})
    ok = bool(joints) and len(roots) == 1 and not unknown and not dup
    out = {"pass": ok, "parts": len(names), "joints": len(joints), "mates": len(mates), "roots": roots[:10],
           "kinds": {k: sum(1 for j in joints if j["kind"] == k) for k in sorted({j["kind"] for j in joints})}}
    if not joints:
        out["why"] = "no joints: every part is unconstrained, so NX would get loose bodies with no mates"
    elif len(roots) != 1:
        out["why"] = f"{len(roots)} parts have no parent joint (they float): {roots[:6]}"
    elif unknown or dup:
        out["why"] = f"joint names unknown parts {unknown[:4]} or a part has two parent joints {dup[:4]}"
    return out


def connectors(joints):
    """one mate connector pair per joint: the frame on the parent (the joint origin, in the parent's coordinates) and the
    frame on the child (its own origin), with the axis, the allowed motion and the limits. What an NX user would mate."""
    out = []
    for j in joints:
        dof = {"fixed": "rigid", "revolute": "rotate about axis", "continuous": "rotate about axis (no limit)",
               "prismatic": "slide along axis"}.get(j["kind"], j["kind"])
        out.append({"name": j["name"], "parent": j["parent"], "child": j["child"], "kind": j["kind"], "motion": dof,
                    "parent_connector": {"frame": j["origin"], "axis": j["axis"]},
                    "child_connector": {"frame": np.eye(4).tolist(), "axis": j["axis"]},
                    "limits": j["limits"], "home": j["home"], "mimic_of": j.get("mimic_of")})
    return out


# ------------------------------------------------------------------------------------------------ writer
def _bake_location(w):
    """move the shape's own TopLoc location into its geometry, so the part sits in its own frame and the only placement left
    is the assembly instance (XCAF would otherwise fold the location into the instance and the two would be confused)"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.TopLoc import TopLoc_Location
    loc = w.Location()
    if loc.IsIdentity():
        return w
    return BRepBuilderAPI_Transform(w.Located(TopLoc_Location()), loc.Transformation(), True).Shape()


def _clean(shape):
    """(copy, healed): an independent copy as a plain solid when the compound holds one; invalid solids get a ShapeFix repair kept only if it validates"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    sol = shape.solids()
    if len(sol) == 1 and shape.wrapped.ShapeType().name != "TopAbs_SOLID":
        shape = sol[0]                                  # a one-solid compound is just that solid (colours attach cleanly)
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Shape
    out = _bake_location(BRepBuilderAPI_Copy(shape.wrapped, True, False).Shape())
    if not BRepCheck_Analyzer(out).IsValid():
        fx = ShapeFix_Shape(out)
        fx.Perform()
        fixed = fx.Shape()
        if BRepCheck_Analyzer(fixed).IsValid():          # only keep the repair when it really made the solid valid
            return fixed, True
    return out, False


def _gp_trsf(M):
    from OCP.gp import gp_Trsf, gp_Mat, gp_Vec
    t = gp_Trsf()
    R = M[:3, :3]
    t.SetValues(R[0, 0], R[0, 1], R[0, 2], M[0, 3], R[1, 0], R[1, 1], R[1, 2], M[1, 3], R[2, 0], R[2, 1], R[2, 2], M[2, 3])
    return t


def _shape_props(shape):
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g)
    c = g.CentreOfMass()
    bb = shape.bounding_box()
    return {"volume_mm3": g.Mass(), "centroid_mm": [c.X(), c.Y(), c.Z()],
            "bbox_mm": [[bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]]}



PMI_NOTE = "NOMINAL FROM CAD. TOLERANCE TBD: ISO 2768-m GENERAL TOLERANCE SHOWN AS A DEFAULT, NOT ENGINEER-SET. ENGINEER REVIEW REQUIRED"
NEEDS_ENGINEER = ["datums", "GD&T zones (position, flatness, runout)", "fits and tolerance classes for mating parts", "surface finish"]
# ISO 2768-1 class m, permissible deviation for linear sizes (mm): (over, up to, +-)
ISO2768_M = [(0.5, 3, 0.1), (3, 6, 0.1), (6, 30, 0.2), (30, 120, 0.3), (120, 400, 0.5), (400, 1000, 0.8), (1000, 2000, 1.2), (2000, 4000, 2.0)]


def iso2768_m(size_mm):
    """general linear tolerance (+-mm) for a nominal size under ISO 2768-m; None outside 0.5 to 4000 mm"""
    for lo, hi, t in ISO2768_M:
        if lo <= size_mm <= hi:
            return t
    return None


def pmi_candidates(shape, limit=24):
    """size dimensions worth carrying as semantic PMI: full cylinders (holes and bosses) as diameters. [(face, kind, value_mm)]"""
    from build123d import Shape
    out = []
    shape = shape if hasattr(shape, "faces") else Shape(shape)
    for f in shape.faces():
        if getattr(f.geom_type, "name", str(f.geom_type)) != "CYLINDER":
            continue
        rad = None
        for e in f.edges():
            if getattr(e.geom_type, "name", "") == "CIRCLE" and e.is_closed:
                rad = float(e.radius)
                break
        if rad and rad > 1e-6:
            out.append((f, "diameter", round(2 * rad, 4)))
    out.sort(key=lambda x: -x[2])
    return out[:limit]


def _add_pmi(st, dt, lab, shape):
    """attach AP242 semantic size dimensions (diameter) with a not-set tolerance note; returns [{kind, value_mm}]"""
    from OCP import XCAFDimTolObjects as X
    from OCP.XCAFDoc import XCAFDoc_Dimension
    from OCP.collections import Sequence_TDF_Label as Seq
    from OCP.TCollection import TCollection_HAsciiString as HS
    out = []
    for f, kind, val in pmi_candidates(shape):
        r = st.AddSubShape(lab, f.wrapped)
        ok, sub = r if isinstance(r, tuple) else (True, r)
        if not ok or sub.IsNull():
            continue
        obj = X.XCAFDimTolObjects_DimensionObject()
        obj.SetType(X.XCAFDimTolObjects_DimensionType.XCAFDimTolObjects_DimensionType_Size_Diameter)
        obj.SetValue(float(val))
        tol = iso2768_m(val)
        if tol is not None:
            obj.SetUpperTolValue(tol)
            obj.SetLowerTolValue(tol)
        obj.AddDescription(HS(PMI_NOTE), HS("note"))
        seq = Seq()
        seq.Append(sub)
        dl = dt.AddDimension()
        XCAFDoc_Dimension.Set_s(dl).SetObject(obj)
        dt.SetDimension(seq, Seq(), dl)
        if True:
            out.append({"kind": kind, "value_mm": val, "tol_pm_mm": tol, "tol_source": "ISO 2768-m default" if tol is not None else None, "note": PMI_NOTE})
    return out


def write_assembly(parts, path, name, joints=None, extra=None, sidecar=True):
    """parts: [{name, shape, M(4x4 world), material, meta{}, [assembly]}] -> STEP AP242 file (+ .nx.json). Returns a report."""
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.TCollection import TCollection_ExtendedString as ES, TCollection_HAsciiString as HS
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorType
    from OCP.TDataStd import TDataStd_Name, TDataStd_NamedData
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Controller
    from OCP.Interface import Interface_Static
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.TopLoc import TopLoc_Location

    STEPControl_Controller.Init_s()
    if not Interface_Static.SetCVal_s("write.step.schema", "AP242DIS"):
        raise RuntimeError("this OpenCASCADE build cannot write AP242")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    Interface_Static.SetCVal_s("write.step.assembly", "On")
    Interface_Static.SetCVal_s("write.step.product.name", part_name(name))
    doc = TDocStd_Document(ES("XmlOcaf"))
    XCAFApp_Application.GetApplication_s().NewDocument(ES("MDTV-XCAF"), doc)
    main = doc.Main()
    st, ct, mt = (XCAFDoc_DocumentTool.ShapeTool_s(main), XCAFDoc_DocumentTool.ColorTool_s(main),
                  XCAFDoc_DocumentTool.MaterialTool_s(main))
    dtool = XCAFDoc_DocumentTool.DimTolTool_s(main)

    def label_name(lab, nm):
        TDataStd_Name.Set_s(lab, ES(nm))

    root = st.NewShape()
    label_name(root, part_name(name))
    used, subs, report_parts = set(), {}, []
    for p in parts:
        nm = part_name(p["name"])
        base, k = nm, 2
        while nm in used:                    # NX needs unique part names in one assembly
            nm, k = f"{base}_{k}", k + 1
        used.add(nm)
        sh = p["shape"]
        # prototype in its own frame: the shape as given (already local); the world pose is the instance location
        cs, healed = _clean(sh)
        lab = st.AddShape(cs, False)
        label_name(lab, nm)
        pmi = _add_pmi(st, dtool, lab, cs) if p.get("pmi", True) else []
        mat = (p.get("material") or "").lower()
        r, g, b = p.get("color") or MATERIAL_RGB.get(mat, MATERIAL_RGB[""])
        ct.SetColor(lab, Quantity_Color(r, g, b, Quantity_TOC_RGB), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
        if mat:
            mt.SetMaterial(lab, HS(p["material"]), HS(""), float(DENSITY_G_CC.get(mat, 0.0)), HS("density"), HS("g/cm3"))
        nd = TDataStd_NamedData.Set_s(lab)
        meta = dict(p.get("meta") or {})
        if mat:
            meta["material"], meta["density_g_cc"] = p["material"], float(DENSITY_G_CC.get(mat, 0.0))
        nd.SetString(ES("phlasma_props"), ES(json.dumps(meta, default=str)))
        for kk, vv in meta.items():
            kk = part_name(kk)
            if isinstance(vv, bool):
                vv = str(vv)
            if isinstance(vv, (int, float)):
                nd.SetReal(ES(kk), float(vv))
            else:
                nd.SetString(ES(kk), ES(str(vv)[:240]))
        parent = root
        asm = p.get("assembly")
        if asm:
            if asm not in subs:
                subs[asm] = st.NewShape()
                label_name(subs[asm], part_name(asm))
                inst = st.AddComponent(root, subs[asm], TopLoc_Location())
                label_name(inst, part_name(asm))
            parent = subs[asm]
        inst = st.AddComponent(parent, lab, TopLoc_Location(_gp_trsf(np.asarray(p["M"], float))))
        label_name(inst, nm)
        ct.SetColor(inst, Quantity_Color(r, g, b, Quantity_TOC_RGB), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
        pr = _shape_props(sh)
        pr.update(name=nm, healed=healed, pmi=pmi, material=p.get("material") or "", world_M=np.asarray(p["M"]).round(9).tolist())
        report_parts.append(pr)
    st.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    for f in (w.SetNameMode, w.SetColorMode, w.SetPropsMode, w.SetMaterialMode, w.SetMetadataMode, w.SetDimTolMode):
        f(True)
    if not w.Transfer(doc, STEPControl_AsIs):
        raise RuntimeError("STEP transfer failed")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if not str(w.Write(path)).endswith("RetDone"):
        raise RuntimeError("STEP write failed")
    _stamp_header(path, name)
    rep = {"assembly": part_name(name), "step": os.path.basename(path), "schema": "AP242", "unit": "mm",
           "parts": report_parts, "joints": joints or [], "connectors": connectors(joints or []), **(extra or {}),
           "constraints": check_constraints([r["name"] for r in report_parts], joints or [], (extra or {}).get("mates", [])),
           "needs_engineer": NEEDS_ENGINEER, "not_in_step": ["joints", "connectors", "mates", "fits", "GD&T tolerance zones and datums", "engineer-set tolerances (the size dimensions carry the ISO 2768-m default only)", "validation properties are in this file only"]}
    if sidecar:
        side = os.path.splitext(path)[0] + ".nx.json"
        with open(side, "w") as f:
            json.dump(rep, f, indent=1)
        rep["sidecar"] = side
    return rep


def _stamp_header(path, name):
    """FILE_NAME header: say what wrote the file (OCC's default says 'Author' / 'Unknown')"""
    t = open(path, encoding="latin-1").read()
    t = re.sub(r"FILE_NAME\((.*?)\);", lambda m: "FILE_NAME('%s','%s',('PHLASMA'),('PHLASMA Studio'),'phlasma.cad.nx','OpenCASCADE','');"
               % (part_name(name), _now()), t, count=1, flags=re.S)
    open(path, "w", encoding="latin-1").write(t)


def _now():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def export_mech(mech, path, q=None):
    parts, joints, extra = from_mech(mech, q)
    return write_assembly(parts, path, mech.name, joints, extra)


def export_model(model, path):
    parts, joints, extra = from_model(model)
    return write_assembly(parts, path, model.name, joints, extra)


# ------------------------------------------------------------------------------------------------ reader
def read_assembly(path):
    """STEP (any NX / SolidWorks / OCC export) -> {"unit", "parts":[{name, path, shape, M, color, material, props}], "tree"}.
    Lengths are converted to mm by the reader. Instances of one product come back as separate parts with the same shape."""
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.TCollection import TCollection_ExtendedString as ES
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.STEPControl import STEPControl_Controller
    from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name
    from OCP.Quantity import Quantity_Color
    from OCP.XCAFDoc import XCAFDoc_ColorType
    from build123d import Shape

    if os.path.isfile(path) and (gone := dangling_refs(open(path, encoding="latin-1").read())):          # the kernel takes them for what they should be: most times an odd shape, now and then a segmentation fault
        raise BadJob(f"the STEP file is damaged: it refers to {', '.join(f'#{g}' for g in gone[:3])}, which {'is' if len(gone) == 1 else 'are'} not in it: {path}")
    STEPControl_Controller.Init_s()
    doc = TDocStd_Document(ES("XmlOcaf"))
    XCAFApp_Application.GetApplication_s().NewDocument(ES("MDTV-XCAF"), doc)
    r = STEPCAFControl_Reader()
    for f in (r.SetNameMode, r.SetColorMode, r.SetPropsMode, r.SetMatMode, r.SetMetaMode, r.SetGDTMode):
        f(True)
    if not str(r.ReadFile(path)).endswith("RetDone"):
        raise BadJob(f"cannot read STEP (cut short, or not a STEP file): {path}")
    if not r.Transfer(doc):
        raise ValueError(f"STEP transfer failed: {path}")
    main = doc.Main()
    st, ct, mt = (XCAFDoc_DocumentTool.ShapeTool_s(main), XCAFDoc_DocumentTool.ColorTool_s(main),
                  XCAFDoc_DocumentTool.MaterialTool_s(main))

    def nm(lab):
        a = TDataStd_Name()
        return a.Get().ToExtString() if lab.FindAttribute(TDataStd_Name.GetID_s(), a) else ""

    def color(shp):
        c = Quantity_Color()
        for t in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
            if ct.GetColor(shp, t, c):
                return (round(c.Red(), 4), round(c.Green(), 4), round(c.Blue(), 4))
        return None

    def props(lab):
        from OCP.TDataStd import TDataStd_NamedData
        a = TDataStd_NamedData()
        out = {}
        if lab.FindAttribute(TDataStd_NamedData.GetID_s(), a):
            try:                      # OCP cannot list a NamedData's keys, so the writer keeps one JSON string under a known key
                if a.HasString(ES("phlasma_props")):
                    out.update(json.loads(a.GetString(ES("phlasma_props")).ToExtString()))
            except Exception:
                pass
        return out

    parts, tree = [], []

    def walk(lab, M, trail, depth):
        ref = lab
        from OCP.TDF import TDF_Label
        if XCAFDoc_ShapeTool.IsReference_s(lab):
            ref = TDF_Label()
            XCAFDoc_ShapeTool.GetReferredShape_s(lab, ref)
        name = nm(lab) or nm(ref) or "unnamed"
        trail = trail + [name]
        if XCAFDoc_ShapeTool.IsAssembly_s(ref):
            tree.append({"path": "/".join(trail), "depth": depth, "kind": "assembly"})
            comps = TDF_LabelSequence()
            XCAFDoc_ShapeTool.GetComponents_s(ref, comps)
            for i in range(1, comps.Length() + 1):
                c = comps.Value(i)
                loc = XCAFDoc_ShapeTool.GetLocation_s(c)
                walk(c, M @ _loc_matrix(loc), trail, depth + 1)
        else:
            shp = XCAFDoc_ShapeTool.GetShape_s(ref)
            pr = props(ref)
            mname, dens = pr.get("material", ""), float(pr.get("density_g_cc", 0.0) or 0.0)
            parts.append({"name": name, "product": nm(ref), "path": "/".join(trail), "shape": Shape(shp), "M": M,
                          "color": color(XCAFDoc_ShapeTool.GetShape_s(lab)) or color(shp), "material": mname, "density_g_cc": dens, "props": pr})
            tree.append({"path": "/".join(trail), "depth": depth, "kind": "part"})

    free = TDF_LabelSequence()
    st.GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        walk(free.Value(i), np.eye(4), [], 0)
    pmi = []
    try:
        dt = XCAFDoc_DocumentTool.DimTolTool_s(main)
        labs = TDF_LabelSequence()
        dt.GetDimensionLabels(labs)
        from OCP.XCAFDoc import XCAFDoc_Dimension
        for i in range(1, labs.Length() + 1):
            if True:
                o = XCAFDoc_Dimension.Set_s(labs.Value(i)).GetObject()
                desc = [o.GetDescription(j).ToCString() for j in range(o.NbDescriptions())] if o.HasDescriptions() else []
                pmi.append({"type": str(o.GetType()).rsplit("_", 1)[-1], "value_mm": round(float(o.GetValue()), 4), "upper_tol_mm": round(float(o.GetUpperTolValue()), 4),
                            "lower_tol_mm": round(float(o.GetLowerTolValue()), 4), "descriptions": desc})
    except Exception as e:                       # PMI is a bonus on read; never fail the geometry for it
        pmi = [{"error": str(e)}]
    return {"unit": "mm", "parts": parts, "tree": tree, "pmi": pmi}


def _loc_matrix(loc):
    t = loc.Transformation()
    M = np.eye(4)
    for i in range(3):
        for j in range(3):
            M[i, j] = t.Value(i + 1, j + 1)
        M[i, 3] = t.Value(i + 1, 4)
    return M


# ------------------------------------------------------------------------------------------------ checker
def dangling_refs(txt):
    """[number] of the entities a STEP text refers to and does not hold. Words in quotes and comments don't count ("screw #10")"""
    t = re.sub(r"'(?:[^']|'')*'|/\*.*?\*/", "''", txt, flags=re.S)
    return sorted({int(n) for n in re.findall(r"#(\d+)", t)} - {int(n) for n in re.findall(r"#(\d+)\s*=", t)})


def part21_summary(path):
    """independent ISO 10303-21 parse (no OCC): header schema, entity count, dangling references, assembly structure"""
    txt = open(path, encoding="latin-1").read()
    m = re.search(r"FILE_SCHEMA\s*\(\((.*?)\)\)\s*;", txt, re.S)
    schema = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    data = txt.split("DATA;", 1)[1].rsplit("ENDSEC;", 1)[0] if "DATA;" in txt else ""
    ents = {}
    for em in re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|\Z)", data, re.S):
        ents[int(em.group(1))] = em.group(2)
    dangling = dangling_refs(txt)
    kinds = {}
    for body in ents.values():
        k = re.match(r"\s*\(?\s*([A-Z_0-9]+)", body)
        if k:
            kinds[k.group(1)] = kinds.get(k.group(1), 0) + 1
    names = [re.match(r"PRODUCT\s*\(\s*'([^']*)'", b).group(1) for b in ents.values() if re.match(r"\s*PRODUCT\s*\(\s*'", b)]
    units = set()
    for b in ents.values():
        if "GLOBAL_UNIT_ASSIGNED_CONTEXT" in b and "REPRESENTATION_CONTEXT" in b:     # geometric contexts only (not density units)
            gu = re.search(r"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(([^)]*)\)\s*\)", b)
            for r in re.findall(r"#(\d+)", gu.group(1) if gu else ""):
                u = ents.get(int(r), "")
                if "LENGTH_UNIT()" in u:
                    units.add("mm" if ".MILLI.,.METRE." in u else "m" if "SI_UNIT($,.METRE.)" in u else "cm" if ".CENTI." in u else "in" if "INCH" in u.upper() else "?")
    units = sorted(units)
    return {"ok_framing": txt.lstrip().startswith("ISO-10303-21;") and txt.rstrip().endswith("END-ISO-10303-21;"),
            "schema": schema, "is_ap242": SCHEMA_MARK in schema, "entities": len(ents), "dangling_refs": dangling[:10],
            "products": names, "units": units, "instances": kinds.get("NEXT_ASSEMBLY_USAGE_OCCURRENCE", 0),
            "colors": kinds.get("COLOUR_RGB", 0), "kinds": {k: kinds[k] for k in ("PRODUCT", "MANIFOLD_SOLID_BREP", "ADVANCED_BREP_SHAPE_REPRESENTATION",
                                                                               "SHELL_BASED_SURFACE_MODEL", "GEOMETRIC_CURVE_SET") if k in kinds}}


def check_step(path, source_parts=None, joints=None, mates=(), vol_tol=5e-3, pos_tol=1.0, nx_tol_mm=0.01):
    """what can be checked without NX. source_parts: the part dicts that were written, to compare after a re-read.
    Every item is {pass, ...}; "pass" overall is all of them. Items marked advisory never fail the file."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    res = {}
    s = part21_summary(path)
    res["part21"] = {"pass": s["ok_framing"] and not s["dangling_refs"], "entities": s["entities"], "dangling_refs": s["dangling_refs"]}
    res["schema"] = {"pass": s["is_ap242"], "schema": s["schema"]}
    res["units"] = {"pass": s["units"] == ["mm"], "units": s["units"]}
    try:
        a = read_assembly(path)
    except Exception as e:
        res["reread"] = {"pass": False, "error": str(e)}
        return _finish(res)
    ps = a["parts"]
    res["reread"] = {"pass": bool(ps), "parts": len(ps), "tree_nodes": len(a["tree"])}
    names = [p["name"] for p in ps]
    bad = [n for n in names if not n or n == "unnamed" or _BAD_NAME.search(n) or len(n) > 64 or not n.isascii()]
    res["names"] = {"pass": not bad and len(set(names)) == len(names), "bad": bad[:10],
                    "duplicates": sorted({n for n in names if names.count(n) > 1})[:10]}
    inval, empty, tols, open_ = [], [], [], []
    tolr = ShapeAnalysis_ShapeTolerance()
    for p in ps:
        sh = p["shape"]
        if not BRepCheck_Analyzer(sh.wrapped).IsValid():
            inval.append(p["name"])
        if _shape_props(sh)["volume_mm3"] <= 0:
            empty.append(p["name"])
        if not sh.solids():
            open_.append(p["name"])
        tols.append(tolr.Tolerance(sh.wrapped, 1))      # 1 = max tolerance
    res["solids"] = {"pass": not inval and not empty and not open_, "invalid": inval[:10], "no_volume": empty[:10], "no_solid": open_[:10]}
    res["tolerance"] = {"pass": True, "advisory": True, "max_mm": round(max(tols or [0.0]), 7), "nx_default_mm": nx_tol_mm,
                        "over_nx_default": [p["name"] for p, t in zip(ps, tols) if t > nx_tol_mm][:10],
                        "note": "NX sews to a distance tolerance (default about 0.01 mm metric); edges looser than that can import as sheets"}
    wrote = None
    sd0 = os.path.splitext(path)[0] + ".nx.json"
    if os.path.exists(sd0):
        try:
            wrote = sum(len(q.get("pmi", [])) for q in json.load(open(sd0)).get("parts", []))
        except Exception:
            wrote = None
    pm = a.get("pmi", [])
    untbd = [d for d in pm if not any("TBD" in x for x in d.get("descriptions", []))]
    geo = sorted({v for q in ps for _, _, v in pmi_candidates(q["shape"], limit=10 ** 6)})
    stale = [d["value_mm"] for d in pm if "value_mm" in d and not any(abs(d["value_mm"] - g) < 5e-3 for g in geo)]
    wrong_tol = [d["value_mm"] for d in pm if "upper_tol_mm" in d and iso2768_m(d["value_mm"]) is not None
                 and (abs(d["upper_tol_mm"] - iso2768_m(d["value_mm"])) > 1e-3 or abs(d["lower_tol_mm"] - iso2768_m(d["value_mm"])) > 1e-3)]
    res["pmi"] = {"pass": (wrote is None or len(pm) == wrote) and not untbd and not stale and not wrong_tol, "tolerance_not_default": wrong_tol[:10], "read": len(pm), "written": wrote, "without_tbd_note": len(untbd),
                  "not_in_geometry": stale[:10],
                  "note": "semantic size dimensions only, values nominal, tolerance TBD; GD&T zones and datums are not written; a real NX read of this PMI is unverified"}
    rig = [p["name"] for p in ps if abs(np.linalg.det(p["M"][:3, :3]) - 1.0) > 1e-6]
    res["placements"] = {"pass": not rig, "non_rigid": rig[:10]}
    side = os.path.splitext(path)[0] + ".nx.json"
    if source_parts is None and os.path.exists(side):
        res["sidecar"] = _against_sidecar(ps, side, vol_tol, nx_tol_mm)
    if joints is None and os.path.exists(side):
        try:
            sd = json.load(open(side))
            joints, mates = sd.get("joints", []), sd.get("mates", [])
        except Exception:
            joints = None
    if len(ps) > 1:
        res["constraints"] = check_constraints(names, joints if joints is not None else [], mates)
        if joints is None:
            res["constraints"]["why"] = "no <name>.nx.json next to the STEP: joints and mates are unknown. " + res["constraints"].get("why", "")
    if source_parts is not None:
        src = {part_name(p["name"]): p for p in source_parts}
        miss, drift, worst = [], [], 0.0
        for p in ps:
            q = src.get(p["name"])
            if q is None:
                miss.append(p["name"])
                continue
            sv = _shape_props(q["shape"])["volume_mm3"]
            v = _shape_props(p["shape"])["volume_mm3"]
            cm = _shape_props(p["shape"].moved(_loc_from(p["M"])))["centroid_mm"]
            cs = _shape_props(q["shape"].moved(_loc_from(np.asarray(q["M"], float))))["centroid_mm"]
            dv, dc = abs(v - sv) / max(sv, 1e-9), float(np.linalg.norm(np.array(cm) - cs))
            worst = max(worst, dv)
            if dv > vol_tol or dc > pos_tol:
                drift.append({"name": p["name"], "dvol_rel": dv, "dcentroid_mm": dc})
        gone = sorted(set(src) - {p["name"] for p in ps})
        res["roundtrip"] = {"pass": not miss and not gone and not drift, "missing_in_file": gone[:10], "unexpected": miss[:10], "drift": drift[:10],
                            "worst_volume_change_rel": worst, "note": "OpenCascade STEP write+read moves some lofted B-spline solids by up to ~0.3 % in volume (same with plain build123d export_step/import_step)"}
        colour = [p["name"] for p in ps if p["color"] is None]
        res["colors"] = {"pass": not colour, "uncoloured": colour[:10]}
    return _finish(res)


def _against_sidecar(ps, side, vol_tol, pos_tol_mm):
    """the STEP against the values written next to it when it was exported: the same parts, each with its volume and its place"""
    try:
        want = {q["name"]: q for q in json.load(open(side)).get("parts", [])}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return {"pass": False, "why": f"{os.path.basename(side)} cannot be read: {e}"}
    got = {p["name"]: p for p in ps}
    moved, resized = [], []
    for n in sorted(set(want) & set(got)):
        M, W = np.asarray(got[n]["M"], float), np.asarray(want[n].get("world_M", got[n]["M"]), float)
        if np.abs(M[:3, 3] - W[:3, 3]).max() > pos_tol_mm or np.abs(M[:3, :3] - W[:3, :3]).max() > 1e-4:
            moved.append({"name": n, "off_mm": round(float(np.linalg.norm(M[:3, 3] - W[:3, 3])), 4)})
        v, w = _shape_props(got[n]["shape"])["volume_mm3"], float(want[n].get("volume_mm3", 0.0))
        if w > 0 and abs(v - w) > vol_tol * w:
            resized.append({"name": n, "volume_mm3": round(v, 3), "recorded_mm3": round(w, 3)})
    gone, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
    return {"pass": not (moved or resized or gone or extra), "moved": moved[:10], "resized": resized[:10], "missing_in_file": gone[:10], "not_recorded": extra[:10]}


def _loc_from(M):
    import warnings
    from build123d import Location
    from scipy.spatial.transform import Rotation
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Location(tuple(M[:3, 3]), tuple(Rotation.from_matrix(M[:3, :3]).as_euler("xyz", degrees=True)))


def _finish(res):
    res["pass"] = all(v.get("pass", True) for k, v in res.items() if isinstance(v, dict) and not v.get("advisory"))
    return res
