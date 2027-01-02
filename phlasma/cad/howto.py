"""Verb `howto`: a finished part -> how to make it. Cut files for a flat or bent sheet part, a 3-axis milling program when cam3d_auto's own replay passes, the print file for a part designed to be
printed, or a refusal that names the spots no cutter gets at. Simulation only: nothing here has been cut, milled or printed.

Job: {"run": a folder `phlasma cad make` wrote (make.json) } or {"step": file, "material": key of request/matdb.py, "process": "cnc"|"laser"|"sheet"|"fdm"}, and, if wanted, "controller" (cam_posts), "crib" (tools as in cam3d),
"minutes" (time limit for the 3-axis plan, default 15), "k_factor" (bent sheet, default 0.4).
Writes <out>/howto.json and the files it names; the part, its checks and its status are never touched:
  {"result": "laser"|"saw"|"turn"|"bend"|"cnc3"|"print"|"refused", "headline", "why": [sentence], "machine": {"name", "source"}, "tools": [{"name", "source"}], "sources": [..], "assumes": [..], "by_hand": [what is left to do], "files": [{path, name, group, label, about}],
   "spots": [{"text", "at": [x, y, z] in the STEP's frame, "needs_d_mm", "needs_reach_mm"}], "suggest": [..],
   "start": {"name", "spec"} the first row of the shopping list, "steps": [the run's own list of work, where the whole part is made by it], "setups": [see `setups`], "also": "cnc3" when a milling program can be asked for as a second choice ("way": "cnc3"), "tried": [{"way", "ok", "why"}], "label"}

Order: a part asked for in a filament is printed. A bent one is unfolded (unfold.py) and cut flat. A flat one goes to the laser if the vendor rules in buildable_rules.json (metal) or the replay of laser_p3 (acrylic, plywood) pass; the
holes a laser may not cut (narrower than the sheet is thick, countersunk, part way) are drilled after. Wood in one thickness is sawn and drilled, a round part is turned: both by the list of work that came with the part (todo.json), so there
is one list. A part that is round all the way also gets lathe programs (turn.py) when they pass their own replay. Everything else goes to cam3d_auto, without the round holes its cutters can't get to: those are drilled.
"refused" has a `because`: "unreachable" (proved for this cutter set), "planner" (a program was tried and did not pass its own replay), "time", "no_data" (no cutting data with a source) or "shape" (a sheet part that will not unfold)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from ..core.jobs import BadJob

LABEL = "simulation only: nothing has been cut, milled or printed"
SFM = 0.3048                                                        # m/min in one surface foot per minute
UPENN = "University of Pennsylvania MEAM.Design, Carbide End Mills, medesign.seas.upenn.edu/index.php/Guides/FeedsAndSpeeds (read 2 Jan 2027)"
UFL = "University of Florida EML2322L, Drilling Speeds and Feeds, Tables 1 and 2 (HSS drills; x 2.5 for carbide), web.mae.ufl.edu/designlab (read 2 Jan 2027)"
ROUTER = "Solid Carbide Router Bits Speeds And Feeds Chart, hardwood, low end, 18,000 rpm, cdn.shopify.com/s/files/1/0067/9129/9145/files/ (read 2 Jan 2027)"
HARDWOOD = ((2.0, 3.175, 4.0, 6.0, 6.35, 8.0, 9.35, 10.0, 12.0, 12.7), (0.038, 0.076, 0.102, 0.220, 0.229, 0.310, 0.381, 0.400, 0.460, 0.483))      # cutter mm, mm per tooth
ROUTER_RPM = 18000.0
VENDOR = "SendCutSend's published limits, read December 2026"
# group -> surface speed of a carbide mill and of an HSS drill in ft/min, chip load against aluminium's in the same table, share of this planner's depth per pass (OURS: no source gives one for these tools)
CUT = {"aluminium": (600, 250, 1.0, 1.0, UPENN), "plastic": (600, 250, 1.0, 1.0, UPENN + "; the drill speed is aluminium's, ours"), "brass": (300, 250, 1.0, 1.0, UPENN), "mild steel": (250, 100, 1.0, 0.5, UPENN),
       "bronze": (250, 100, 1.0, 0.5, UFL), "medium steel": (150, 60, 1.0, 0.5, UFL), "stainless steel": (200, 20, 0.5, 0.5, UPENN), "titanium": (150, 20, 0.5, 0.5, UPENN)}
GROUP = {"6061_T6": "aluminium", "5052_H32": "aluminium", "7075_T6": "aluminium", "6082_T6": "aluminium", "6063_T6": "aluminium", "304_annealed": "stainless steel", "316_annealed": "stainless steel", "304L_annealed": "stainless steel", "316L_annealed": "stainless steel", "1018_cold_drawn": "mild steel", "A36": "mild steel", "A1008_CS": "mild steel",
         "galvanised_CS": "mild steel", "S235": "mild steel", "S355": "mild steel", "C45": "medium steel", "4140_annealed": "medium steel", "brass_C360": "brass", "bronze_C932": "bronze", "Ti_6Al_4V": "titanium", "delrin": "plastic", "POM_C": "plastic",
         "acrylic_cast": "plastic", "birch_ply": "wood", **{k: "wood" for k in ("white_oak", "red_oak", "ash", "walnut", "hard_maple", "cherry", "beech", "yellow_pine", "white_pine")}}
GROUP.update({k: g for g, ks in {
    "aluminium": ("al_2024_t3_sheet", "al_2024_t351_plate", "al_7075_t651", "al_7075_t73", "al_6061_t651", "al_6061_t4", "al_5083_h111", "al_5083_h116", "al_5754_h22", "al_5754_h111", "al_3003_h14", "al_6060_t66", "al_6060_t6", "al_6005a_t6", "al_6026_t9", "al_2011_t3", "al_mic6", "al_5083_cast_plate"),
    "stainless steel": ("303", "409", "410", "420", "430"), "mild steel": ("S275JR", "A572_50", "DC01", "1018_hot_rolled", "EN1A", "12L14", "S420MC", "Corten"), "medium steel": ("EN8", "1045", "4130", "8620", "51CrV4"), "brass": ("brass_c260_annealed", "brass_c260_half_hard", "brass_cw614n_soft", "brass_cw614n_r430", "brass_c353_annealed", "brass_c353_half_hard", "brass_c464_annealed", "brass_c464_half_hard"),
    "bronze": ("bronze_c954", "bronze_c510_annealed", "bronze_c510_half_hard", "bronze_c544_annealed", "bronze_c544_hard", "bronze_cusn12_cc483k", "bronze_cusn8_annealed"), "titanium": ("ti_grade2", "ti_6al4v_eli_grade23"),
    "plastic": ("pa6_extruded", "pa66_extruded", "pa6g_cast", "pa6g_oil", "nylon_mos2", "polycarbonate_sheet", "hdpe", "uhmwpe", "pp_homopolymer", "pvc_type1", "abs_sheet", "pet_p"),
    "wood": ("yellow_poplar", "douglas_fir", "western_redcedar", "red_maple", "yellow_birch", "hickory", "basswood", "mahogany", "teak", "sitka_spruce", "western_hemlock", "black_locust")}.items() for k in ks})
SHOP = {"6061_T6": "6061", "5052_H32": "5052", "304_annealed": "304", "A36": "A36"}          # material key -> name in buildable_rules.json
# "From thick 20mm basswood and 25mm acrylic to fine fabrics": the maker's claim, xtool.com/pages/xtool-p3-the-flagship-80w-co2-laser-cutter (read 2 Jan 2027). The basswood figure is used for plywood, which xTool gives no figure for
P3_MM = {"acrylic_cast": ("cast acrylic", 25.0), "birch_ply": ("birch plywood", 20.0)}
NOT_STOCKED = ("no stock list for material", " is not stocked at ")       # check_flat's words for "this vendor does not carry it": another shop may
MAX_SPOTS = 12


def crib_for(material, inch=False):
    """(crib for cam3d_auto, share of the depth per pass, group, where the speeds come from) or None when no source gives speeds for this material"""
    from .cam3d_auto import default_crib
    g = GROUP.get(material)
    if g is None:
        return None
    if g == "wood":
        import numpy as np
        out = []
        for t in default_crib(inch):
            if t["kind"] == "drill":                                # no drill speed for wood with a source: the holes are milled
                continue
            full = 0.008 * t["d"] if t["d"] < 6 else 0.05           # what default_crib gives a short cutter; a long one gets a share of it
            chip = float(np.interp(t["d"], *HARDWOOD)) * min(1.0, t["d"] / 2.0)
            out.append({**t, "vc_m_min": 2000.0, "max_rpm": ROUTER_RPM, "fz_mm": round(chip * t["fz_mm"] / full, 5)})
        return out, 1.0, g, ROUTER
    mill, drill, chip, share, src = CUT[g]
    out = []
    for t in default_crib(inch):
        t = dict(t)
        if t["kind"] == "drill":
            t["vc_m_min"] = round(min(t["vc_m_min"], drill * SFM), 1)
            t["fn_mm"] = round(min(t["fn_mm"], 0.016 * t["d"]), 4)       # Table 2's low end: 0.002 in a turn at 1/8 in
        else:
            t["vc_m_min"] = round(min(200.0, mill * SFM), 1)
            t["fz_mm"] = round(chip * t["fz_mm"], 5)
        out.append(t)
    return out, share, g, src


# ---------------------------------------------------------------- the part

def read(job):
    """job -> {"step", "stl", "dxf", "material", "process", "title", "threads", "fits", "asked"}"""
    base = job.get("_dir", ".")
    if isinstance(job.get("run"), str):
        root = os.path.join(base, job["run"])
        doc = job.get("_doc")                                       # cad make hands its record over before make.json is written
        if doc is None:
            try:
                with open(os.path.join(root, "make.json"), encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError) as e:
                raise BadJob(f"howto: no readable make.json in {root}: {e}") from None
        if doc.get("status") != "verified":
            raise BadJob(f"howto: that run is {doc.get('status')!r}, not verified, so there is no part to make")
        at = lambda k: next((p for p in ((doc.get("files") or {}).get(k), os.path.join(root, os.path.basename((doc.get("files") or {}).get(k) or "-"))) if p and os.path.isfile(p)), None)
        spec = doc.get("spec") or {}
        p = {k: at(k) for k in ("step", "stl", "dxf")}
        if p["step"] is None:
            raise BadJob("howto: the run has no STEP file (a generator's part with files of its own is not covered yet)")
        th = doc.get("threads")
        if th is None:                                              # a run from before make.json listed them
            try:
                with open(os.path.splitext(p["step"])[0] + ".drawing.json", encoding="utf-8") as f:
                    th = json.load(f).get("threads") or []
            except (OSError, ValueError):
                th = []
        fits = [{"d": i.get("d_mm"), "fit": i["fit"]} for i in spec.get("interfaces") or [] if i.get("fit") in ("H7", "press")]
        return {**p, "material": spec.get("material"), "process": doc.get("process") or spec.get("process") or "cnc", "title": spec.get("name") or "part", "threads": th, "fits": fits, "run": True, "m": {"spec": spec}, "root": root, "inch": spec.get("grid") == "in",
                "way": (doc.get("way") or {}).get("way"), "asked": not any(a.get("key") == "process" for a in doc.get("assumed") or [] if isinstance(a, dict))}
    if not isinstance(job.get("step"), str):
        raise BadJob('howto: give "run", a folder of `phlasma cad make`, or "step" and "material"')
    p = os.path.join(base, job["step"])
    if not os.path.isfile(p):
        raise BadJob(f"howto: no file {p}")
    return {"step": p, "stl": None, "dxf": None, "material": job.get("material"), "process": job.get("process") or "cnc", "title": os.path.splitext(os.path.basename(p))[0], "threads": [], "fits": [], "asked": bool(job.get("process"))}


def plain(key):
    """the material's name as the drawing and the window say it"""
    from ..request.workshop import material
    return material(key)


