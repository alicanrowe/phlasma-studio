"""Files of a finished `make` run: STEP, STL, GLB, DXF (flat parts), dimensioned drawing, sealed evidence record. Every exported shape is opened again and compared with the part
that was judged; a file that differs fails the run. Simulation only, nothing built."""
import json
import os
import re
import time

VOL_TOL = 1e-3        # MY CHOICE: 0.1 % of volume, far under what any geometry change would give, above the STEP writer's rounding
STL_TOL = 1e-2        # MY CHOICE: 1 %, the facets of round holes and fillets at the mesh settings below


def _row(name, value, limit, op, unit, method, plain):
    ok = value <= limit if op == "<=" else value >= limit
    return {"name": name, "value": float(value), "limit": float(limit), "op": op, "unit": unit, "ok": bool(ok), "margin": (limit / max(value, 1e-12)) if op == "<=" else value / max(limit, 1e-12),
            "required": 1.0, "source": "rule", "method": method, "assumes": None, "plain": plain}


def build(cand, params):
    from ..cad import features as FT
    r = FT.build(cand["design"], params)
    if not r["ok"]:
        raise RuntimeError(f"the winning design did not rebuild: {r['error']}")
    return r["solid"]


def _grams(g):
    from ..cad import deliver
    return deliver.weight(g / 1000)


def _slug(name):
    s = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(name or "part")).strip("-").lower()
    return s[:60] or "part"


def profile_axis(solid):
    """"x", "y" or "z" when the solid is one outline pushed straight along that axis and is thinner that way than both others, else None: such a part can be cut from sheet, whoever designed it"""
    bb = solid.bounding_box()
    size, c = [float(v) for v in bb.size], list(bb.center())
    i = min(range(3), key=lambda k: size[k])
    if size[i] >= 0.999 * min(size[k] for k in range(3) if k != i):
        return None
    from build123d import Plane, section
    lo, z = tuple(bb.min)[i], [float(k == i) for k in range(3)]
    for f in (0.03, 0.5, 0.97):                                   # the same area at three depths, and that area times the thickness is the volume
        o = list(c)
        o[i] = lo + f * size[i]
        a = section(solid, section_by=Plane(origin=tuple(o), x_dir=(0, 1, 0) if i == 0 else (1, 0, 0), z_dir=tuple(z))).area
        if abs(a * size[i] - solid.volume) > 2e-4 * solid.volume:
            return None
    return "xyz"[i]


def threads(cand, params):
    """every threaded hole of the design: [{"thread", "d", "count", "depth"}]. The holes are modelled at tapping-drill size, so the drawing has to say they are threaded"""
    from ..cad import features as FT
    from ..cad.design import _num
    P = {}
    for k, v in {**cand["design"].get("params", {}), **params}.items():
        try:
            P[k] = _num(v, {**P, "pi": 3.141592653589793})
        except Exception:  # noqa: BLE001 - not a number: no dimension of a hole depends on it
            continue

    def val(v):
        try:
            return round(_num(v[1:] if isinstance(v, str) and v.startswith("$") else v, {**P, "pi": 3.141592653589793}), 4)
        except Exception:  # noqa: BLE001
            return None
    feats, out = {f.get("id"): f for f in cand["design"]["features"]}, {}
    for f in feats.values():
        if f.get("thread") and not (f.get("skip_if") is not None and (val(f["skip_if"]) or 0) <= 0):
            out[f["id"]] = {"thread": str(f["thread"]), "d": val(f["d"]) if f.get("d") is not None else None, "count": 1, "depth": None if f.get("through") else val(f.get("depth"))}
    for f in feats.values():                                      # a pattern repeats its hole
        if f.get("of") in out and str(f.get("type", "")).startswith("pattern"):
            n = (val(f.get("nu", 1)) or 1) * (val(f.get("nv", 1)) or 1) if f["type"] == "pattern_rect" else (val(f.get("count", 1)) or 1)
            out[f["of"]]["count"] *= int(n)
    rows = list(out.values())
    if not rows:
        for i in (cand.get("interfaces") or {}).values():         # families say it on the interface
            if i.get("kind") == "bolt_pattern" and i.get("hole") == "tapped" and i.get("screw"):
                rows.append({"thread": i["screw"], "d": None, "count": int(val(i.get("count", 1)) or 1), "depth": None})
    drill = getattr(FT, "thread_drill", None)
    for r in rows:
        if r["d"] is None and drill:
            try:
                r["d"] = float(drill(r["thread"]))
            except Exception:  # noqa: BLE001 - no drill size known: the callout goes without it
                pass
    merged = {}
    for r in rows:
        k = (r["thread"], r["d"], r["depth"])
        merged[k] = {**r, "count": merged.get(k, {}).get("count", 0) + r["count"]}
    return list(merged.values())