def _mm(v):
    return f"{float(v):.2f}".rstrip("0").rstrip(".")


def _file(path, out, group, label, about):
    return {"path": os.path.relpath(path, out), "name": os.path.basename(path), "group": group, "label": label, "about": about}


def _shop_list(p, name):
    """buy.json or todo.json as the run has it"""
    try:
        with open(os.path.join(p["root"], name + ".json"), encoding="utf-8") as f:
            return json.load(f) or []
    except (KeyError, OSError, ValueError):
        return []


def workshop(p, solid):
    """(facts, stock, steps) of request/workshop.py, which writes the shopping list and the list of work of every run: one source for all three"""
    from ..request import workshop as WS
    from ..request.files import profile_axis
    from ..request.matdb import MATERIALS
    spec = {**((p.get("m") or {}).get("spec") or {"material": p["material"]}), "process": p["process"]}
    cand, ax = {"design": {"features": []}}, profile_axis(solid)
    q = WS.look(solid, spec, cand, solid.volume * MATERIALS[p["material"]]["rho"] / 1000.0, p["threads"], {"normal": ax} if ax else None)
    got = WS.stock(solid, spec, q)
    return q, got, lambda: WS.steps(spec, cand, q, got, [])


def start(p, got):
    """what the part is cut from: the first row of its shopping list"""
    row = next(iter(_shop_list(p, "buy")), None)
    return {"name": row["name"], "spec": row["spec"]} if row else {"name": f"{got['shape'].capitalize()}, {plain(p['material'])}", "spec": got["say"]}


def after(p, way):
    """what is left to do by hand after the cut"""
    out = [f"Tap {t.get('count', 1)} hole{'s' * (t.get('count', 1) > 1)} {t['thread']}" + (f", {_mm(t['depth'])} mm deep" if t.get("depth") else "") + (f". The file makes the hole at {_mm(t['d'])} mm, the tapping drill size." if t.get("d") else ".") for t in p["threads"]]
    out += [f"The {_mm(f['d'])} mm hole has a {f['fit']} fit. The {'laser' if way != 'cnc3' else 'program'} is not proved to hold that: have it reamed or bored to size." for f in p["fits"] if f.get("d")]
    return out


# ---------------------------------------------------------------- ways

def by_printer(p, out):
    if not p["stl"]:
        from build123d import import_step
        from ._occ import write_stl
        p["stl"] = os.path.join(out, "part.stl")
        write_stl(import_step(p["step"]), p["stl"])
    import trimesh
    m = trimesh.load(p["stl"])
    size = " x ".join(_mm(v) for v in m.extents)
    if not m.is_watertight:
        return {"ok": False, "why": ["The mesh has open edges."]}
    dst = os.path.join(out, "print.stl")
    if os.path.abspath(p["stl"]) != os.path.abspath(dst):
        shutil.copyfile(p["stl"], dst)
    return {"ok": True, "result": "print", "headline": f"Print it in {plain(p['material'])}.", "why": [f"The mesh is closed and {size} mm, so the printer needs at least that much room."], "machine": {"name": "Filament printer", "source": "assumed"},
            "tools": [], "assumes": ["Which way up it prints was not worked out. It is weaker across its layers than along them."], "files": [_file(dst, out, "print", "STL for a 3D printer", "The part itself, in mm. Open it in your printer's slicer.")], "by_hand": after(p, "print")}


def grain(p):
    if GROUP.get(p["material"]) == "wood" and p["material"] != "birch_ply" and p.get("run"):
        from ..request import timber
        return [f"Run the grain {timber.grain_words((p.get('m') or {}).get('spec') or {'material': p['material']})}." + (" The strength check counted on that direction." if ((p.get("m") or {}).get("spec") or {}).get("loads") else "")]
    if p["material"] == "birch_ply":
        return ["Cut it from a sheet or glued-up block of plywood with its layers flat on the table."]
    return []


def _shop(p, dxf, t, out, step=True):
    """the vendor's rules on a cut file -> (problems that stop a laser, what only this vendor lacks, warnings)"""
    from . import buildable as B
    rules = B.load_rules()
    mat = SHOP.get(p["material"], p["material"])
    inch = min(rules["sheet"]["stock_in"].get(mat, []) or [t / 25.4], key=lambda s: abs(s * 25.4 - t))
    if abs(inch * 25.4 - t) > 0.05:
        inch = t / 25.4
    r = B.check_flat({"file": dxf, "material": mat, "stock_in": inch, **({"step": p["step"]} if step else {})}, rules)
    bad = [x for x in r["problems"] if not any(w in x for w in NOT_STOCKED)]
    return bad, [x for x in r["problems"] if x not in bad], r["warnings"]


def thicker(material, t):
    """the next thicker sheet of it on the vendor's list, mm, or None"""
    from . import buildable as B
    return min((round(25.4 * s, 2) for s in B.load_rules()["sheet"]["stock_in"].get(SHOP.get(material, material), []) if 25.4 * s > t), default=None)


def thickest(material):
    """the thickest sheet of it the vendor cuts, mm; for a material it does not list, the thickest of any"""
    from . import buildable as B
    have = B.load_rules()["sheet"]["stock_in"]
    return round(25.4 * max(have.get(SHOP.get(material, material)) or [s for v in have.values() for s in v]), 2)


def _sheet_cut(p, src, t, out, bent=None, whole=True):
    """`whole`: the file makes every hole, so its area can be held against the solid's"""
    from ..request.ways import carried
    who = carried(p["material"], t)          # no route is given that no cutting service's own list carries, unless a laser is what was asked for
    if who is None and not (p["process"] == "laser" and p["asked"]) and bent is None:
        return {"ok": False, "why": [f"No cutting service's list read here has {_mm(t)} mm {plain(p['material'])} for a laser."]} if t <= thickest(p["material"]) + 0.05 else {"ok": False, "why": [f"{_mm(t)} mm is thicker than any sheet of it on the cutting service's list, which ends at {_mm(thickest(p['material']))} mm."]}
    if who is None and t > thickest(p["material"]) + 0.05:
        return {"ok": False, "why": [f"{_mm(t)} mm is thicker than any sheet of it on the cutting service's list, which ends at {_mm(thickest(p['material']))} mm."]}
    bad, lacks, warn = _shop(p, src, t, out, step=bent is None and whole)
    if bad:
        return {"ok": False, "why": bad}
    dst = os.path.join(out, "cut.dxf")
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copyfile(src, dst)
    what = f"{_mm(t)} mm {plain(p['material'])}"
    ass = ["The outline is the finished size. The shop allows for the width of its own cut."]
    if who is None:
        more = thicker(p["material"], t)
        ass.append(f"SendCutSend does not list {what}. Ask a shop that stocks it" + (f", or ask for the part again at {_mm(more)} mm, the next thicker sheet it lists." if more else "."))
    return {"ok": True, "result": "bend" if bent else "laser", "headline": f"Laser cut it from {what}" + (", then bend it." if bent else "."), "why": ["Every wall and hole passes the cutting rules."], "machine": {"name": "Metal-cutting laser at a cutting service", "source": who} if who else {"name": "Laser or waterjet at a shop that stocks it", "source": "not on a list read here, so ask"}, "tools": [],
            "assumes": ass, "stock_checked": who is not None, "warnings": warn, "by_hand": after(p, "laser"), "files": [_file(dst, out, "cut", "DXF cutting file", "The outline at full size, in mm." + (" Bend lines are on their own layer and are not cut." if bent else ""))]}


THICKEST = 25.4          # mm of metal this looks at a laser or a waterjet for (ours): the thickest sheet on the vendor's list is 19 mm


def by_laser(p, out, solid):
    from . import blank
    size = dict(zip("xyz", (float(v) for v in solid.bounding_box().size)))
    ax = min(size, key=size.get)
    got = blank.of(solid, [ax]) if size[ax] < 0.999 * sorted(size.values())[1] else None
    if got is None:
        return {"ok": False, "why": ["It is not one outline straight through the sheet."]}
    t, later = got["t"], blank.drilled(got, p["material"])
    if p["material"] not in P3_MM and GROUP.get(p["material"]) in (None, "plastic", "wood"):
        return {"ok": False, "why": [f"There are no laser rules here for {plain(p['material'])}."]}
    if p["material"] not in P3_MM and t > THICKEST:
        return {"ok": False, "why": [f"{_mm(t)} mm is thicker than any sheet of it on the cutting service's list, which ends at {_mm(thickest(p['material']))} mm." if t > thickest(p["material"]) else f"{_mm(t)} mm is thicker than this looks for a laser or a waterjet."]}
    src = os.path.join(out, "outline.dxf")
    blank.file(solid, ax, src, p["material"])
    if p["material"] in P3_MM:
        r = _by_p3(p, out, src, t)
    else:
        r = _sheet_cut(p, src, t, out, whole=not later)
        os.remove(src)
    if not r["ok"]:
        return r
    q, stock, steps = workshop(p, solid)
    todo = [str(x) for x in _shop_list(p, "todo")]
    small = [h for h in later if blank.along(h, ax) and h["through"]]
    r.update(start=start(p, stock), steps=todo if todo and "Cut the outline" in " ".join(todo) and (not small or any(" the file marks" in x for x in todo)) else steps(), by_hand=[])
    if later:
        n = len(later)
        ds = sorted({round(h["d"], 2) for h in later})
        what = f"the {n} holes" if len(ds) > 1 and n > 1 else f"{n} holes of {_mm(ds[0])} mm" if n > 1 else f"the {_mm(ds[0])} mm hole"
        r["headline"] = r["headline"].replace("Laser cut it from", "Laser cut the outline from").rstrip(".") + f", then drill {what}."
        least = blank.least_hole(p["material"], t)
        r["why"] = ([f"{'They are' if len(small) > 1 else 'It is'} narrower than the sheet is thick, and the cutting service cuts no hole under {_mm(least)} mm in a sheet {_mm(t)} mm thick."] if small and least else []) + ["A waterjet can cut the outline just as well."] * (p["material"] not in P3_MM)
        if small and p["material"] not in P3_MM:
            r["files"][0]["about"] += f" {'A cross marks' if len(small) == 1 else f'{len(small)} crosses mark'} where to drill. {'It is' if len(small) == 1 else 'They are'} on a layer of their own, which is not cut."
    if GROUP.get(p["material"]) not in ("wood",) and p["material"] not in P3_MM:
        r["also"] = "cnc3"
    return r