def flat_dxf(solid, normal, path, material=None):
    """the cut outline of a flat part as true lines and arcs, with a cross for every hole too small to cut in this material (cad/blank.py). Returns the area inside the cut lines in mm2"""
    from ..cad import blank
    return blank.file(solid, normal, path, material)


def mesh_files(solid, stl, glb, material):
    import numpy as np
    import trimesh
    from ..cad._occ import write_stl
    m = write_stl(solid, stl)
    g = m.copy()
    g.apply_scale(1e-3)                                           # glTF: metres, Y up
    g.apply_transform(np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]]))
    metal = not any(w in str(material).lower() for w in ("pla", "petg", "abs", "nylon", "asa", "pa12", "pom"))
    g.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        name=str(material), baseColorFactor=[0.72, 0.74, 0.77, 1.0] if metal else [0.2, 0.22, 0.25, 1.0], metallicFactor=0.9 if metal else 0.0, roughnessFactor=0.35 if metal else 0.7))
    trimesh.Scene(g).export(glb)
    return m


def _pieces(text):
    """how many the title block asks for, in the request's own count; a left and a right one are two different parts"""
    from . import words as W
    n = W.quantity(text) or 1
    if any(w["kind"] == "left and right" for w in W.asks(text)):
        return f"{n // 2 or 1} as drawn, {n // 2 or 1} mirrored"
    return f"{n} piece{'s' if n != 1 else ''}"


def _wishes(text, spec, held, rooms):
    """what the request asks for that the model does not show, word for word, for whoever makes the part; and the kind of clearance the screw holes have"""
    from . import words as W
    out = [w for w in W.account(text, spec, held, rooms) if w["state"] == "drawing" and w["kind"] not in ("quantity", "left and right")]
    say = f" Asked for, not in the model: {'; '.join(dict.fromkeys(w['says'] if len(w['says']) <= 60 else w['words'] for w in out))}." if out else ""
    return say + "".join(f" {r['d_mm']:g} mm holes: {r['class']} clearance for {r['screw']}." for r in rooms)


def _turned(solid, spec):
    """is this a long round part, made on a lathe from bar? The same reading as the drawing's"""
    from ..cad import drawing as DW, sheet
    from . import timber
    return (spec.get("process") or "cnc") == "cnc" and not timber.sawn(spec) and sheet.look(solid, DW.holes(solid))[0] == "round"