DEEP_HOLE = 12.0          # hole diameters an ordinary drill reaches, as in cam3d_auto.default_crib


def by_saw(p, out, solid):
    """wood in one thickness: the run's own list of work, and its outline as a pattern"""
    from . import blank
    got = blank.of(solid)
    if got is None:
        return {"ok": False, "why": ["It is not one outline straight through a board: it has a pocket or a step."]}
    q, stock, steps = workshop(p, solid)
    dst = os.path.join(out, "pattern.dxf")
    blank.pattern(solid, got, dst)
    todo = [str(x) for x in _shop_list(p, "todo")]
    ply, t = p["material"] == "birch_ply", got["t"]
    far = [h for h in got["holes"] if h["len"] > DEEP_HOLE * h["d"]]
    return {"ok": True, "result": "saw", "headline": f"Saw it from {'plywood' if ply else 'a board'}" + (", then drill the holes." if len(got["holes"]) > 1 else ", then drill the hole." if got["holes"] else "."),
            "why": [f"It is one outline straight through {_mm(t)} mm of {_low(plain(p['material']))}."] + ([f"The hole{'s are' if len(far) > 1 else ' is'} {_mm(max(h['len'] for h in far))} mm deep. That takes a long drill bit, and a drill press or a guide to keep it straight."] if far else []),
            "machine": None, "tools": [], "start": start(p, stock), "steps": todo or steps(), "by_hand": [], "assumes": ["The pattern is the finished size. Leave room for the saw beside the line."],
            "files": [_file(dst, out, "cut", "DXF pattern", "The outline at full size, in mm, to print and stick on the wood as a pattern to saw along." + (" Dashed lines show where the holes run." if any(not blank.along(h, got["axis"]) for h in got["holes"]) else ""))]}


def by_bench(p, out, solid, failed):
    """wood with a step or a pocket that no router program was found for: the run's own list of work, sawn first and finished by hand. Not when a cutter was proved to have no way in"""
    if any(f.get("spots") for f in failed) or len(solid.shells()) > 1:
        return {"ok": False, "why": ["Part of it can't be got at from outside."]}
    q, stock, steps = workshop(p, solid)
    todo = [str(x) for x in _shop_list(p, "todo")] or steps()
    if not any("router and a chisel" in x for x in todo):
        return {"ok": False, "why": ["Its list of work has no steps for the bench."]}
    dst = os.path.join(out, "part.step")
    shutil.copyfile(p["step"], dst)
    return {"ok": True, "result": "saw", "headline": "Saw the outline from a board, then cut the rest with a router and a chisel.", "why": ["It has a step or a pocket, so sawing alone doesn't finish it."], "machine": None, "tools": [], "start": start(p, stock), "steps": todo, "by_hand": [],
            "assumes": ["No program for a router table was found, so this is work by hand. It was not simulated."], "files": [_file(dst, out, "send", "STEP solid", "The part itself, in mm. Work from the drawing.")]}


def _low(t):
    return t if t[:1].isdigit() or t[1:2].isupper() else t[:1].lower() + t[1:]


def by_lathe(p, out, solid):
    """a round part: the run's own list of work"""
    q, stock, steps = workshop(p, solid)
    if stock["shape"] != "round bar" or not q["round"]:
        return {"ok": False, "why": ["It is not round all the way along."]}
    dst = os.path.join(out, "part.step")
    shutil.copyfile(p["step"], dst)
    return {"ok": True, "result": "turn", "headline": "Turn it on a lathe from round bar.", "why": ["It is round all the way along."], "machine": None, "tools": [], "start": start(p, stock), "steps": [str(x) for x in _shop_list(p, "todo")] or steps(), "by_hand": [],
            "assumes": ["No lathe program is made here. A shop works from the drawing and the solid."], "files": [_file(dst, out, "send", "STEP solid", "The part itself, in mm. Send it with the drawing.")]}


def _by_p3(p, out, src, t):
    from . import laser_p3 as L
    name, most = P3_MM[p["material"]]
    if t > most:
        return {"ok": False, "why": [f"{_mm(t)} mm is over the {most:g} mm the maker claims for the xTool P3"]}
    d = os.path.join(out, "laser")
    try:
        r = L.laser_p3({"material": name, "thickness_mm": t, "sheet": {"w_mm": L.BED[0], "h_mm": L.BED[1]}, "parts": [{"name": "part", "file": os.path.abspath(src)}]}, d, lambda *a, **k: None)
    except BadJob as e:
        return {"ok": False, "why": [str(e).removeprefix("laser_p3: ")]}
    bad = [k for k, c in r["checks"].items() if not c["pass"]]
    if bad:
        return {"ok": False, "why": ["the laser file fails its own re-reading: " + ", ".join(bad)]}
    o = r["outputs"]
    return {"ok": True, "result": "laser", "headline": f"Laser cut it from {_mm(t)} mm {name}.", "why": ["The cut file was read back and frees the right part."], "machine": {"name": "xTool P3 laser cutter", "source": "assumed; bed size from xTool's support page, updated 21 Dec 2026"}, "tools": [], "stock_checked": False, "warnings": [],
            "assumes": [f"The cut is {r['metrics']['kerf_mm']:g} mm wide, the size of the laser spot. Cut a test piece and measure it first.", "The file allows for that width already, so leave Kerf Offset in xTool Studio at 0."], "by_hand": after(p, "laser"),
            "files": [_file(o["svg_1"], out, "cut", "SVG cutting file", "For xTool Studio, at full size, with the cut width allowed for."), _file(o["dxf_1"], out, "more", "DXF cutting file", "The same paths as DXF."), _file(o["cut_sheet"], out, "more", "Cut sheet", "Order of the cuts, settings with a source, and what to test first.")]}


def by_bending(p, out, solid, k):
    from . import sheetmetal as SM, unfold as U
    r = U.unfold(solid, k=k)
    if not r["ok"]:
        return {"ok": False, "why": [f"It does not unfold to one flat sheet: {r['reason']}."]}
    t = float(r["thickness"])
    if not r["bends"]:
        return by_laser(p, out, solid)
    bad = []
    need, why = SM.min_radius(p["material"].replace("_", "-"), t)
    for b in r["bends"]:
        if b["r_inner"] < need - 1e-3:
            bad.append(f"a bend has an inside radius of {_mm(b['r_inner'])} mm, needs {_mm(need)}: {why}")
    bad += near_bends(r, t)
    if bad:
        return {"ok": False, "why": list(dict.fromkeys(bad))}
    src = os.path.join(out, "cut.dxf")
    U.write_flat(r, src, os.path.join(out, "cut.svg"), p["title"])
    g = _sheet_cut(p, src, t, out, bent=r)
    if not g["ok"]:
        os.remove(src)
        os.remove(os.path.join(out, "cut.svg"))
        return g
    say = "; ".join(f"{b['dir']} {b['angle_deg']:g} degrees, inside radius {_mm(b['r_inner'])} mm" for b in r["bends"])
    g["why"].append(f"{len(r['bends'])} bend{'s' * (len(r['bends']) > 1)}: {say}.")
    g["assumes"].append(f"The flat length uses a K-factor of {k:g}. Send the shop the STEP file too, so it can use its own.")
    g["assumes"].append("Whether a bending machine can reach every bend was not checked.")
    g["files"].append(_file(os.path.join(out, "cut.svg"), out, "more", "SVG flat pattern", "The flat sheet with its bend lines, to look at."))
    return g


def near_bends(r, t):
    """openings of a flat pattern too close to a bend: fold.NEAR_T thicknesses from where the bend starts, as fold.py asks"""
    import numpy as np
    from shapely.geometry import LineString, Polygon
    from .fold import NEAR_T
    poly, out = r["polygon"], []
    rings = [Polygon(h) for g in ([poly] if poly.geom_type == "Polygon" else poly.geoms) for h in g.interiors]
    for i, b in enumerate(r["bends"], 1):
        half = 0.5 * np.radians(abs(b["angle_deg"])) * (b["r_inner"] + r["k"] * t)
        line = LineString(b["line"])
        for h in rings:
            gap = h.distance(line) - half
            if gap < NEAR_T * t - 1e-3:
                out.append(f"a hole lies {_mm(max(gap, 0))} mm from the start of bend {i}, needs {_mm(NEAR_T * t)}, or it pulls out of round")
    return out


# ---------------------------------------------------------------- milling

CHILD = """import json, os, sys, threading, time
up = os.getppid()
def watch():
    while os.getppid() == up:
        time.sleep(0.5)
    os._exit(1)
threading.Thread(target=watch, daemon=True).start()
from phlasma.cad.cam3d_auto import cam3d_auto
def log(ev, *a, **k):
    print('@' + json.dumps({'ev': ev, **k}, default=str), flush=True)
r = cam3d_auto(json.load(open(sys.argv[1])), sys.argv[2], log)
json.dump({'outputs': r['outputs'], 'checks': {k: bool(c['pass']) for k, c in r['checks'].items()}, 'metrics': r['metrics']}, open(sys.argv[3], 'w'), default=str)
"""


def _run_auto(job, out, minutes, log):
    """cam3d_auto in a process of its own, so that a plan that takes too long can be stopped; it ends by itself when this process is gone -> (report | None, error | None)"""
    os.makedirs(out, exist_ok=True)
    jp, rp = os.path.join(out, "auto_job.json"), os.path.join(out, "auto_result.json")
    with open(jp, "w") as f:
        json.dump(job, f)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([root, os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)}
    with tempfile.TemporaryFile("w+") as err:
        q = subprocess.Popen([sys.executable, "-c", CHILD, jp, out, rp], env=env, stdout=subprocess.PIPE, stderr=err, text=True)
        late = threading.Event()
        timer = threading.Timer(60.0 * minutes, lambda: (late.set(), q.kill()))
        timer.start()
        try:
            for line in q.stdout:
                if not line.startswith("@"):
                    continue
                e = json.loads(line[1:])
                if e["ev"] == "cam3d_auto_round":
                    n = e.get("islands", 0)
                    log("progress", text="The program passes its simulated cut." if not n and not e.get("failed") else f"Try {e['round'] + 1} leaves {n} place{'s' * (n != 1)} uncut. Adding cutters." if n else f"Try {e['round'] + 1} failed a check. Changing the plan.")
            q.wait()
        finally:
            timer.cancel()
            if q.poll() is None:
                q.kill()
                q.wait()
        if late.is_set():
            return None, "time"
        err.seek(0)
        said = err.read()
    os.remove(jp)
    if q.returncode == -9:
        return None, "killed"
    if q.returncode or not os.path.exists(rp):
        return None, (said.strip().splitlines() or ["no output"])[-1]
    with open(rp) as f:
        r = json.load(f)
    os.remove(rp)
    return r, None


def _back(stl, rotate):
    """places in cam3d's frame (turned, XY centre 0, top Z0) -> places in the STEP's own frame"""
    import numpy as np
    import trimesh
    from scipy.spatial.transform import Rotation
    V = trimesh.load(stl).vertices
    R = np.eye(3)
    for a, deg in rotate or []:
        R = Rotation.from_euler(a, deg, degrees=True).as_matrix() @ R
    W = V @ R.T
    lo, hi = W.min(0), W.max(0)
    s = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2]])
    return lambda at: [round(float(x), 2) for x in R.T @ (np.asarray(at, float) + s)]


KIND = {"sharp_internal_corner": ("sharp inside corner", "A round cutter leaves metal in a sharp inside corner."), "wall_hidden": ("hidden place", "No straight cutter gets to a hidden place from any side."),
        "tool_too_big": ("narrow place", "The thinnest cutter is too thick for a narrow place."), "too_deep": ("deep narrow place", "The cutters thin enough for a deep narrow place are too short.")}


def _round(f):
    """what a face belongs to, where a word for it is safe: "round hole 5 mm across", else None"""
    from build123d import GeomType
    if f.geom_type != GeomType.CYLINDER:
        return None
    a = f.axis_of_rotation
    if a is None or f.radius is None:
        return None
    p = f.position_at(0.5, 0.5)
    n, d = f.normal_at(p), p - a.position
    d = d - a.direction * d.dot(a.direction)
    return f"round hole {_mm(2 * f.radius)} mm across" if n.dot(d) < 0 else None


def spots(rep, back, solid=None):
    """[{"text", "kind", "at", ...}] of what no cutter gets at, in the STEP's frame. Places of one kind on one face are one spot; corners are counted one by one"""
    from build123d import Vertex
    faces, out, seen = list(solid.faces()) if solid is not None else [], [], set()
    for c in rep.get("impossible") or []:
        name, _ = KIND.get(c["cause"], ("place", ""))
        at, of = back(c["at"]), None
        if faces and c["cause"] != "sharp_internal_corner":
            near = min(range(len(faces)), key=lambda i: faces[i].distance_to(Vertex(*at)))
            if (c["cause"], near) in seen:
                continue
            seen.add((c["cause"], near))
            try:
                of = _round(faces[near])
            except Exception:  # noqa: BLE001 - a word for the face is a help, not a need
                of = None
        need = ""
        if c["cause"] == "too_deep":
            need = f" It takes {_mm(c['needs_reach_mm'])} mm of reach with a cutter of at most {_mm(c['needs_d_mm'])} mm."
        elif c.get("needs_d_mm"):
            need = f" It takes a cutter of {_mm(c['needs_d_mm'])} mm or less; the thinnest here is {_mm(c['smallest_in_crib_mm'])} mm."
        out.append({"kind": name, "feature": of, "at": at, "text": f"{name[:1].upper() + name[1:]}{' in a ' + of if of else ''}.{need}", "needs_d_mm": c.get("needs_d_mm"), "needs_reach_mm": c.get("needs_reach_mm")})
    return out