def write_all(spec, cand, params, fin, out, log, screws=()):
    """-> ({kind: path}, {"rows": file check rows, "record_ok", "record_why", "clearances": words.clearances of the plain screw holes, "fits": tolerance classes on the sheet})
    screws: names of the screws that go through plain holes"""
    from build123d import Solid, export_step, import_step
    from ..cad import deliver as DL, drawing as DW, sheet_check as SC
    from . import workshop as WS
    solid = build(cand, params)
    name = _slug(spec.get("name"))
    p = lambda e: os.path.join(out, name + e)
    files, rows, rooms, held = {}, [], [], []
    solid.label = name
    vol, size = solid.volume, [float(v) for v in solid.bounding_box().size]

    export_step(solid, p(".step"))
    back = import_step(p(".step"))
    bs = [float(v) for v in back.bounding_box().size]
    rows.append(_row("delivered STEP file: volume against the judged part", abs(back.volume - vol) / vol, VOL_TOL, "<=", "fraction", "STEP written, opened again, volumes compared",
                     "Does the STEP file hold the same part that was judged?"))
    rows.append(_row("delivered STEP file: overall size against the judged part", max(abs(a - b) for a, b in zip(bs, size)), 0.01, "<=", "mm", "STEP written, opened again, bounding boxes compared",
                     "Is the part in the STEP file the same size?"))
    rows.append(_row("delivered STEP file: number of solid bodies", abs(len(back.solids()) - 1), 0, "<=", "bodies off one", "count of solids in the opened STEP", "Is it one solid body?"))
    files["step"] = p(".step")

    m = mesh_files(solid, p(".stl"), p(".glb"), spec.get("material"))
    if not m.is_watertight and len(back.solids()) == 1:           # OpenCascade leaves some fused solids open at every setting, and closes the same solid once it has been through the STEP file checked above
        m = mesh_files(back.solids()[0], p(".stl"), p(".glb"), spec.get("material"))
    import numpy as np
    from ..cad._occ import STL_STEPS
    loose = 0 if m.is_watertight else max(1, int((np.unique(m.edges_sorted, axis=0, return_counts=True)[1] != 2).sum()))
    rows.append(_row("delivered STL file: open edges", loose, 0, "<=", "edges", f"STL opened again; every edge has two triangles in a closed mesh; {len(STL_STEPS)} mesh settings are tried", "Is the STL a closed mesh?"))
    rows.append(_row("delivered STL file: volume against the judged part", abs(abs(m.volume) - vol) / vol, STL_TOL, "<=", "fraction", "STL opened again, volumes compared", "Does the STL hold the same part?"))
    files["stl"], files["glb"] = p(".stl"), p(".glb")

    flat, way = cand.get("flat") or ({"normal": profile_axis(solid)} if profile_axis(solid) else None), None
    if flat and not _turned(solid, spec):          # a spacer has a flat end too, but it comes off a lathe: an outline for a laser would send it to the wrong machine
        from ..cad.buildable import dxf_outline
        area = flat_dxf(solid, flat["normal"], p(".dxf"), spec.get("material"))
        poly = dxf_outline(p(".dxf"))
        rows.append(_row("delivered DXF file: cut area against the part's section", abs(poly.area - area) / area if poly is not None else 1.0, 5e-3, "<=", "fraction",
                         "DXF opened again, closed loops found, area compared with the solid's section", "Does the DXF outline match the part?"))
        files["dxf"] = p(".dxf")

    th = threads(cand, params)

    def right(read):
        """the sheet's reader measures between the ends of a size line: a diameter across a notched rim ends at the notches, and the 8 of "3/8-16" is no distance at all"""
        rounds = [2 * float(f.radius) for f in solid.faces() if f.geom_type.name == "CYLINDER"]
        names = [str(t["thread"]) for t in th]
        ok = lambda w: (m := re.fullmatch(r"\s*\u00d8\s?(\d+(?:\.\d+)?)\s*", w)) and any(abs(float(m[1]) - d) < 0.006 for d in rounds) or any(n in w and not re.search(r"\d", w.replace(n, "")) for n in names)
        return {**read, "wrong": [w for w in read["wrong"] if not ok(w)]}
    try:
        from . import words as W
        text = spec.get("text") or ""
        made = {**cand, "_at": params}
        q = WS.look(solid, spec, made, fin["mass_g"], th, flat)
        got, sc = WS.stock(solid, spec, q), WS.screws(spec, made, q, fin.get("rows"))
        tapped, tol = WS.callouts(spec, solid, q)
        gdt = WS.datums(solid, spec, made, q, tol)
        say, way = WS.note(spec, q, sc), q["way"]
        if q["sawn"]:          # a wooden part sawn from one board: its outline at full size, with a cross on every hole, to stick on the wood
            from ..cad import blank
            blank.pattern(solid, q["sawn"], p(".dxf"))
            files["dxf"] = p(".dxf")
        elif q["plate"]:          # an outline out of a plate, drilled across afterwards: the file to cut it from
            from ..cad.buildable import dxf_outline
            area = flat_dxf(solid, q["face"], p(".dxf"), spec.get("material"))
            poly = dxf_outline(p(".dxf"))
            rows.append(_row("delivered DXF file: cut area against the part's section", abs(poly.area - area) / area if poly is not None else 1.0, 5e-3, "<=", "fraction",
                             "DXF opened again, closed loops found, area compared with the solid's section", "Does the DXF outline match the part?"))
            files["dxf"] = p(".dxf")
        if q.get("blank"):          # a bent part is cut flat first: its cutting file, and the same flat pattern on the sheet
            from ..cad.buildable import dxf_outline
            from ..cad.unfold import write_flat
            write_flat(q["blank"], p(".dxf"), name=WS.title(spec))
            poly, area = dxf_outline(p(".dxf")), q["blank"]["flat_area"]
            rows.append(_row("delivered DXF file: cut area against the part's section", abs(poly.area - area) / area if poly is not None else 1.0, 5e-3, "<=", "fraction",
                             "DXF opened again, closed loops found, area compared with the solid unfolded", "Does the DXF outline match the part?"))
            files["dxf"] = p(".dxf")
        if any(w["kind"] == "finish" for w in W.asks(text)):          # the note below says which
            say = say.replace(", no coating", "")
        for t in th:          # a thread the holes themselves can't tell is said in words
            if t["d"] not in tapped:
                say += f" {t['count']} of the holes {'is' if t['count'] == 1 else 'are'} tapped {t['thread']}."
        drilled = {t["d"] for t in th if t["d"]}
        sizes = sorted({round(h["d"], 3) for h in q["stacks"] if not any(abs(h["d"] - d) < 0.02 for d in drilled)})
        rooms[:] = W.clearances(screws, [(d, sum(round(h["d"], 3) == d for h in q["stacks"])) for d in sizes])
        held[:] = [str(t["class"]) for t in tol if t.get("class")]
        for t in spec.get("outside_threads") or []:
            say += f" Cut thread {t['thread']} on the {t['major_mm']:g} mm round."
        meta = {**({"flat": q["blank"]} if q.get("blank") else {}), **({"grain": spec["grain"]} if spec.get("grain") else {}), "part": WS.title(spec), "material": WS.material(spec.get("material")), "thickness": got["sheet"], "quantity": _pieces(text), "finish": WS.finish(spec, q), "note": say + f" Weighs {_grams(fin['mass_g'])}." + _wishes(text, spec, held, rooms)}
        draw = lambda m: DW.sheet(solid if isinstance(solid, Solid) else solid.solids()[0], m["part"], p(".drawing.svg"), p(".drawing.dxf"), meta=m, tapped=tapped, gdt=gdt, main=WS.view(solid, spec, q))
        dj = draw(dict(meta))
        read, sent = right(SC.check(solid, p(".drawing.svg"))), []
        shaped = ("the rounded wall", "the sloped face", "the rounded edge", "the cone", "a free-form face", "a sloped face")
        if read["missing"] and not read["wrong"] and (len(read["missing"]) > 8 or all(w.startswith(shaped) for w in read["missing"])):          # the teeth of a rack, or notches all round a ring, have no room for sizes of their own: the sheet says where their shape is. Over 8 faces: MY CHOICE
            dj = draw({**meta, "free": True})
            with open(p(".drawing.svg"), encoding="utf-8") as f:
                told = SC.read(f.read())["free"]
            read = right(SC.check(solid, p(".drawing.svg")))
            sent = read["missing"] if told and (len(read["missing"]) > 8 or all(w.startswith(shaped) for w in read["missing"])) else []
        dj["threads"] = th
        dj["complete"] = read
        with open(p(".drawing.json"), "w") as f:
            json.dump(dj, f, indent=1, default=float)
        files["drawing_svg"], files["drawing_dxf"] = p(".drawing.svg"), p(".drawing.dxf")
        rows.append(_row("drawing: overall size against the part", max(abs(a - b) for a, b in zip(dj["size_mm"], size)), 0.01, "<=", "mm", "sizes printed on the sheet compared with the solid", "Does the drawing show the right size?"))
        rows.append(_row("drawing: faces of the part no size fixes", (0 if sent else len(read["missing"])) + len(read["wrong"]), 0, "<=", "faces",
                         f"the finished sheet is read back: every one of the {read['faces']} faces of the solid must follow from the sizes, diameters, radii and depths printed on it" + (f"; open: {'; '.join([*read['missing'], *read['wrong']][:4])}" if read["missing"] or read["wrong"] else ""),
                         "Can the part be made from the drawing alone?"))
        if sent:
            rows[-1]["warning"] = f"the drawing alone is not enough: {len(sent)} curved or slanting faces have no size on it ({sent[0]}{', and others' if sent[1:] else ''}), and the sheet sends the reader to the STEP file for them"
        todo = WS.steps(spec, made, q, got, sc)
        DL.lists(out, WS.buy(spec, q, got, sc), todo)
        from . import pattern_pdf, timber
        if q["sawn"] and timber.sawn(spec):          # the same pattern on home paper
            try:
                pattern_pdf.write(solid, q["sawn"], spec, got, todo, out)
            except Exception as e:  # noqa: BLE001 - the DXF pattern is there, and the part is no worse for it
                log("pattern_error", "warn", error=f"{type(e).__name__}: {e}")
    except Exception as e:  # noqa: BLE001 - a hidden-line failure is a missing drawing, and a missing drawing is a failed row
        log("drawing_error", "error", error=f"{type(e).__name__}: {e}")
        rows.append(_row("drawing written", 0.0, 1.0, ">=", "pass", f"cad/drawing.py raised {type(e).__name__}: {str(e)[:120]}", "Was the drawing made?"))

    rec, ok, why = seal_record(spec, cand, params, fin, rows, files, out)
    files["record"] = rec
    log("files", written=sorted(files), record_ok=ok)
    return files, {"rows": rows, "record_ok": ok, "record_why": why, "clearances": rooms, "fits": held, "way": way}