def tool_name(n):
    """default_crib's "flat 1.5 neck" -> "1.5 mm flat end mill, long neck" """
    w = n.split(" ", 2)
    if len(w) < 2 or w[0] not in ("flat", "ball", "drill"):
        return n
    return f"{w[1]} mm " + {"flat": "flat end mill", "ball": "ball end mill", "drill": "drill"}[w[0]] + (", " + {"neck": "long neck", "long": "long flutes", "extra long": "extra long flutes"}.get(w[2], w[2]) if len(w) > 2 else "")


def _count(S):
    """"8 sharp inside corners and 1 hidden place" """
    n = {}
    for s in S:
        n[s["kind"]] = n.get(s["kind"], 0) + 1
    if not n:
        return "part of it"
    w = [f"{k} {name}{'s' * (k > 1)}" for name, k in n.items()]
    return w[0] if len(w) == 1 else ", ".join(w[:-1]) + " and " + w[-1]


def block(run, volume):
    """what has to lie on the table before program 1, from cam3d's report of the run: {"size_mm", "waste", "text"} or None"""
    first = (run.get("setups") or [run])[0]
    size = [float(x) for x in re.findall(r"[\d.]+", str(first.get("stock", "")).split("mm")[0])]
    if len(size) != 3 or min(size) <= 0:
        return None
    waste = 1 - volume / (size[0] * size[1] * size[2])
    text = f"Start from a block of {' x '.join(_mm(x) for x in size)} mm. Zero in each program is the middle of the part in x and y, and its finished top in z."
    return {"size_mm": size, "waste": round(waste, 3), "text": text + (f" {100 * waste:.0f} % of the block becomes chips." if waste > 0.8 else "")}


def by_mill(p, out, solid, controller, crib, minutes, log):
    """a 3-axis program; round holes its cutters can't get down are taken out of it and drilled by hand, never called out of reach"""
    from . import blank, howto_setups as HS
    from .drawing import holes
    from .sheet import _stacks
    hs = [h for h in _stacks([h for h in holes(solid) if h["kind"] == "hole"], solid) if h["d"] <= blank.CHUCK]
    first = hs if GROUP.get(p["material"]) == "wood" else []          # no drill speed for wood with a source
    for which in ([first, hs] if hs and not first else [first]):
        filled, done = HS.plug(solid, which)
        if which and not done:
            break
        r = _mill(p, out, filled, done, controller, crib, minutes, log)
        if r["ok"] or not any("round hole" in (x.get("feature") or "") for x in r.get("spots") or []):
            return r
        log("progress", text="A hole is out of a cutter's reach. Leaving it to a drill, and trying again.")
    return r


def _mill(p, out, solid, drilled, controller, crib, minutes, log):
    from . import howto_setups as HS
    got = crib_for(p["material"], p.get("inch"))
    if got is None:
        return {"ok": False, "because": "no_data", "why": [f"There are no milling speeds with a source here for {plain(p['material'])}."]}
    tools, share, group, src = got
    wood = group == "wood"
    from . import cam_posts as posts
    if controller not in posts.CONTROLLERS:
        raise BadJob(f"howto: unknown controller {controller}; have {sorted(posts.CONTROLLERS)}")
    d = os.path.join(out, "mill")
    shutil.rmtree(d, ignore_errors=True)
    q, stock, _ = workshop(p, solid)
    step, stl = p["step"], p["stl"]
    if drilled:
        from build123d import export_step
        from ._occ import write_stl
        step, stl = os.path.join(out, "without-holes.step"), os.path.join(out, "without-holes.stl")
        export_step(solid, step)
        write_stl(solid, stl)
    give = HS.stock_for({**stock, "_material": p["material"]}, solid, (q["flat"] or {}).get("normal"))
    r, err = _run_auto({"mesh": os.path.abspath(step), "stock": give, "controller": controller, "crib": crib or tools, "stepdown_share": share}, d, minutes, log)
    if r is None:
        shutil.rmtree(d, ignore_errors=True)
        if err == "time":
            return {"ok": False, "because": "time", "why": [f"The plan was not finished after {minutes:g} minutes."]}
        return {"ok": False, "because": "planner", "why": ["The planner was stopped from outside, most often because the computer ran out of memory. Close other programs and try again." if err == "killed" else "The planner stopped with an error."], "error": err}
    o = r["outputs"]
    with open(o["auto_report"]) as f:
        rep = json.load(f)
    with open(o["job"]) as f:
        plan = json.load(f)
    if not stl:
        from ._occ import write_stl
        stl = p["stl"] = os.path.join(out, "part.stl")
        write_stl(solid, stl)
    if all(r["checks"].values()):
        nc = [v for k, v in sorted(o.items()) if isinstance(v, str) and os.path.splitext(v)[1].lower() in (".nc", ".ngc", ".tap", ".gcode", ".h", ".mpf", ".cnc", ".eia", ".min", ".txt", ".sbp") and os.path.isfile(v)]
        if not nc:
            return {"ok": False, "because": "planner", "why": ["The plan passed but wrote no program"]}
        used = {str(k["tool"]) for s in plan["setups"] for k in s["ops"]}
        names = [n for i, n in rep["tools"].items() if str(i) in used] or list(rep["tools"].values())
        n = len(plan["setups"])
        with open(o["report"]) as f:
            blank = block(json.load(f), solid.volume)
        label = {str(i): (n_ if crib else tool_name(n_)) for i, n_ in rep["tools"].items()}
        sets = HS.describe(plan, stl, {t["id"]: label.get(str(t["id"]), f"cutter {t['id']}") for t in plan["tools"]})
        named = []
        for i, v in enumerate(nc):                                # a program for each setup, under the name of its side
            side = sets[i]["name"] if len(nc) == n else f"Program {i + 1}"
            to = os.path.join(os.path.dirname(v), side.lower().replace(" ", "-") + os.path.splitext(v)[1])
            os.replace(v, to)
            named.append((side, to))
        ends = f", then drill {'the hole' if len(drilled) == 1 else f'{len(drilled)} holes'}" if drilled else ""
        return {"ok": True, "result": "cnc3", "headline": f"Mill it on a 3-axis machine, in {n} setup{'s' * (n > 1)}{ends}.", "why": [f"The simulated cut leaves at most {plan['sim']['leftover_limit_mm']:g} mm extra and cuts at most {plan['sim']['gouge_tol_mm']:g} mm too deep."],
                "machine": {"name": f"3-axis {'router' if wood else 'mill'}, {posts.CONTROLLERS[controller]['name']} code, spindle to {18000 if wood else 24000:,} rpm", "source": "assumed"}, "tools": [{"name": n_ if crib else tool_name(n_), "source": "given" if crib else "assumed"} for n_ in names], "by_hand": HS.drill_lines(drilled) + after(p, "cnc3") + grain(p), "setups": sets, "start": start(p, stock), "block": blank, "warnings": [],
                "assumes": [*([blank["text"]] if blank else []), "The cutters are your own list." if crib else "The cutters, their lengths and the holder are assumed.", *([] if crib else [f"Speeds are for {group}, from a published chart. Start slower."]),
                            "Nothing holds the part in the simulation. Clamps, cutter bending and setting it up again between sides were not checked.", *(["Each pass takes half the depth used for aluminium, our own choice."] if share < 1 else [])],
                "sources": [] if crib else [f"speeds for {group}: {src}"],
                "files": [*(_file(v, out, "cut", f"{side}, G-code", f"For a 3-axis mill that reads {posts.CONTROLLERS[controller]['name']} code. Run it in your machine's own simulator first.") for side, v in named),
                          _file(o["job"], out, "more", "Milling plan", "Setups, cutters and passes, to change and run again with `phlasma cad cam3d`.")]}
    S = spots(rep, _back(stl, plan.get("rotate")), solid)
    for f in ([v for v in o.values() if isinstance(v, str) and os.path.isfile(v) and os.path.splitext(v)[1].lower() not in (".json",)]):
        os.remove(f)                                              # a program that did not pass is not left lying about
    if rep["result"] == "impossible" and S:
        return {"ok": False, "because": "unreachable", "spots": S, "why": list(dict.fromkeys(KIND[c["cause"]][1] for c in rep["impossible"] if c["cause"] in KIND))}
    failed = [k for k, c in r["checks"].items() if not c and k not in ("result", "every_feature_has_a_cutter")]
    home = _back(p["stl"], plan.get("rotate"))
    for a in [home(a) for a in rep.get("left_by_the_planner") or []][:8]:             # a cutter gets there, the program did not
        S.append({"kind": "place left uncut", "feature": None, "at": a, "text": f"The simulated cut leaves metal at x {_mm(a[0])}, y {_mm(a[1])}, z {_mm(a[2])} mm.", "needs_d_mm": None, "needs_reach_mm": None})
    return {"ok": False, "because": "planner", "spots": S, "failed_checks": failed, "why": ["A program was tried and failed its simulated cut. That is a limit of this planner, not proof that the part can't be milled."]}


# ---------------------------------------------------------------- round parts

def on_a_lathe(p, out, solid, controller, minutes, log):
    """lathe programs for a part that is round all the way (turn.py)"""
    from . import turn as lathe
    try:
        _, o, w, part, _ = lathe.prepare(solid)
    except lathe.No as e:
        return {"ok": False, "because": "shape", "why": [e.text]}
    import numpy as np
    Z = lathe.cylinders(part)
    threads, rest = [], []
    for t in p["threads"]:                                          # the record gives a size and no place: a round face of that size on the axis is the one
        r, outside = float(t.get("d") or 0) / 2, bool(t.get("outside"))
        hit = [(a, b) for a, b, q, out_ in Z if abs(q - r) < 0.02 and out_ == outside]
        if r and len(hit) == t.get("count", 1):
            for a, b in hit:
                at = o + 0.5 * (a + b) * w + r * lathe.across(w)
                threads.append({"thread": t["thread"], "outside": outside, "at": [float(x) for x in at], "length_mm": float(t["depth"]) if t.get("depth") and float(t["depth"]) < b - a - 0.05 else None})
        else:
            rest.append(t)
    step = os.path.join(out, "turn", "part.step")
    os.makedirs(os.path.dirname(step), exist_ok=True)
    shutil.copyfile(p["step"], step)
    job = {"step": step, "material": p["material"], "threads": threads, "minutes": minutes, "title": p.get("title") or "PART", **({"bar_mm": p["bar_mm"]} if p.get("bar_mm") else {})}
    lathe.turn(job, os.path.join(out, "turn"), log)
    with open(os.path.join(out, "turn", "turn.json"), encoding="utf-8") as f:
        d = json.load(f)
    if d["result"] != "turn":
        kind = {"unreachable": "no tool gets there", "not_round": "not round", "thread": "thread", "holding": "holding"}.get(d["because"], "lathe")
        return {"ok": False, "because": {"size": "unreachable", "holding": "unreachable", "thread": "unreachable", "not_round": "shape"}.get(d["because"], d["because"]), "why": [d["headline"], *d["why"]], "lathe": True,
                "spots": [{**s, "kind": kind} for s in d["spots"]]}
    c = "fanuc_lathe" if controller.startswith(("fanuc", "haas")) else "linuxcnc"
    F = [_file(os.path.join(out, "turn", f["path"]), out, "cut", f"Lathe program, side {f['setup']}", f"{f['name']} code. {d['setups'][f['setup'] - 1]['text']}") for f in d["files"] if f["controller"] == c]
    F += [_file(os.path.join(out, "turn", f["path"]), out, "cut", f"The same for a {f['name']}, side {f['setup']}", f"{f['name']} code.") for f in d["files"] if f["controller"] != c]
    F.append(_file(step, out, "model", "STEP file", "The part itself, for the shop or their own CAM."))
    return {"ok": True, "result": "turn", "headline": d["headline"], "why": [s["text"] for s in d["setups"]] + d["why"], "machine": d["machine"], "tools": [{"name": f"T{t['no']}: {t['name']}", "source": "assumed"} for t in d["tools"]], "sources": d["sources"], "assumes": d["assumes"],
            "minutes_cutting": d["minutes_cutting"], "bar_mm": d["bar_mm"], "front": d["front"], "by_hand": d["by_hand"] + after({**p, "threads": rest}, "cnc3"), "files": F}


# ---------------------------------------------------------------- the answer

def turned(solid):
    """is every face round about one common line, or flat across it? Then a lathe makes it"""
    from build123d import GeomType
    line = None

    def off(p):
        d = p - line.position
        return (d - line.direction * d.dot(line.direction)).length

    for f in sorted(solid.faces(), key=lambda f: f.geom_type == GeomType.PLANE):
        if f.geom_type == GeomType.PLANE:
            if line is None or abs(f.normal_at().dot(line.direction)) < 1 - 1e-6 or any(e.geom_type != GeomType.CIRCLE or off(e.arc_center) > 1e-4 for e in f.edges()):
                return False
            continue
        if f.geom_type not in (GeomType.CYLINDER, GeomType.CONE, GeomType.TORUS):
            return False
        a = f.axis_of_rotation
        if a is None or line is not None and (abs(a.direction.dot(line.direction)) < 1 - 1e-6 or off(a.position) > 1e-4):
            return False
        line = line or a
    return line is not None


def round_part(solid):
    from .turn import find_axis
    try:
        a = find_axis(solid.solids()[0]) if len(solid.solids()) == 1 else None
    except Exception:  # noqa: BLE001 - a face the axis finder can't read is not a round one
        return False
    return a is not None and not a[2]


def suggest(p, last, solid=None):
    """what to do instead of milling it"""
    plastic = (GROUP.get(p["material"]) == "plastic")
    if GROUP.get(p["material"]) == "wood":
        return ["Ask for the part again in one thickness, with no pocket, so that it can be sawn from a board or a sheet.", "A joiner can make it from the drawing in several pieces, glued together. Each joint then has to be as strong as the wood round it, and that was not checked."]
    out = []
    if solid is not None and round_part(solid):
        out.append("It is round about one line, so a shop with a lathe may still turn it from the STEP file with tools this planner doesn't have.")
    if any(s["kind"] == "sharp inside corner" for s in last.get("spots") or []):
        out.append("Ask for the part again with rounded inside corners, if nothing square has to fit in them.")
    if not plastic and p["material"] and GROUP.get(p["material"]):
        out.append(f"A metal printing service can build it from the STEP file. Ask it for the strength of its own metal: the checks here used {plain(p['material'])}.")
    out.append("To print it in plastic, ask for the part again and name the plastic, such as PETG. It is weaker, so the strength has to be checked again.")
    return out