def _verify_kind(r, src):
    """a judge row as an `imported` check: the number and its limit, or 1 against 1 for a pass/fail row"""
    num = all(isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool) and abs(r[k]) < 1e300 for k in ("value", "limit")) and r.get("op") in ("<=", ">=")
    if num:
        says = r["value"] <= r["limit"] if r["op"] == "<=" else r["value"] >= r["limit"]
        num = says == r["ok"]                                     # the pass flag wins: a row that failed for another reason must not read as passed
    v = {"value": float(r["value"]), "limit": float(r["limit"]), "op": r["op"], "unit": r.get("unit") or ""} if num else {"value": 1.0 if r["ok"] else 0.0, "limit": 1.0, "op": ">=", "unit": "pass"}
    return {"kind": "imported", **v, "from": src, "this_run": True, "method": r.get("method") or "request judge", **({"assumes": str(r["assumes"])} if r.get("assumes") else {})}


def seal_record(spec, cand, params, fin, extra_rows, files, out):
    """the same evidence record, seal and offline verification (with re-run) the other verbs use. -> (path, accepted, why not)"""
    import shutil
    from ..assure import verbs as Av
    from ..cad import evidence as Ev
    from ..core.jobs import run_verb
    from .run import _finite
    work = os.path.join(out, "record")
    os.makedirs(work, exist_ok=True)

    def dump(name, obj):
        with open(os.path.join(work, name), "w") as f:
            json.dump(_finite(obj), f, indent=1, default=str)
        return name
    names = [dump("spec.json", spec), dump("design.json", {"candidate": cand["id"], "family": cand.get("family"), "params": params, "design": cand["design"], "interfaces": cand.get("interfaces")}),
             dump("judge.json", {"mass_g": fin["mass_g"], "rows": fin["rows"], "detail": fin.get("detail")}), dump("file_checks.json", extra_rows)]
    for k in ("step", "stl", "dxf", "drawing_svg"):
        if files.get(k):
            shutil.copy(files[k], work)
            names.append(os.path.basename(files[k]))
    reqs = [{"id": f"R{i + 1}", "text": r["name"], "source": {"stated": "stated in the request", "assumed": "assumed, see spec.json", "rule": "design rule", "fact": "stated in the request (second, independent reading)"}.get(r.get("source"), r.get("source")),
             "plain": r.get("plain") or r["name"], "verify": _verify_kind(r, src)} for i, (r, src) in enumerate([(r, "judge.json (this run)") for r in fin["rows"]] + [(r, "file_checks.json (this run)") for r in extra_rows])]
    job = {"design": {"name": spec.get("name") or "part", "revision": "r1", "date": time.strftime("%Y-%m-%d"), "note": "simulation only; nothing built, tested or ordered", "request": spec.get("text")},
           "data_class": "public-unclassified", "requirements": reqs, "inputs": names}
    dump("evidence.job.json", job)
    rec = Ev.build(job, work)
    dump("evidence_record.json", rec)
    a = [run_verb("assure", "seal", Av.seal, {"record": os.path.join(work, "evidence_record.json"), "signer": "phlasma", "_dir": out}, os.path.join(out, "seal"), echo=False)]
    sealed = os.path.join(out, "seal", "sealed_record.json")
    a.append(run_verb("assure", "verify", Av.verify, {"record": sealed, "base": work, "rerun": True, "_dir": out}, os.path.join(out, "verify"), echo=False))
    bad = [f"{r['verb']} {r['status']}: {r.get('error') or r.get('failed_checks')}" for r in a if r["status"] != "ok"]
    if rec["status"] != "verified":
        bad.append(f"record status is {rec['status']}: " + ", ".join(q["text"] for q in rec["requirements"] if q["status"] not in ("verified_imported", "verified_simulated")))
    return sealed, not bad, "; ".join(bad)