def howto(job, out, log, **opts):
    """verb: a finished part (a `cad make` folder, or a STEP and its material) -> how to make it: laser files for a flat or bent sheet part, lathe programs for a round one, a 3-axis program that passed its own replay, a print file, or a refusal that names the spots no cutter reaches (simulation only, nothing made)"""
    from .generator_contract import only_keys
    only_keys("howto", job, {"way", "run", "step", "material", "process", "controller", "crib", "minutes", "k_factor"})
    from build123d import import_step
    t0, p = time.time(), read(job)
    os.makedirs(out, exist_ok=True)
    minutes = float(job.get("minutes", 15))
    if not minutes > 0:
        raise BadJob("howto: minutes must be over 0")
    from ..request.matdb import MATERIALS
    if p["material"] not in MATERIALS:
        raise BadJob(f"howto: unknown material {p['material']!r}; have {sorted(MATERIALS)}")
    if os.path.exists(os.path.join(out, "howto.json")):
        os.remove(os.path.join(out, "howto.json"))                  # an old answer may not stand for a run that is stopped half way
    solid, tried, failed = import_step(p["step"]), [], []
    if p["process"] == "fdm" or MATERIALS[p["material"]]["family"] == "printed":
        ways = [("print", lambda: by_printer(p, out))]
    elif p["process"] == "sheet":
        ways = [("bend", lambda: by_bending(p, out, solid, float(job.get("k_factor", 0.4))))]
    else:
        ways = [("laser", lambda: by_laser(p, out, solid)), ("cnc3", lambda: by_mill(p, out, solid, job.get("controller", "linuxcnc"), job.get("crib"), minutes, log))]
        def lathe(steps=False):
            """a program that passed its own replay, and beside it the part's own list of work; or the list alone where no program came out of it"""
            r = on_a_lathe({**p, "bar_mm": workshop(p, solid)[1].get("d")} if round_part(solid) else p, out, solid, job.get("controller", "linuxcnc"), minutes, log) if round_part(solid) else {"ok": False, "why": ["It is not round all the way along."]}
            own = by_lathe(p, out, solid) if steps else {"ok": False}
            if not own["ok"] or job.get("way") == "turn" and not r["ok"]:
                return r
            return {**r, "start": own["start"]} if r["ok"] else {**own, "assumes": [*own["assumes"], *r["why"][:1]]}
        if job.get("way") == "cnc3":                                # asked for as the second choice
            ways = ways[1:]
        elif job.get("way") == "turn":
            ways = [("turn", lambda: lathe(steps=True))]
        elif GROUP.get(p["material"]) == "wood":
            ways.insert(1, ("saw", lambda: by_saw(p, out, solid)))
            ways.append(("bench", lambda: by_bench(p, out, solid, failed)))
        elif p["process"] == "cnc" and not job.get("crib"):
            ways.insert(0, ("turn", lambda: lathe(steps=True)))
        elif round_part(solid):
            ways.insert(1, ("turn", lathe))
        if p.get("way") in ("mill", "laser", "turn", "saw"):          # the way the part's own list and steps were written for comes first
            ways.sort(key=lambda w: w[0] != {"mill": "cnc3"}.get(p["way"], p["way"]))
            if p["way"] == "mill" and job.get("way") != "cnc3":
                ways = [w for w in ways if w[0] != "laser"]
        elif p["process"] == "cnc" and p["asked"] and GROUP.get(p["material"]) != "wood":          # whoever asked for machining gets machining first
            ways.sort(key=lambda w: w[0] == "laser")
    for way, go in ways:
        log("progress", text={"print": "Checking the print file.", "bend": "Unfolding the sheet.", "laser": "Checking whether a laser can cut it.", "saw": "Checking whether it can be sawn from one board.", "bench": "Checking whether it can be finished by hand.", "turn": "Planning both ends on a lathe, then simulating the cut.", "cnc3": "Choosing sides and cutters, then simulating the cut. This can take several minutes."}[way])
        r = go()
        tried.append({"way": way, "ok": r["ok"], "why": r["why"]})
        if r["ok"]:
            break
        failed.append(r)
    if r["ok"]:
        doc = {k: v for k, v in r.items() if k != "ok"}
        doc.update(spots=[], suggest=[])
    else:
        r = next((q for q in failed if q.get("because")), r)         # why it can't be milled says more than why it is no flat sheet
        S = r.get("spots") or []
        because = r.get("because", "shape")
        wood = GROUP.get(p["material"]) == "wood"
        head = {"unreachable": f"It can't be milled: no straight cutter gets at {_count(S)}.", "fault": "", "planner": "No milling program that passes its own check was found.", "time": "No milling program was found in the time allowed.",
                "no_data": "There is no milling data here for this material.", "shape": "It can't be cut and bent from one sheet as it is."}[because]
        if wood:
            head = "It can't be sawn from one board: it has a pocket or a step, and no router program for it was found."
        if r.get("lathe"):
            head, r = r["why"][0], {**r, "why": r["why"][1:] + [q["why"][0] for q in failed if q is not r][:1]}
        doc = {"result": "refused", "because": because, "headline": head, "why": r["why"], "machine": None, "tools": [], "assumes": ["The cutter set is assumed. A longer or thinner cutter could change the answer."] if because in ("unreachable", "planner") else [], "by_hand": [], "files": [],
               "spots": S[:MAX_SPOTS], "more_spots": max(0, len(S) - MAX_SPOTS), "suggest": suggest(p, r, solid)}
    if job.get("way"):
        doc["second"] = True                                        # not what was answered first
    doc.update(schema="phlasma.howto/1", tried=tried, label=LABEL, material=p["material"], seconds=round(time.time() - t0, 1))
    for f in doc["files"]:
        if not os.path.getsize(os.path.join(out, f["path"])):
            raise RuntimeError(f"howto: {f['path']} is empty")
    path = os.path.join(out, "howto.json")
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, default=float, ensure_ascii=False)
    os.replace(path + ".part", path)                                # whole or not at all
    log("howto", result=doc["result"], headline=doc["headline"])
    return {"outputs": {"howto": path, **{f"file_{i}": os.path.join(out, f["path"]) for i, f in enumerate(doc["files"], 1)}}, "checks": {"a_way_to_make_it": {"pass": doc["result"] != "refused", "value": doc["headline"]}}, "metrics": {"result": doc["result"], "label": LABEL}}


def for_make(out, doc=None, log=None, **job):
    """for a caller that has just finished a part in `out` (doc: its record, when make.json is not written yet): writes out/howto/ and returns howto.json's content, its paths relative to out/howto.
    Never raises: a fault here is a refusal with because "fault", and the part stands"""
    d = os.path.join(out, "howto")
    try:
        howto({"run": os.path.abspath(out), **({"_doc": doc} if doc is not None else {}), **job}, d, log or (lambda *a, **k: None))
        with open(os.path.join(d, "howto.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001 - how to make it is an extra; it may not cost the part
        return {"schema": "phlasma.howto/1", "result": "refused", "because": "fault", "headline": "How to make it could not be worked out.", "why": [f"{type(e).__name__}: {e}"], "machine": None, "tools": [], "assumes": [], "by_hand": [], "files": [],
                "spots": [], "suggest": [], "tried": [], "label": LABEL}
