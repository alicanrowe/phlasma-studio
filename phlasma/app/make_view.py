"""A `phlasma cad make` run -> the window's View. Everything is read from what the run wrote: out/make.json (rows, spec, winner, diagnosis), its STEP file and
out/record/design.json, and the stress the final check kept. Nothing is judged here. Shape: CONTRACT.md. The names of the rows are judge.py's; one this file has no name for is shown under its own question.

    ready(root, a)       app.json -> the job, options and verb function the worker runs
    build(root, a, run)  the View
    stress(root)         the stress picture of a design whose final check never ran (one that fails), solved after the verdict"""
import json
import math
import os
import re
import threading

from ..cad import fits
from . import anchors, make_spec, taken
from .make_spec import material
from ..request import grain as GR, timber
from ..request.units import G0
from .runs import _obj, _read, _write

PATIENCE = 1.5          # times run.py's clock guards: here someone sees it work and can stop it, and other runs may share the machine. MY CHOICE


def ready(root, a):
    """-> (job, options, error or None) for run_verb. An edited spec is the person's own, so it is not held against the sentence it started from"""
    from ..core.jobs import BadJob
    job, opts = a.get("job") or {}, {"watch": True, "patience": PATIENCE, **(a.get("opts") or {}), "show": Tries(root, a.get("job") or {})}
    top = os.path.join(root, "stress")
    os.makedirs(top, exist_ok=True)
    os.environ["PHLASMA_STRESS_DIR"] = top
    if not isinstance(job.get("spec"), dict):
        return {**job, "_dir": a.get("job_dir") or root}, opts, None
    try:
        r = make_spec.resolve(job)
    except BadJob as e:
        return {}, opts, e
    start = _known(a.get("parent"))
    if start:
        opts["start"] = start
        if proved := _proved(a.get("parent"), job):
            opts["proved"] = proved
    if r["hold"]:
        opts["hold"] = r["hold"]
    if r.get("facts") is not None:
        return {"text": r["text"], "spec": r["spec"], "facts": r["facts"]}, opts, None
    if r["edited"]:
        opts["stages"] = {"ground": lambda *a, **k: []}
    return {"spec": r["spec"]}, opts, None


# ---------------------------------------------------------------- rows -> checks
CUT = {"hole size": ("Holes can be made", "Are the holes big enough to make?"), "hole depth": ("A normal drill reaches", "Can a normal drill reach the bottom of every hole?"), "inside corners": ("A cutter reaches the inside corners", "Can a round cutter make the inside corners?"),
       "pin size": ("Pegs are thick enough to print", "Will the pegs print?"), "one flat profile": ("Can be cut from one flat sheet", "Is it one outline all the way through?"), "narrowest web": ("Strips between cuts are wide enough", "Are the strips between cuts wide enough?"),
       "sheet thickness": ("Sheet is thin enough to cut", "Is the sheet thin enough to cut?"), "one thickness": ("One thickness throughout", "Is it one thickness of sheet throughout?"), "bend radius": ("Bends without cracking", "Will it bend without cracking?"), "hole to bend": ("Holes are clear of the bends", "Are the holes clear of the bends?")}
THING = {"boss": "peg", "cavity": "inside", "slot": "slot", "window": "window", "bore": "hole"}


class Names:
    """what the rows, holes and sizes of one spec are called, and the inputs that move them"""

    def __init__(self, spec, ins):
        self.spec, self.ins, self.m = spec, ins, {}          # m: the run's own answer, for the rows that read more than their own text
        self.fs = {f["id"]: (n, f) for n, f in enumerate(spec.get("interfaces") or [])}
        self.axes = make_spec._axes(spec) if spec.get("size_mm") or self.fs else {"x": "Length", "y": "Width", "z": "Height"}
        self.keys = [i["key"] for i in ins]
        self.holds = []

    def holes(self, iid):
        n = sum(f["kind"] == "bolt_pattern" for _, f in self.fs.values())
        row = make_spec.rows_of(self.spec).get(iid)
        return "Holes" if n < 2 else f"{row[:-1]} holes" if row else f"{make_spec._nice(iid)} holes"

    def inside(self, f, side):
        """the room in a box, by the name its outside has the same way: the frame's `width` runs along x, which may be the box's length"""
        ax = {"width": "x", "length": "y"}.get(side) if str(f.get("normal"))[1:] == "z" else None
        return self.axes[ax].split(",")[0].lower() if ax and self.axes.get(ax) else side

    def bore(self, iid):
        n, f = self.fs[iid]
        lab = next((i["label"] for i in self.ins if i["key"] == f"i{n}_d"), "Hole diameter")
        return lab.removesuffix(" diameter")

    def mine(self, iid, *ends):
        n = self.fs.get(iid, (None,))[0]
        return [k for k in self.keys if n is not None and k.startswith(f"i{n}_") and (not ends or k.split("_", 1)[1] in ends)]

    def strong(self):
        """what a strength follows from: the load, how far out it is, the margin, the material, then the sizes the search chose"""
        return [k for k in self.keys if re.match(r"load\d+$", k)] + [k for k in self.keys if k.endswith("_reach")] + [k for k in self.keys if k in ("limit_min_safety_factor", "material")] + self.holds


def _measured(r):
    m = re.search(r"(?:measured|bounding box) (-?\d+(?:\.\d+)?)", r.get("method") or "")
    return float(m[1]) if m else None


def _mm3(v):
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _mm(v):
    from ..cad.sheet import _plain          # the same rounding as on the drawing
    from .words import exact
    return f"{exact(float(_plain(v, 2)))} mm"


def _off(r, ask="where it was asked"):
    """a distance from the asked place, as words"""
    v = float(r["value"])
    return {"actual": "in place" if v < 0.005 else f"{_mm(max(v, 0.01))} off", "asked": f"{ask}, within {_mm(r['limit'])}"}


def _size(r, want, tail=""):
    got = _measured(r)
    return {"actual": _mm(got) if got is not None else "missing", "asked": f"asked {_mm(want)}{tail}, within {_mm(r['limit'])}"}


def _free(r):
    """a row about inside corners that found none only an upright cutter can reach: nothing was checked, so there is no check to show"""
    return r["name"] == "make (inside corners)" and re.match(r"(?:\w+: )?0 corners", r.get("method") or "") is not None


def told(r, N):
    """one row -> {name, question, inputs, said?, yes_no?, say?, value?, limit?, unit?}"""
    name, q = str(r["name"]), r.get("plain") or ""
    yes = lambda n, ask, ins=(), say="": {"name": n, "question": ask, "inputs": list(ins), "yes_no": True, "say": say}
    if name == "one valid body":
        return yes("One solid piece", "Is it one closed solid?", say="Counted and checked on the finished 3D model.")
    if name == "mass":
        return {"name": "Light enough", "question": "Does it weigh no more than you allow?", "inputs": ["limit_max_mass_g", *N.holds], "say": "The volume of the finished model times the density of the material."}
    if name == "minimum wall":
        return {"rule": (N.spec.get("limits") or {}).get("min_wall_mm") is None, "name": "No wall too thin", "question": "Is every wall thick enough to make?", "inputs": [*N.holds, "process", "limit_min_wall_mm"], "say": "The thinnest place on the finished model, measured between its faces. Thinner than this is hard to make."}
    m = re.match(r"size (\w) (error|max|min)$", name)
    if m:
        lab, key = N.axes[m[1]].split(",")[0], [k for k in N.keys if k.startswith(f"size_{m[1]}")] or [k for k in N.keys if k == "outside_d"]
        if m[2] == "error":
            want = (N.spec["size_mm"].get(m[1]) or {}).get("eq")
            if key == ["outside_d"]:          # a round part is as wide as it is deep: one line for its diameter
                return {"name": "Outside diameter is as asked", "question": f"Is it {_mm(want)}?", "inputs": key, "said": _size(r, want), "say": "Measured on the finished model.", "one": True, "size": ("Outside diameter", want)}
            return {"name": f"{lab} is as asked", "question": f"Is it {_mm(want)}?", "inputs": key, "said": _size(r, want), "say": "Measured on the finished model.", "size": (lab, want)}
        return {"name": f"{lab} stays {'under' if m[2] == 'max' else 'over'} the limit", "question": q.replace(f" in {m[1]}", f" in {lab.lower()}"), "inputs": key, "say": "Measured on the finished model."}
    m = re.match(r"make \((.*)\)$", name)
    if m and m[1] in CUT:
        n, ask = CUT[m[1]]
        how, free = "A rule of thumb for this way of making it, measured on the finished model.", False
        if m[1] == "inside corners":
            free = _free(r)
            t = re.search(r"radius ([\d.]+) mm, ([\d.]+) mm deep, needs ([\d.]+) mm", r.get("method") or "")
            how += " No corner on this part is so closed in that only an upright cutter reaches it." if free else f" The tightest is {_mm(float(t[1]))} round and {_mm(float(t[2]))} deep, and a cutter needs {_mm(float(t[3]))} there: a twelfth of the depth." if t else ""
        return {"name": n, "question": ask, "inputs": ["process", *N.holds, *[k for k in N.keys if re.search(r"_(screw|d)$", k)]], "say": how, "rule": True, "yes_no": free or m[1] in ("one flat profile", "one thickness")}
    m = re.match(r"(strength|deflection|buckling) \((.*)\)$", name)
    if m:
        many = len({w.get("case", "main") for w in N.spec.get("loads") or []}) > 1
        of = f", {make_spec._nice(m[2]).lower()}" if many else ""
        if m[1] == "strength":
            s = re.search(r"von Mises ([\d.]+) MPa.*? against ([\d.]+) MPa", r.get("method") or "")
            wide = sorted({_ring(i) for i in N.spec.get("interfaces") or [] if i.get("role") == "fixed" or i.get("id") in {w.get("on") for w in N.spec.get("loads") or []}} - {None})
            basis = f" Close around the screws{f', in a ring {_mm(wide[0])} across,' if len(wide) == 1 else ''} the figure is left out, because the washers there carry the load into the part, and that is checked by itself."
            return {"name": "Holds the load" + of, "question": "Is it strong enough for the load?", "inputs": N.strong(),
                    "say": (f"The part is cut into small blocks on the computer, stiff along the grain and soft across it, and loaded as you asked. Where it is worked hardest, the wood has as much to take as from a pull of {float(s[1]):.3g} MPa across the grain, and {material(N.spec.get('material'))} splits at {float(s[2]):.3g} MPa." if s and timber.solid(N.spec) else f"The part is cut into small blocks on the computer and loaded as you asked. The highest stress found is {float(s[1]):.3g} MPa, and {material(N.spec.get('material'))} gives way at {float(s[2]):.3g} MPa." if s else "The part is cut into small blocks on the computer and loaded as you asked.") + basis}
        if m[1] == "buckling":
            far = r.get("ok") and isinstance(r.get("value"), (int, float)) and r["value"] >= 20          # judge.SLENDER: from there on it isn't worked out, and the record holds a bound or a stand-in
            say = "It would take more than 20 times this load to make it buckle, so strength decides." if far else f"The load at which the part would suddenly bow sideways, worked out in the same calculation as the strength for a perfectly straight part. At least {float(r.get('limit') or 2):g} times your load is asked, because a real part is never quite straight."
            return {"name": "Doesn\u2019t buckle" + of, "question": "Does it stay straight under the load, without bowing sideways?", "inputs": N.strong(), "yes_no": bool(far), "say": say}
        return {"name": "Doesn\u2019t bend too much" + of, "question": "Does it move less than you allow under the load?", "inputs": ["limit_max_deflection_mm", *N.strong()], "say": "The furthest any point moves, in the same calculation as the strength."}
    m = re.match(r"mesh convergence \((.*)\)$", name)
    if m:
        what = "stress" if m[1] == "stress" else "bending"
        v, lim = 100 * float(r["value"]), 100 * float(r["limit"])
        return {"back": True, "name": f"The {what} figure can be trusted", "question": "Does the answer stay the same when it is worked out more finely?", "inputs": [], "said": {"actual": f"{v:.2g}% change", "asked": f"at most {lim:g}%"}, "value": v, "limit": lim, "unit": "%", "say": "The calculation is done twice, the second time with smaller blocks. This is how far the two answers are apart."}
    m = re.match(r"keep-out (\d+): intrusion$", name)
    if m:
        return yes("Stays out of the space you keep free", "Is the space you keep free still free?", say="The part and that space are laid over each other on the computer.")
    m = re.match(r"delivered (\w+) file: (.*)$", name)
    if m:
        return {**yes("Files are the part that was checked", "Is every file the same part that was checked?", say="Each STEP, STL and DXF file is opened again after it is written. Its size and volume are compared with the part that was checked."), "one": True}
    if name.startswith("drawing: faces"):
        return yes("Drawing gives every size", "Can the part be made from the drawing alone?", say="The finished drawing is read back. Every face, hole and rounded corner of the model must follow from the sizes printed on it.")
    if name.startswith("drawing"):
        return yes("Drawing matches the part", "Do the sizes on the drawing match the part?", say="The overall sizes on the drawing are compared with the finished model.")
    m = re.match(r"feature (\d+): (\w+)$", name)
    if m:
        f = (N.spec.get("features") or [{}] * 99)[int(m[1]) - 1]
        n = {"fillet": "Inside corners are rounded", "corner_radius": "Corners are rounded", "chamfer": "Edges are bevelled", "rib": "The rib is there", "cutout": "The cutout is there"}.get(m[2], make_spec._nice(m[2]))
        got = f.get("value_mm")
        return {**yes(n, q, [f"feature_{int(m[1]) - 1}"], "Looked for on the finished model."), **({"yes_no": False, "said": {"actual": _mm(got + float(r["value"])) if r["value"] >= 0.005 else _mm(got), "asked": f"asked {_mm(got)}, within {_mm(r['limit'])}"}} if got and r.get("unit") == "mm" else {})}
    m = re.match(r"([\w.-]+): (.*)$", name)
    if m and m[1] in N.fs:
        got, row = _face(r, N, m[1], m[2], yes), make_spec.rows_of(N.spec).get(m[1])
        if got and row and re.match(r"Screw", str(got.get("name"))):          # two rows of screws: each check says which it is about
            got = {**got, "name": row[:-1] + got["name"][5:].replace("Screw", "screw")}
        return got
    if r.get("source") == "fact":
        said = re.sub(r"^[^:]*: ", "", name)
        return {"name": make_spec._nice(said).rstrip("?."), "question": q, "inputs": [], "yes_no": r.get("unit") in ("pass", "", None) or not isinstance(r.get("limit"), (int, float)), "say": "From the second reading of your words, which never saw the first one. Measured on the finished model." + (f" Your words: \u201c{r['quote']}\u201d." if r.get("quote") else "")}
    for n, d in enumerate(N.spec.get("stated_dims") or []):
        if name.startswith(f"{d['what']} ") and (q.find(f" {float(d['value']):g} mm") >= 0):
            lab = make_spec.WHAT.get(d["what"]) or make_spec._nice(d["what"])
            key = ["outside_d"] if d["what"] == "outer_diameter" and "outside_d" in N.keys else [f"dim_{n}"]
            if d.get("op", "eq") == "eq":
                return {"name": f"{lab} is as asked", "question": f"Is it {_mm(d['value'])}?", "inputs": key, "said": _size(r, d["value"]), "say": "Measured on the finished model.", "one": key == ["outside_d"], "size": (lab, d["value"])}
            return {"name": f"{lab} stays {'under' if d['op'] == 'max' else 'over'} the limit", "question": q, "inputs": key, "say": "Measured on the finished model."}
    return {"name": make_spec._nice(name), "question": q, "inputs": [], "say": ""}


def _face(r, N, iid, rest, yes):
    """a row about one place where the part is held or loaded"""
    f = N.fs[iid][1]
    Hs, B = N.holes(iid), N.bore(iid)
    hs = Hs[:1].lower() + Hs[1:]
    say = "Measured on the finished model."
    if rest == "holes found":
        n = int(r["limit"])
        every = "Both" if n == 2 else f"All {n}"
        return yes(f"{every} {hs} are there" if n > 1 else "The hole is there", f"Are there {n} holes where the screws go?" if n > 1 else "Is there a hole where the screw goes?", N.mine(iid, "count"), say)
    if rest == "hole diameter error":
        want = f.get("d_mm")
        got = _measured(r)
        ask = f"{'the size to drill before threading' if f.get('hole') == 'tapped' else 'lets'} {f['screw']}{'' if f.get('hole') == 'tapped' else ' slide through'}" if f.get("screw") else f"asked {_mm(want)}" if want else "as asked"
        return {"name": f"{Hs} are the right size", "question": "Are the holes the right size for the screw?" if f.get("screw") else "Are the holes the size you asked for?", "inputs": N.mine(iid, "screw", "d", "hole"), "said": {"actual": _mm(got) if got is not None else "missing", "asked": f"{ask}, within {_mm(r['limit'])}"}, "say": say}
    if rest == "hole position error":
        return {"name": f"{Hs} are in the right places", "question": "Is every hole where it was asked?", "inputs": N.mine(iid, "dx", "dy", "bcd", "count"), "said": _off(r, "as asked"), "say": "The largest distance of any hole from the place it was asked for, on the finished model."}
    if rest == "holes go through":
        return yes("Screws pass right through", "Is every hole open at both ends?", N.mine(iid, "hole"), say)
    if rest.endswith("width") and rest.split()[0] in ("countersink", "counterbore"):
        return {"name": "Screw heads fit in their recess", "question": "Is the recess wide enough for the screw's head?", "inputs": N.mine(iid, "screw", "head"), "say": say}
    if rest == "bore diameter error":
        want = f.get("d_mm")
        fit = {"clearance": ", sliding", "H7": ", close", "press": ", press fit"}.get(f.get("fit"), "")
        got = _measured(r)
        zone = fits.bore(f.get("fit"), got) if got else None          # the same limits as the drawing prints (request/workshop.py callouts)
        if fit and any(str(a.get("key")) == f"interfaces.{iid}.fit" for a in N.spec.get("assumed") or [] if isinstance(a, dict)):
            fit = {"clearance": ", and a sliding fit, assumed", "H7": ", and a close fit, assumed"}.get(f.get("fit"), fit)
        fit += f": {zone[0]}, {_mm3(zone[1])} to {_mm3(zone[2])} mm on the drawing" if zone else " H7" if f.get("fit") == "H7" else ""
        within = ", to the drawing\u2019s general tolerance" if f.get("fit") == "plain" and r.get("ok") else f", within {_mm(r['limit'])}"          # nobody said what goes in it
        return {"name": f"{B} is the right size" if "hole" in B.lower() else f"Hole for the {B.lower()} is the right size", "question": "Is the hole the right size for what goes in it?", "inputs": N.mine(iid, "d", "fit"),
                "said": {"actual": _mm(got) if got is not None else "missing", "asked": f"asked {_mm(want)}{fit or within}"},
                "say": say + (f" The drawing gives the shop the limits: class {zone[0]} of ISO 286." if zone else " The drawing carries no limits for a hole this large: agree the fit with the shop." if fit else "")}
    if rest == "bore length":
        return {"name": f"{B} is long enough", "question": "Does the hole hold enough of what goes in it?", "inputs": N.mine(iid, "len"), "say": say}
    if rest == "thread length":
        return {"name": "Enough thread for the screws", "question": "Is there enough thread to hold?", "inputs": N.mine(iid, "screw", "hole") + N.holds, "say": "How deep the thread is, in screw diameters, against a rule of thumb for this material."}
    if rest == "edge distance":
        return {"name": f"{Hs} are far enough from the edge", "question": "Is there enough metal between each hole and the nearest edge?" if N.spec.get("process") != "fdm" and not timber.solid(N.spec) else "Is there enough material between each hole and the nearest edge?", "inputs": N.mine(iid, "screw", "dx", "dy") + [k for k in N.keys if k.startswith("size_")], "say": "From the middle of the hole to the nearest edge, in hole diameters. The steel building code asks for 1.2." if not timber.solid(N.spec) else "From the middle of the hole to the nearest edge, in hole diameters. The Wood Handbook asks for 1.5.", "rule": True}
    if rest == "strength at the fixed face":
        return {"name": "Strong enough where it is held", "question": "Does the section at the mounting hold?", "inputs": N.strong(), "say": "Worked out by hand for the section where the part is held, as a beam that is pulled and bent."}
    hand = {"bolt bearing": ("Screws don\u2019t crush the holes", "Is there enough material behind each screw?", "The side push on each screw, over the area it presses on."), "bolt tear-out": ("Screws don\u2019t tear out to the edge", "Is there enough material between each screw and the edge?", "The side push on each screw, over the two strips it would have to tear out."),
            "bore bearing": (f"{B if B != 'Hole' else 'Pin'} doesn\u2019t crush the hole", "Is there enough material behind the pin?", "The load over the area the pin presses on."), "bore tear-out": (f"{B if B != 'Hole' else 'Pin'} doesn\u2019t tear out", "Is there enough material between the pin and the edge?", "The load over the two strips it would have to tear out."),
            "head pull-through": ("Screw heads don\u2019t pull through", "Is it thick enough under the screw heads?", "The pull on the worst screw, over the ring its head would have to punch out."), "screw strength": ("Screws are strong enough", "Do the screws themselves hold?", "The pull and the side push on the worst screw, against the yield of a class 8.8 steel screw. Use that class or better.")}
    if rest in hand:
        n, ask, how = hand[rest]
        pull = re.search(r"([\d.]+) N (?:pull\b|on a)", r.get("method") or "") if rest in ("screw strength", "head pull-through") else None
        if pull:          # the same figure as the line above the checks and the report give, to the same two figures
            how += f" That pull is {_two(float(pull[1]))} N."
            p, side = N.m.get("pull") or {}, re.search(r"and ([\d.]+) N shear", r.get("method") or "")
            if p.get("by") == "balance" and float(pull[1]) > 1.05 * p["each_n"]:          # two figures for one screw: say which is which
                how += (f" It is on the safe side: the calculation holds the rims of the holes fast, so the screws also work against each other. Balancing the load alone takes {_two(p['each_n'])} N"
                        + (f", and the side push here, {_two(float(side[1]))} N, has the same cause" if side and float(side[1]) > 1.05 * p.get("side_n", 1e9) else "") + ". Choose wall plugs by that figure.")
        return {"name": n, "question": ask, "inputs": N.strong() + N.mine(iid, "screw", "count"), "say": how + " Worked out by hand, with the forces from the same calculation as the strength."}
    if rest == "screw withdrawal":
        kind, _ = timber.behind(N.spec)
        pull, hold = (re.search(x, r.get("method") or "") for x in (r"([\d.]+) N pull", r"wood: ([\d.]+) N"))
        long = re.search(r"screw ([\d.]+) mm long", r.get("method") or "")
        return {"name": f"Screws hold in the {'stud' if kind == 'stud' else 'timber behind'}", "question": f"Do the screws stay in the {'stud' if kind == 'stud' else 'timber'} when they are pulled?", "inputs": N.strong() + N.mine(iid, "screw", "count", "dy"),
                "say": (f"The screw that works hardest is pulled with {_two(float(pull[1]))} N, and one {_mm(float(long[1]))} long may carry {_two(float(hold[1]))} N there. " if pull and hold and long else "")
                + "What a softwood stud holds comes from the American timber code, which allows a fifth of what the average screw held in tests. The pull comes from the same calculation as the strength."}
    w = THING.get(f["kind"], "face")
    m = re.match(rf"{f['kind']} (\w+) error$", rest)
    if m and m[1] == "position":
        return {"name": f"The {w} is in the right place", "question": r.get("plain") or "", "inputs": [], "said": _off(r, "as asked"), "say": say}
    if m:
        key = {"width": "w_mm", "length": "l_mm", "depth": "depth_mm", "diameter": "d_mm", "height": "h_mm"}[m[1]]
        want = f.get(key)
        side = N.inside(f, m[1]) if w == "inside" else m[1]
        return {"size": (f"{w.capitalize()} {side}", want) if isinstance(want, (int, float)) else None, "name": f"{w.capitalize()} {m[1]} is as asked" if w != "inside" else f"Inside {side} is right", "question": f"Is the {w} the right {m[1]}?" if w != "inside" else f"Is there {_mm(want)} of room inside?" if want else "", "inputs": N.mine(iid, key[:-3]) or [k for k in N.keys if k.startswith(("size_", "dim_"))], "said": _size(r, want) if want else None, "say": say}
    if rest.endswith("goes through"):
        return yes(f"The {w} goes right through", r.get("plain") or "", (), say)
    if rest in ("flat face there", "surface in the region"):
        return yes("The load has a face to rest on" if f.get("role") == "load" else "Flat where it is held", r.get("plain") or "", N.mine(iid), "Looked for on the finished model.")
    return {"name": make_spec._nice(rest), "question": r.get("plain") or "", "inputs": N.mine(iid), "say": say}


def _took(r, t, N, took):
    """`t`, in words that don't claim the person asked for a size this program assumed"""
    ax, at = re.match(r"size (\w) error$", str(r["name"])), re.match(r"([\w.-]+): hole position error$", str(r["name"]))
    if ax and f"size_mm.{ax[1]}" in took and t.get("size"):
        lab, want = t.pop("size")
        t.pop("one", None)
        t.update(name=f"{lab} is as assumed", said={**t["said"], "asked": re.sub("^asked", "assumed", t["said"]["asked"])})
    elif at and t.get("said") and any(k.startswith(f"interfaces.{at[1]}.{x}") for k in took for x in ("dx", "dy", "bcd_mm")):
        t.update(question="Is every hole where the drawing has it?", said={**t["said"], "asked": re.sub("^as asked", "spacing assumed", t["said"]["asked"])}, say="The largest distance of any hole from its place in the design, on the finished model. You gave no spacing, so it was assumed.")
    else:
        return t
    return {**t, "assumed": True}


def checks(m, N, spots):
    """every row, in order, as the window's checks. `id` is the record's own number for it"""
    out, used, sizes, took = [], {}, [], {str(a.get("key")) for a in [*(m.get("assumed") or []), *(N.spec.get("assumed") or [])] if isinstance(a, dict)}
    for n, r in enumerate(m.get("rows") or [], 1):
        if _free(r) and r.get("ok"):
            continue
        t = _took(r, told(r, N), N, took)
        ok = None if str(r.get("method") or "").startswith("not run") else r.get("ok")          # not reached, because something before it failed: it is not a failure of its own
        if t.get("one") and t["name"] in used:          # the same said of each file: one line for all of them, which fails when one does
            c = next(c for c in out if c["name"] == t["name"])
            c["status"] = c["status"] if ok else "fail"
            continue
        used[t["name"]] = used.get(t["name"], 0) + 1
        nm = t["name"] if used[t["name"]] == 1 else f"{t['name']} ({used[t['name']]})"
        val, lim = t.get("value", r.get("value")), t.get("limit", r.get("limit"))
        num = isinstance(val, (int, float)) and isinstance(lim, (int, float)) and not isinstance(val, bool)
        c = {"id": f"R{n}", "name": nm, "question": t["question"], "status": "open" if ok is None else "pass" if ok else "fail", "value": val if num else None, "limit": lim if num else None, "op": r.get("op") or ">=", "unit": (t.get("unit") or r.get("unit") or "").replace("mm2", "mm\u00b2").replace("x need", "x").replace("x d", "hole widths"),
             "margin": r.get("margin"), "yes_no": bool(t.get("yes_no")) or not num, "method": r.get("method") or "", "source": "assumed, not asked for" if t.get("assumed") else {"stated": "what you asked for", "fact": "what you asked for", "assumed": "assumed, not asked for", "rule": "a design rule"}.get(r.get("source"), ""), "assumes": r.get("assumes") or "",
             "inputs": list(dict.fromkeys(k for k in t["inputs"] if k in N.keys or k in N.holds))}
        given = make_spec.plain(r.get("assumes") or "")
        c["told"] = {"method": t.get("say") or "", "sources": _sources(r), "assumes": given[:1].upper() + given[1:] + ("" if not given or given.endswith(".") else ".")}
        if t.get("said"):
            c["said"] = t["said"]
        for k in ("rule", "back"):          # back: about the calculation, not the part, so it stands behind the rest while it passes
            if t.get(k):
                c[k] = True
        if t.get("size"):
            sizes.append((c, t["size"]))
        if r.get("warning"):
            w = make_spec.plain(r["warning"])
            c["reason"] = w[:1].upper() + w[1:]
        at = spot(r, spots)
        if at is not None:
            c["place"] = {"part": "part", "at": [round(float(x), 3) for x in at]}
        out.append(c)
    good = sorted(((c, s) for c, s in sizes if c["status"] == "pass"), key=lambda q: q[1][0].startswith("Inside"))          # the outside first
    if len(good) > 1:          # one line for every size that came out right; one that did not keeps its own
        c, what = good[0][0], [f"{w} {_mm(v)}" for _, (w, v) in good]
        c.update(name="All sizes as asked" if len(good) == len(sizes) else "The other sizes are as asked", question="Did every size come out as you asked?", inputs=list(dict.fromkeys(k for q, _ in good for k in q["inputs"])),
                 said={"actual": f"{len(good)} of {len(good)}", "asked": ", ".join([what[0], *(w[:1].lower() + w[1:] for w in what[1:])])})
        c["value"], c["limit"], c["margin"] = max(((q["value"], q["limit"], q["margin"]) for q, _ in good), key=lambda v: v[0] / v[1] if v[1] else 0)
        c["told"]["method"] = f"Each is measured on the finished model. The furthest off is {_mm(max(c['value'], 0.01)) if c['value'] >= 0.005 else 'less than 0.01 mm'}, where {_mm(c['limit'])} is allowed."
        gone = {id(q) for q, _ in good[1:]}
        out = [q for q in out if id(q) not in gone]
    return out


def _sources(r):
    text = f"{r.get('method') or ''} {r.get('assumes') or ''}"
    if re.match(r"strength|deflection|buckling", r["name"]) or "strength at" in r["name"]:
        from ..request.matdb import MATERIALS
        y = re.search(r"against (?:0\.577 x )?([\d.]+) MPa|against ([\d.]+);", text)
        return [{"title": "Finite elements on the finished model, as in this run\u2019s record", "url": None}] if y or MATERIALS else []
    got = []
    if "ISO 273" in text:
        got.append({"title": "ISO 273, clearance holes for screws", "url": None})
    if "EN 1993-1-8" in text:
        got.append({"title": "EN 1993-1-8, design of steel joints", "url": None})
    m = re.search(r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|info|de|eu)/[\w./~%-]+)", text)
    if m:
        u = m[1].rstrip(".")
        got.append({"title": re.sub(r"^www\.", "", u.split("/")[0]), "url": "https://" + u})
    if not got:          # worked out by hand: the formula's own book, as the report names it
        from ..assure.report import BASIS
        said = next((s for rx, _, s in BASIS if re.search(rx, r.get("method") or "")), "")
        if said and said != "our own limit":
            got.append({"title": said[:1].upper() + said[1:], "url": None})
    return got


# ---------------------------------------------------------------- where things are
def _world(f):
    """the middle of a face and its holes, in world mm, with its normal: ([..at], [[..hole]], n)"""
    import numpy as np
    from ..request.judge import basis
    k, sg = "xyz".index(f["normal"][1]), 1.0 if f["normal"][0] == "+" else -1.0
    n = np.zeros(3)
    n[k] = sg
    at = np.array([float(x) if isinstance(x, (int, float)) else 0.0 for x in (f.get("at") or [0, 0, 0])])
    u, v = basis(n)
    pts = f.get("points") or []
    if not pts and f.get("kind") == "bolt_pattern":
        dx, dy, c = float(f.get("dx") or 0), float(f.get("dy") or 0), int(f.get("count") or 1)
        if f.get("layout") == "rect":
            pts = [(sx * dx / 2, sy * dy / 2) for sy in (-1, 1) for sx in (-1, 1)]
        elif f.get("layout") == "circle":
            pts = [(float(f["bcd_mm"]) / 2 * math.cos(2 * math.pi * i / c), float(f["bcd_mm"]) / 2 * math.sin(2 * math.pi * i / c)) for i in range(c)]
        else:
            pts = [((i - (c - 1) / 2) * dx, (i - (c - 1) / 2) * dy) for i in range(c)]
    return at, [at + float(a) * u + float(b) * v for a, b in pts], n, u, v


def settle(spec, solid):
    """the spec with the places the search chose: a bore that was asked for without saying how far out is where the finished part has it"""
    if solid is None or not any(f.get("kind") in ("bore", "bolt_pattern") and None in (f.get("at") or []) for f in spec.get("interfaces") or []):
        return spec
    from build123d import GeomType
    holes = []
    for f in solid.faces().filter_by(GeomType.CYLINDER):
        ax = f.axis_of_rotation
        b = f.bounding_box()
        holes.append((float(f.radius), list(ax.position), [abs(x) for x in ax.direction], list(b.min), list(b.max)))
    out = {**spec, "interfaces": [dict(f) for f in spec["interfaces"]]}
    for f in out["interfaces"]:
        at = list(f.get("at") or [])
        if f.get("kind") == "bolt_pattern" and None in at:
            f["at"] = _holes_at(f, at, holes)
            continue
        if f.get("kind") != "bore" or None not in at or not isinstance(f.get("d_mm"), (int, float)):
            continue
        k = "xyz".index(f["normal"][1])
        fit = [h for h in holes if h[2][k] > 0.999 and -0.01 <= 2 * h[0] - f["d_mm"] <= 0.05 * f["d_mm"] + 0.5 and all(at[q] is None or q == k or abs(h[1][q] - at[q]) < 0.05 for q in range(3))]
        if fit:
            c = min(fit, key=lambda h: abs(2 * h[0] - f["d_mm"]))[1]
            f["at"] = [(c[q] if x is None and q != k else x) for q, x in enumerate(at)]
    return out


def _holes_at(f, at, holes):
    """where the finished part has a hole pattern whose place was left open: the one shift that puts every hole of it on a hole of the part. `at` itself if none does."""
    try:
        off, d, k, up = _world(f)[1], float(f.get("d_mm") or str(f.get("screw"))[1:]), "xyz".index(f["normal"][1]), f["normal"][0] == "+"
    except (KeyError, TypeError, ValueError, IndexError):
        return at
    fit = [h for h in holes if h[2][k] > 0.999 and -0.01 <= 2 * h[0] - d <= 0.35 * d]      # a screw's loosest clearance hole is no wider than that (ISO 273)
    free = [q for q in range(3) if at[q] is None and q != k]
    for h in sorted(fit, key=lambda h: h[0]) if off else []:
        step = [h[1][q] - off[0][q] if q in free else 0.0 for q in range(3)]
        if all(any(all(abs(g[1][q] - o[q] - step[q]) < 0.05 for q in range(3) if q != k) for g in fit) for o in off):
            return [round(float(step[q] if q in free else (h[4] if up else h[3])[k]), 4) if x is None else x for q, x in enumerate(at)]
    return at


def spots(spec, design, params, box):
    """{what a row is about: world point}: the middle of each face, its first hole, and the thinnest wall the design has"""
    out = {"": None}
    for f in spec.get("interfaces") or []:
        try:
            at, holes, n, *_ = _world(f)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        out[f["id"]] = (holes[0] if holes else at)
    w = [b for b in boxes(design, params) if min(b["size"]) > 0]
    if w:
        b = min(w, key=lambda b: min(b["size"]))
        out["minimum wall"] = [b["min"][i] + b["size"][i] / 2 for i in range(3)]
    return out


def spot(r, spots):
    m = re.search(r"\bat \((-?[\d.]+), (-?[\d.]+), (-?[\d.]+)\)", r.get("method") or "")
    if m and r["name"].startswith("strength"):
        return [float(x) for x in m.groups()]
    m = re.match(r"([\w.-]+): ", r["name"])
    return spots.get(m[1]) if m and m[1] in spots else spots.get(r["name"])


def boxes(design, params):
    """the boxes of a design with numbers in them: [{id, min, size, names: [the free size each side is, or None]}]"""
    from ..cad.design import _num
    P = {"pi": math.pi}
    for k, v in {**(design.get("params") or {}), **(params or {})}.items():
        try:
            P[k] = _num(v, P)
        except Exception:  # noqa: BLE001 - a name that needs something else
            continue
    out, same = [], {k: m[1] for k, v in (design.get("params") or {}).items() if (m := re.fullmatch(r"[(\s]*([A-Za-z_]\w*)[)\s]*", str(v)))}          # two legs of one thickness are both called by it
    for f in design.get("features") or []:
        if f.get("type") == "box" and f.get("mode", "add") == "add" and len(f.get("size") or []) == 3:
            try:
                out.append({"id": f["id"], "min": [_num(x, P) for x in f["min"]], "size": [_num(x, P) for x in f["size"]], "names": [same.get(q, q) for q in ((re.fullmatch(r"[(\s]*([A-Za-z_]\w*)[)\s]*", str(x)) or [None, None])[1] for x in f["size"])]})
            except Exception:  # noqa: BLE001 - a size that is not a number
                continue
    return out


def ribs(design, params):
    """across each rib at the middle of its free edge: [(one side, the other)], world mm. A rib is a flat plate (a prism along y) between the two legs"""
    import numpy as np
    from ..cad.design import _num
    P, out = {"pi": math.pi}, []
    for k, v in {**(design.get("params") or {}), **(params or {})}.items():
        try:
            P[k] = _num(v, P)
        except Exception:  # noqa: BLE001 - a name that needs something else
            continue
    for f in design.get("features") or []:
        if f.get("type") == "prism" and f.get("normal") == "y" and str(f.get("id")).startswith(("rib", "gusset")):
            try:
                pts = [[_num(x, P) for x in q] for q in f["points"]]
                y, d = _num(f["from"], P), _num(f["depth"], P)
            except Exception:  # noqa: BLE001 - a size that is not a number
                continue
            a, b = max(zip(pts, pts[1:] + pts[:1]), key=lambda e: math.dist(*e) if abs(e[0][0] - e[1][0]) > 1e-6 and abs(e[0][1] - e[1][1]) > 1e-6 else 0.0)          # the slanting edge
            x, z = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            out.append((np.array([x, y, z]), np.array([x, y + d, z])))
    return out


def under(spec, design, params):
    """does the part reach out above its screws, so that they are seen only from below?"""
    bs = [b for b in boxes(design, params) if b["size"][0] > 0]
    far = max(bs, key=lambda b: b["min"][0] + b["size"][0], default=None)
    for f in spec.get("interfaces") or []:
        if far and f.get("kind") == "bolt_pattern" and f.get("role") == "fixed" and str(f.get("normal")) == "-x":
            _, holes, *_ = _world(f)
            if holes and max(h[2] for h in holes) < far["min"][2] + 0.01 and far["size"][0] > 20:
                return True
    return False


def dims(spec, design, params, box, N, holds):
    """the sizes drawn on the part: overall, the holes, the reach and the thicknesses the search chose"""
    import numpy as np
    lo, hi = (np.array(x, float) for x in box)
    g = min(anchors.span(*(hi - lo)), max(2.5, 0.22 * float(max(hi - lo))))          # a small part keeps its lines close
    D, out, ends, low = anchors.dim, [], {}, under(spec, design, params)
    by = {i["key"]: i for i in N.ins}
    size = hi - lo
    unsaid = {i["key"] for i, _ in make_spec._fields(spec) if i.get("open")}          # a size nobody gave can still be fixed by clicking on it
    for k, a in enumerate("xyz"):
        key = next((q for q in (f"size_{a}", "outside_d") if q in by and abs(float(by[q]["value"]) - size[k]) < 0.06), None)
        key = key or next((q for q, i in by.items() if q.startswith("d_") and isinstance(i["value"], (int, float)) and abs(float(i["value"]) - size[k]) < 0.02 and i["label"] in ("Length", "Width", "Height", "Thickness") and q not in {d["input"] for d in out}), None)
        if key == "outside_d" and "od" in ends:
            continue
        lab = "Outside" if key == "outside_d" else by[key]["label"] if (key or "").startswith("d_") else N.axes[a].split(",")[0]
        if lab in [d["label"] for d in out]:
            lab = {"x": "Depth", "y": "Width", "z": "Height"}[a] if {"x": "Depth", "y": "Width", "z": "Height"}[a] not in [d["label"] for d in out] else lab
        a0, b0 = lo.copy(), lo.copy()
        if k == 0:
            z = hi[2] if low else lo[2]          # seen from below, the overall sizes stand clear above the part
            a0[:], b0[:] = (lo[0], lo[1], z), (hi[0], lo[1], z)
            off = (0, 0, 1.6 * g) if low else (0, -g, 0)
        elif k == 1:
            z = hi[2] if low else lo[2]
            a0[:], b0[:] = (hi[0], lo[1], z), (hi[0], hi[1], z)
            off = (g, 0, 0)
        else:
            a0[:], b0[:] = (lo[0], lo[1], lo[2]), (lo[0], lo[1], hi[2])
            off = (-g, 0, 0)
        if key == "outside_d":
            ends["od"] = True
            mid = (lo + hi) / 2
            if k == 0 and abs(size[0] - size[1]) < 0.01:          # a round part standing up: in front of its foot, and its height beside its left edge as it is first seen
                a0, b0 = np.array([lo[0], mid[1], lo[2]]), np.array([hi[0], mid[1], lo[2]])
                out.append(D("outside", "Outside", size[k], a0, b0, (0, -size[1] / 2 - g, 0), key))
                continue
            a0, b0 = a0.copy(), b0.copy()
            for q in range(3):          # across the middle of the round face nearest the viewer
                if q != k:
                    a0[q] = b0[q] = hi[q] if size[q] < 0.999 * size[k] or q == 2 else mid[q]
            out.append(D("outside", "Outside", size[k], a0, b0, off, key))
            continue
        if k == 2 and "od" in ends and abs(size[0] - size[1]) < 0.01:
            r, c = size[0] / 2, (lo + hi) / 2
            a0[:2] = b0[:2] = (c[0] - 0.83 * r, c[1] - 0.56 * r)
            off = (-0.83 * g, -0.56 * g, 0)
        out.append(D(f"size_{a}", lab, size[k], a0, b0, off, key, **({"pin": f"size_{a}", "step": 1} if key is None and f"size_{a}" in unsaid else {})))
    lip = (by.get("lip") or {}).get("value")
    if isinstance(lip, (int, float)) and 0 < lip < size[2]:          # stands at the far end, up from the loaded face
        out.append(D("lip", "Lip", lip, (hi[0], hi[1], hi[2] - lip), (hi[0], hi[1], hi[2]), (0.6 * g, 0, 0), "lip"))
    for f in spec.get("interfaces") or []:
        n = N.fs.get(f["id"], (None,))[0]
        try:
            at, holes, nn, u, v = _world(f)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        face = at.copy()
        kn = int(np.argmax(np.abs(nn)))
        # drawn on the side that is looked at: the top, the front, or the side away from the wall
        seen = at + nn * 0
        far = hi[kn] if nn[kn] < 0 else lo[kn]
        depth = next((b["size"][kn] for b in boxes(design, params) if abs((b["min"][kn] if nn[kn] < 0 else b["min"][kn] + b["size"][kn]) - at[kn]) < 0.01 and all(b["min"][q] - 0.01 <= (holes[0] if holes else at)[q] <= b["min"][q] + b["size"][q] + 0.01 for q in range(3) if q != kn)), None)
        if f["kind"] in ("bolt_pattern", "bore"):
            seen = at.copy()
            back = at[kn] - nn[kn] * depth if depth else far
            seen[kn] = min(at[kn], back) if kn == 1 else max(at[kn], back)          # the first view looks from the front, the right and above
        lift = seen - face
        if f["kind"] == "bolt_pattern" and len(holes) > 1:
            P = [h + lift for h in holes]
            if f.get("layout") == "circle":
                c = sum(P) / len(P)
                if len(P) % 2 == 0:
                    out.append(D(f"{f['id']}_bcd", "Bolt circle", f["bcd_mm"], P[0], P[len(P) // 2], tuple(0 * c), f"i{n}_bcd" if f"i{n}_bcd" in by else None, kind="diameter"))
            else:
                for ax, key in ((u, "dx"), (v, "dy")):
                    if not isinstance(f.get(key), (int, float)):
                        continue
                    a = P[0]
                    b = next((p for p in P if abs(abs((p - a) @ ax) - f[key]) < 0.01 and np.linalg.norm(p - a - ax * ((p - a) @ ax)) < 0.01), None)
                    if b is None:
                        continue
                    other = np.cross(nn, ax)
                    s = -1.0 if (a - (lo + hi) / 2) @ other < 0 else 1.0
                    row = make_spec.rows_of(spec).get(f["id"])
                    out.append(D(f"{f['id']}_{key}", f"{row} apart" if row else "Holes apart" if not (f.get("dx") and f.get("dy")) else "Holes apart, " + make_spec.way(f, key, f[key] >= f["dy" if key == "dx" else "dx"] and (f["dx"] != f["dy"] or key == "dx")), f[key], a, b, tuple(0.0 * other if len(P) == 2 else s * other * 0.0), f"i{n}_{key}" if f"i{n}_{key}" in by else None))
        d = f.get("d_mm")
        if f["kind"] == "bolt_pattern" and holes:
            from ..request.judge import SCREWS
            s = SCREWS.get(float(f["screw"][1:])) if f.get("screw") else None
            hd = float(d) if isinstance(d, (int, float)) else (float(f["screw"][1:]) - s[3] if f.get("hole") == "tapped" else s[1]) if s else None
            if hd:
                h = holes[-1] + lift
                ax = u if abs(u[2]) < 0.5 else v
                txt = {"text": f"{len(holes)} \u00d7 {f['screw']}" if len(holes) > 1 else f["screw"]} if f.get("screw") else {"text": (f"{len(holes)} \u00d7 " if len(holes) > 1 else "") + f"{timber.BITS[f['wood_screw']]} in"} if f.get("wood_screw") in timber.BITS and abs(hd - timber.HOLES[f["wood_screw"]]) < 0.01 else {"text": f"{len(holes)} \u00d7 {_mm(hd)}"} if len(holes) > 1 else {}
                row = make_spec.rows_of(spec).get(f["id"])
                out.append(D(f"{f['id']}_d", f"{row[:-1]} hole{'s' if len(holes) > 1 else ''}" if row else "Holes" if len(holes) > 1 else "Hole", hd, h - ax * hd / 2, h + ax * hd / 2, tuple(0.0 * ax), next((k for k in (f"i{n}_screw", f"i{n}_d") if k in by), None), kind="diameter", **txt))
        if f["kind"] == "bore" and isinstance(d, (int, float)):
            ax = u if abs(u[2]) > 0.5 or abs(nn[2]) > 0.5 else v          # upright across a hole that is seen from the front
            c = at + lift
            out.append(D(f"{f['id']}_d", N.bore(f["id"]), d, c - ax * d / 2, c + ax * d / 2, tuple(0.0 * ax), f"i{n}_d" if f"i{n}_d" in by else None, kind="diameter"))
        if f"i{n}_reach" in by:
            first = next((x for x in spec["interfaces"] if x.get("role") == "fixed"), None)
            if first:
                k0 = "xyz".index(first["normal"][1])
                a, b = at.copy(), at.copy()
                a[k0] = 0.0
                top = np.zeros(3)
                top[2 if k0 != 2 else 1] = (hi[2] - at[2] if k0 != 2 else lo[1] - at[1]) + (0.8 * g if k0 != 2 else -0.8 * g)
                out.append(D(f"{f['id']}_reach", "From the " + ("wall" if k0 == 0 else "top" if first["normal"] == "+z" else "base"), abs(at[k0]), a, b, top, f"i{n}_reach", **({"hangs": True} if first["normal"] == "+z" else {})))
    have = [round(d["value"], 2) for d in out if d["kind"] == "linear"]
    got = set()
    for b in boxes(design, params):
        for k, nm in enumerate(b["names"]):
            if nm in holds and nm not in got:
                got.add(nm)
                bl, bh = np.array(b["min"], float), np.array(b["min"], float) + np.array(b["size"], float)
                if bl[k] > bh[k]:
                    bl[k], bh[k] = bh[k], bl[k]
                a, c = bl.copy(), bl.copy()
                c[k] = bh[k]
                side = {0: (1, hi, 2), 1: (0, hi, 2), 2: (1, hi, 0)}[k]          # laid along an edge that faces the viewer
                q, far, z = side
                a[q] = c[q] = bh[q] if k != 0 else bl[q]
                a[z] = c[z] = bh[z]
                off = [0.0, 0.0, 0.0]
                off[z] = 0.6 * g
                if nm == "t_fixed" and k != 2 and any(f.get("id") == "corner" for f in design.get("features") or []):          # the back is that thick at its foot alone: the corner above it is filled
                    a[2] = c[2] = bl[2]
                    off = [0.0, 0.0, -0.6 * g]
                out.append(D(f"held_{nm}", make_spec.hold_label(nm), b["size"][k], a, c, off, pin=f"{make_spec.HOLD}{nm}", step=0.5))
    for i in N.ins:          # a wall someone asked for: the same wall, with its own input
        if re.match(r"dim_\d+$", i["key"]) and isinstance(i["value"], (int, float)) and round(i["value"], 2) not in have:
            b = next(((b, k) for b in boxes(design, params) for k in range(3) if abs(b["size"][k] - i["value"]) < 0.01), None)
            if b:
                b, k = b
                a = np.array(b["min"], float)
                a[2] = a[2] + b["size"][2] if k != 2 else a[2]
                c = a.copy()
                c[k] += b["size"][k]
                out.append(D(i["key"], i["label"].split(",")[0], b["size"][k], a, c, (0, 0, 0.6 * g) if k != 2 else (-0.6 * g, 0, 0), i["key"]))
    at = ribs(design, params)
    if at:
        (a, c), n = at[0], len(at)
        out.append(D("rib", "Rib" if n == 1 else "Each rib", float(np.linalg.norm(c - a)), a, c, (0.45 * g, 0, -0.45 * g), None))
    room, wall = next((f for f in spec.get("interfaces") or [] if f.get("kind") == "cavity" and str(f.get("normal")) == "+z"), None), next((i for i in N.ins if re.match(r"dim_\d+$", i["key"]) and i["label"].startswith("Wall thickness")), None)
    if room and isinstance(room.get("l_mm"), (int, float)) and "wall" not in {d["id"] for d in out} and not any(wall and d["input"] == wall["key"] for d in out):          # a box's wall, where its rim shows it
        y = float((room.get("at") or [0, 0, 0])[1] or 0.0) - room["l_mm"] / 2
        if 0.05 < y - lo[1] < size[1] / 2 and (not wall or abs(float(wall["value"]) - (y - lo[1])) < 0.05):
            a = np.array([(lo[0] + hi[0]) / 2, lo[1], hi[2]])
            out.append(D("wall", "Wall", y - lo[1], a, np.array([a[0], y, hi[2]]), (0, 0, 0.6 * g), wall and wall["key"]))
    return out


# ---------------------------------------------------------------- the whole view
def solid_of(m, out):
    """(solid, step file or None, candidate design, its free sizes) of the part that was made, or of the closest design when none was"""
    step = (m.get("files") or {}).get("step")
    rec = _obj(os.path.join(out, "record", "design.json"))
    if m.get("status") == "verified" and step and os.path.isfile(os.path.join(out, os.path.basename(step))):
        from build123d import import_step
        name = os.path.basename(step)
        free = _candidate(m, m.get("winner"))
        return import_step(os.path.join(out, name)), name, rec.get("design") or {}, (free or {}).get("free") or {}
    d = m.get("diagnosis") or {}
    c = _candidate(m, d.get("candidate"))
    if not c or d.get("params") is None:
        return None, None, {}, {}
    from ..request.files import build as make
    return make(c, d["params"]), None, c["design"], c["free"]


def _candidate(m, cid):
    if not cid or not m.get("spec"):
        return None
    from ..request import synth
    try:
        return next((c for c in synth.candidates(m["spec"]) if c["id"] == cid), None)
    except Exception:  # noqa: BLE001 - the picture can do without its held sizes
        return None


def _inputs(a, m):
    """the values of the sentence as this run used them: what was left open shows what was chosen"""
    job = a.get("job") or {}
    if not isinstance(job.get("spec"), dict) and m.get("spec") and m["spec"].get("text"):          # an agent's or the CLI's run: the spec it was read into
        from ..request.parse import parse
        r = parse(job.get("text") or m["spec"]["text"]) if job.get("text") else {}
        job = {**job, "spec": (r.get("job") or {}).get("spec") or m["spec"]}
        a["job"] = job
    ins = make_spec.inputs(job)
    for i in ins:
        if i["key"] == "material" and i["value"] is None and (m.get("spec") or {}).get("material"):
            i.update(value=m["spec"]["material"], source="assumed", why=_why_material(m))
        if i["key"] == "process" and i["value"] is None:
            p, why = _process(m)
            if p:
                i.update(value=p, source="assumed", why=why)
        if i["key"] == "process" and i.get("choices") and i["value"] == (m.get("way") or {}).get("process") and m["way"].get("word"):          # "turned", "bent from flat bar"
            i["choices"] = [{**c, "label": m["way"]["word"]} if c["value"] == i["value"] else c for c in i["choices"]]
    for i in ins:
        if i["type"] == "choice" and i["value"] is not None:          # what was left open has been chosen, so "any" is no longer a value
            i["choices"] = [c for c in i["choices"] if c["value"] is not None]
    return ins


def _why_material(m):
    w = next((x.get("why") for x in m.get("assumed") or [] if x.get("key") == "material"), "")
    return make_spec.plain(w) or "you didn\u2019t say, so it was picked while the part was worked out"


def _process(m):
    p, way = (m.get("spec") or {}).get("process"), m.get("way") or {}
    if way.get("process") and way["process"] != p:          # found once the shape was known: the word follows the way it is really made
        return way["process"], "you didn\u2019t say, and this is the plainest way to make the shape that came out"
    if p:
        return p, "you didn\u2019t say, so it was picked while the part was worked out"
    how = [r.get("method", "").split(":")[0] for r in m.get("rows") or [] if r["name"].startswith("make (")]
    p = next((h for h in how if h in make_spec.PROCESS), None)
    return p, "you didn\u2019t say, so the shape is checked for machining" if p == "cnc" else "you didn\u2019t say, so it was picked while the part was worked out"


def build(root, a, run):
    from . import view
    out = os.path.join(root, "out")
    m = _obj(os.path.join(out, "make.json"))
    status = {"verified": "verified", "failed": "failed", "refused": "refused"}.get(m.get("status")) or {"bad_job": "refused", "error": "error"}.get(run.get("status"), "error")
    if m.get("internal_error"):
        status = "error"
    had = json.dumps(a.get("job"), sort_keys=True, default=str)
    ins = _inputs(a, m)
    if json.dumps(a.get("job"), sort_keys=True, default=str) != had:
        _write(os.path.join(root, "app.json"), {**_obj(os.path.join(root, "app.json")), "job": a["job"]})
    job = a.get("job") or {}
    spec, error, parts, ds, cs, results, sims = m.get("spec") or job.get("spec") or {}, None, [], [], [], [], []
    name = make_spec.title(spec or job.get("spec") or {})
    N, low = Names(spec, ins), False
    N.m = m
    params = m.get("params") if status == "verified" else (m.get("diagnosis") or {}).get("params")
    if status in ("verified", "failed"):
        places, design, free = {}, {}, {}
        try:
            from . import assembly
            from ..request.run import in_numbers
            solid, step, design, free = solid_of(m, out)
            if solid is not None:
                spec = in_numbers(spec, {**_plain(design.get("params") or {}), **(params or {})})
                spec = settle(spec, solid)
                N.spec = spec
                mat = spec.get("material") or "6061_T6"
                finish = "plate" if _process(m)[0] in ("laser", "sheet") and mat in ("6061_T6", "5052_H32", "7075_T6", "6082_T6", "6063_T6", "304_annealed", "316_annealed", "304L_annealed", "316L_annealed") else None
                if not finish and not m.get("flat") and _process(m)[0] == "cnc" and mat in make_spec.METAL and mat not in ("cfrp_plate", "acrylic_cast", "delrin", "POM_C"):
                    finish = "milled"                          # cut from a block: the 3D view shows the cutter's passes, not the grain of a sheet
                specs = [assembly.part("part", name, solid, mat, step=step, **({"finish": finish, "grain": [1, 0, 0]} if finish else _run_of(spec)))]
                parts, _ = view.write_parts(specs, [], root)
                N.holds = [f"{make_spec.HOLD}{k}" for k, v in free.items() if _searched(v) and k in make_spec.PARAM and isinstance((params or {}).get(k), (int, float))]
                places = spots(spec, design, params, parts[0]["bbox"])
                ds = dims(spec, design, params, parts[0]["bbox"], N, [k[len(make_spec.HOLD):] for k in N.holds])
                low = under(spec, design, params)
                if step:
                    from . import handover
                    handover.deliver(root, specs, name, out, low=bool(low))
        except Exception as e:  # noqa: BLE001 - a part that cannot be drawn must not hide its checks
            error = repr(e)
        cs = checks(m, N, places)
        results = _results(m, spec, N, parts)
        sims = _sims(root, m, spec, N, bool(parts))
    from . import words
    failed = [c for c in cs if c["status"] == "fail"]
    if status == "verified" and (failed or not cs):
        status = "failed"
    if cs:
        open(os.path.join(out, "report.html"), "a").close()          # view.write fills it
    n = len(cs)
    v = {"id": a["id"], "title": name, "module": a["module"], "verb": "make", "status": status, "seconds": run.get("seconds"), "created": a["created"], "parent": a.get("parent"), "origin": a["origin"], "request": a.get("request") or job.get("text"),
         "inputs": ins, "parts": parts, "joints": [], "dims": ds, "results": results, "checks": cs, "failure": failure(m, run, failed, status, N), "sims": sims, "files": files(root, out, m), "pattern": None, "record": record(out), "view_error": error, "low": low,
         "way": (m.get("way") or {}).get("way"), "caveat": caveat(m, spec) if status == "verified" else "", "caveat_more": caveat_more(m, spec) if status == "verified" else "", "notes": notes(m, job), "reader": a.get("reader"), "note": "Simulation only. Nothing has been built.",
         "headline": {"verified": f"All {n} checks pass", "failed": words.headline(len(failed), n, sum(c["status"] == "open" for c in cs)) if failed else "No shape passes", "refused": "Can\u2019t be built as asked", "error": "Something broke"}[status]}
    if status == "verified" and not spec.get("loads"):
        v["unchecked"] = "strength"
        v["headline"] += ", strength not checked"
    more = m.get("roomier") or {}
    if status == "verified" and more.get("set") and all(isinstance(x, (int, float)) for x in more["set"].values()):
        new = {k: x for k, x in more["set"].items() if x != (m.get("params") or {}).get(k)}
        size = _list([f"{make_spec.hold_label(k).lower()} {_mm(x)}" for k, x in new.items()]) if len(new) < 3 else "a little larger all over"
        v["roomier"] = {"set": {f"{make_spec.HOLD}{k}": [x, x] for k, x in more["set"].items()}, "text": f"Give it more room: {size}, about {_weight(more['mass_g'])}", "run": True}
    v["sag_mm"] = _sag(m, out) if status == "verified" and spec.get("loads") else None
    less = m.get("lighter") or {}
    if status == "verified" and less.get("set") and all(isinstance(x, (int, float)) for x in less["set"].values()):
        v["lighter"] = {"set": {f"{make_spec.HOLD}{k}": [x, x] for k, x in less["set"].items()}, "text": f"Lighter, with almost nothing to spare: about {_weight(less['mass_g'])}", "run": True}
    t = (m.get("pull") or {}).get("taller")
    if status == "verified" and t:
        v["taller"] = {"set": {f"{make_spec.HOLD}{k}": [x, x] for k, x in {**make_spec.held(job), **t["set"]}.items()}, "text": f"Make the back leg {t['by_mm']:g} mm taller, about {_weight(t['mass_g'])}", "run": True}
    if status == "failed" and parts:
        v["nearest"] = "This is the closest design that was tried. It doesn\u2019t do what you asked, so there are no files to make it from."
        v["context_note"] = v["nearest"]
    return v


def _sag(m, out):
    """mm, the furthest any point moves under the load, from the same calculation as the strength; the give of what it is fixed to is in it. None when that isn't on record"""
    case = ((_obj(os.path.join(out, "record", "judge.json")).get("detail") or {}).get("fea") or {}).get("cases") or {}
    return max((float(c["deflection_mm"]) for c in case.values() if isinstance(c.get("deflection_mm"), (int, float))), default=None)


def _weight(g):
    return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.0f} g" if g >= 10 else f"{g:.1f} g"


def _plain(P):
    return {k: float(v) for k, v in P.items() if isinstance(v, (int, float))}


def _searched(v):
    return isinstance(v, (list, tuple)) and len(v) == 2 and v[1] > v[0] or isinstance(v, dict) and ("choices" in v or v.get("high", 0) >= v.get("low", 0))


def _results(m, spec, N, parts):
    R = anchors.res
    mass = m.get("mass_g") if m.get("status") == "verified" else (m.get("diagnosis") or {}).get("mass_g") or next((float(r["value"]) for r in m.get("rows") or [] if r["name"] == "mass"), None)
    if not mass and parts:
        from ..request.matdb import MATERIALS
        mass = parts[0]["volume_mm3"] * 1e-3 * MATERIALS[spec["material"]]["rho"] if spec.get("material") in MATERIALS else None
    out = [R("Weight", mass / 1000, "kg", 2) if mass >= 999.5 else R("Weight", mass, "g", 0 if mass >= 9.95 else 1)] if mass else []          # as deliver.weight writes it in the files
    for r in m.get("rows") or []:
        s = re.search(r"von Mises ([\d.]+) MPa", r.get("method") or "") if r["name"].startswith("strength (") else None
        if s and not any(x["label"] == "Highest stress" for x in out):
            out.append(R("Highest stress", float(s[1]), "MPa"))
    size = m.get("params") or {}
    for k in N.holds:
        v = size.get(k[len(make_spec.HOLD):])
        if isinstance(v, (int, float)) and len(out) < 5:
            out.append(R(make_spec.hold_label(k), v, "mm"))
    n = sum((m.get("judge_calls") or {}).get(k, 0) for k in ("coarse", "final"))
    if n > 1:
        out.append(R("Designs tried", n))
    return out


def failure(m, run, failed, status, N):
    if status == "verified":
        return None
    raw = str(m.get("reason") or run.get("error") or "")
    if status == "error":
        return {"title": "Something broke", "reason": "This is a fault in the program, not in your request.", "detail": raw, "checks": [], "fixes": []}
    if status == "refused":
        return {"title": "Can\u2019t be built as asked", "reason": refused(raw), "detail": raw, "feedback": [_plainly(x) for x in m.get("feedback") or []], "checks": [], "fixes": []}
    more = []
    if m.get("stopped_by_clock"):
        more.append("The search ran out of time, so a longer one may still find a design. Press \u201cTry again\u201d when the computer is less busy.")
    if m.get("grades"):
        more.append(f"Your request names no grade, so {_list([material(g['material']) for g in m['grades']])} were each tried.")
    return {"title": f"{len(failed)} check{'s' if len(failed) != 1 else ''} failed" if failed else "No shape passes", "reason": failed[0]["name"] if failed else _plainly(raw), "detail": raw, "feedback": more, "checks": [c["id"] for c in failed], "fixes": [], "weak": _weak(m)}


def _weak(m):
    """{"text", "keys"}: why the closest design breaks, where its strength is what fails: the place, the stress there and the most it may be"""
    from ..request.matdb import MATERIALS
    spec = m.get("spec") or {}
    mat = MATERIALS.get(spec.get("material"))
    r = min((r for r in m.get("rows") or [] if r["name"].startswith("strength (") and not r.get("ok") and isinstance(r.get("margin"), (int, float))), key=lambda r: r["margin"], default=None)
    s = r and re.search(r"von Mises ([\d.]+) MPa.*? at \(([-\d., ]+)\)", r.get("method") or "")
    if not s or not mat:
        return None
    at, where = [float(x) for x in s[2].split(",")], "at its most loaded spot"
    hold = next((f for f in spec.get("interfaces") or [] if f.get("role") == "fixed" and f.get("normal")), None)
    if "beside the washer" in r["method"]:
        where = "beside a screw"
    elif hold and str((m.get("diagnosis") or {}).get("candidate")).startswith("angle"):
        k, t = "xyz".index(hold["normal"][1]), max([v for n, v in ((m.get("diagnosis") or {}).get("params") or {}).items() if n in ("t", "t_fixed", "t_load")], default=0)
        face = (hold.get("at") or [0, 0, 0])[k] or 0
        where = "in the corner, where the arm meets the back" if t and abs(at[k] - face) <= 2.5 * t else "along the arm"
    name, most, n = material(spec["material"]), mat["sy"] / r["limit"], float(s[1])
    how = re.search(r"; there it ([a-z ]+)[;,]", r["method"])
    what = f"{name[:1].upper() + name[1:]} {how[1]} {where}" if how else f"{name[:1].upper() + name[1:]} splits along the grain {where}" if mat["family"] == "wood" else f"It is too weak {where}"
    return {"text": f"{what}: {n:.2g} MPa there, and {most:.2g} MPa is the most this part may take.", "keys": [], "key": None, "label": ""}


def _list(ws):
    from .words import joined
    return joined(list(ws))


def refused(raw):
    """the request module's refusal, as one person says it to another"""
    s = re.sub(r"^no part family here can do this: ", "", raw)
    if s != raw:          # every family and why it will not do; the reasons repeat, and the family names are for whoever reads the source
        s = "; ".join(w for w in s.split("; ") if not re.search(r"does not ask for|does not describe|family takes these|no cavity|there is no bore|parallel faces|is an L, not a U|which this shape is not", w)) or s          # a family that was never meant is not the nearest
        why = list(dict.fromkeys(re.sub(r"^[\w ]+: ", "", w).strip() for w in s.split("; ")))
        return "No shape here does this yet." + (f" The nearest one says: {_plainly(min(why, key=len))}" if why and why[0] else "")
    s = re.sub(r"^the request contradicts itself: ", "These can\u2019t both be true: ", s)
    s = re.sub(r"^the request leaves out: ", "", s)
    return _plainly(s)


def _plainly(s):
    s = re.sub(r"mesh convergence \((\w+)[^)]*\): reached (\d+(?:\.\d+)?) ?, needs <= (\d+(?:\.\d+)?)(?: \(\w+\))?", lambda m: f"Worked out more finely, its {'bending' if m[1].startswith(('defl', 'bend')) else 'highest stress'} still changes by {float(m[2]):.0%}, and {float(m[3]):.0%} is the most that counts as settled", s)
    s = make_spec.plain(s)
    s = re.sub(r"\bsize_mm\.([xyz])\b", lambda m: {"x": "the size along x", "y": "the size along y", "z": "the height"}[m[1]], s)
    s = re.sub(r"\bmin_safety_factor\b", "the safety margin", s)
    s = re.sub(r"\bmax_deflection_mm\b", "how much it may bend", s)
    s = re.sub(r"\bmax_mass_g\b", "the weight limit", s)
    s = re.sub(r"\bstrength \(main\)", "strength", s)
    s = re.sub(r"\s\(\w+_\w+\)", "", s)
    s = re.sub(r"\b([a-z]+)_([a-z]+)\b", r"\1 \2", s)
    return s[:1].upper() + s[1:] + ("" if not s or s.endswith((".", "?", "!")) else ".")


def caveat(m, spec):
    """the one thing to know before it is used"""
    held = [f for f in spec.get("interfaces") or [] if f.get("role") == "fixed" and f.get("kind") == "bolt_pattern"]
    kind, said = timber.behind(spec)
    into = kind in ("stud", "timber") and any(str(r.get("name")).endswith(": screw withdrawal") for r in m.get("rows") or [])
    to = "" if not held else _into(m, kind) if into else "The wall and its plugs are not checked." if any(str(f.get("normal"))[1:] == "x" for f in held) else "What it is screwed to is not checked."
    if m.get("unmeasured"):
        u = m["unmeasured"][0]
        q = u.get("quote") or u.get("plain") or u.get("name") if isinstance(u, dict) else str(u)
        more = len(m["unmeasured"]) - 1
        return f"Not checked: \u201c{q}\u201d" + (f", and {more} more below" if more else "") + ". Nothing here can measure it, so look at it yourself."
    if not spec.get("loads"):
        return "Your request gives no load, so its strength isn\u2019t checked. Say what it holds, like \u201cholds 200 N\u201d, to have that worked out."
    if spec.get("process") == "fdm":
        return "A print is weakest between its layers, and that is what the strength here counts on. Your printer and its settings can still give less." + (" " + to if to else "")
    if into:
        return to
    each = _hardest(m)
    if not each:
        return to
    must = f"{'it' if m['pull']['screws'] == 1 else 'each'} must hold about {_two(each)} N."
    return f"Wall plugs aren\u2019t checked: {must}" if "wall" in to else f"What it is screwed to isn\u2019t checked: {must.replace('must hold', 'screw pulls on it with') if m['pull']['screws'] > 1 else must.replace('it must hold', 'the screw pulls on it with')}"


def _into(m, kind):
    """screws into timber are checked, for a screw of one length driven into the middle of it: say so"""
    r = next(r for r in m["rows"] if str(r.get("name")).endswith(": screw withdrawal"))
    n = re.search(r"on a (\S+(?: mm)?) screw ([\d.]+) mm long", r.get("method") or "")
    if not n:
        return ""
    return f"Use {n[1]} screws at least {_mm(float(n[2]))} long, and drive every one into the middle of the {'stud' if kind == 'stud' else 'timber'}." + (" That counts on plasterboard 12.7 mm thick in front of it." if kind == "stud" else "")


def _hardest(m):
    return (m.get("pull") or {}).get("each_n")


def caveat_more(m, spec):
    """what stands behind a link beside that line: where the pull on the screws comes from, why it may be less, and what a taller back leg would make of it"""
    p = m.get("pull") or {}
    if not _hardest(m) or spec.get("process") == "fdm" or m.get("unmeasured") or not spec.get("loads"):
        return ""
    who = "The screw" if p["screws"] == 1 else "Each screw" if p["hardest"] >= p["screws"] else "The screw that works hardest"
    t, low = p.get("taller"), p.get("lever_n") or p["each_n"]
    wide = p["each_n"] >= 1.5 * low          # the two ends of what the wall may do: only the washer carries the bending, or the whole back leg leans on the wall
    if p.get("by") == "balance":
        two = [x for x in p.get("each") or [] if x > 0.1 * p["each_n"]]
        sides = f" The wall pushes back {p['below_mm']:.0f} mm below {'it' if len(two) == 1 else 'them' if p['hardest'] >= p['screws'] else 'that screw'}, and {_two(p['push_n'])} N there balances the pull." if p.get("below_mm") and p.get("push_n") else ""
        return (f"The load tips the bracket away from what it is screwed to, with a turning moment of {_two(p['moment_nmm'] / 1000)} N m. {who} is pulled out with about {_two(p['each_n'])} N to hold that.{sides}"
                " This counts on a wall as firm as wood and screws that don\u2019t give; plastic plugs give a little, and that eases the pull. A metal anchor in concrete can be pulled up to twice as hard."
                + (f" With a back leg {t['by_mm']:g} mm taller it is about {_two(t['each_n'])} N." if t else ""))
    return f"The load tips the bracket away from what it is screwed to, and the screws hold it back. {who} is pulled out with {'up to ' if wide else ''}about {_two(p['each_n'])} N." + (f" That counts on the wall giving no support below the screws. Where the back leg bears on it right down to its lower edge, the pull is nearer {_two(low)} N. Nobody can promise that of a real wall, so go by the higher figure." if wide else "") + (f" With a back leg {t['by_mm']:g} mm taller it is {'at most ' if wide else ''}about {_two(t['each_n'])} N." if t else "")


def _two(x):
    """two figures: the pull is an estimate"""
    return f"{float(f'{x:.2g}'):,.0f}" if x >= 10 else f"{x:.2g}"


HEAVY = 10                # mm: a bent part this thick says why it is no lighter. OUR CHOICE


def notes(m, job):
    """what was assumed, warned about or left unchecked: [{title, items}], for the window to list as it is"""
    out = []
    edited = set().union(*[set(i["paths"]) for i, _ in make_spec._fields(job["spec"]) if i["key"] in make_spec.edits(job)]) if isinstance(job.get("spec"), dict) else set()
    seen, took = set(), []
    taken.about(job.get("spec") or {})
    for x in m.get("assumed") or []:
        key, line = str(x.get("key") or ""), taken.say(x)
        if key in edited or not line or line in seen or line.split(":")[0] in ("Material", "How it\u2019s made") and any(t.split(":")[0] == line.split(":")[0] for t in took):
            continue
        seen.add(line)
        took.append(line)
    if took:
        out.append({"id": "assumed", "title": "What was assumed", "items": took})
    un = [(f"\u201c{u['quote']}\u201d: " if u.get("quote") else "") + _plainly(u.get("why") or u.get("plain") or u.get("name") or "") if isinstance(u, dict) else _plainly(str(u)) for u in m.get("unmeasured") or []]
    cut = m.get("stock") if m.get("status") == "verified" else None
    if cut:
        out.append({"id": "stock", "title": "What it is cut from", "items": [cut["text"][:1].upper() + cut["text"][1:] + "."]})
    met = [_plainly(x["says"]) for x in m.get("asked") or [] if isinstance(x, dict) and x.get("state") == "met" and x.get("says")]
    if met and m.get("status") == "verified":
        out.append({"id": "asked", "title": "What you also asked for, and got", "items": met})
    room = [_plainly(x["say"]) for x in m.get("clearances") or [] if isinstance(x, dict) and x.get("say")]
    if room and m.get("status") == "verified":
        out.append({"id": "clearances", "title": "Room round the screws", "items": room})
    left = [f"\u201c{x}\u201d" for x in m.get("unread") or [] if isinstance(x, str) and x.strip()]
    if left:
        out.append({"id": "unread", "title": "Words nothing was made of", "items": left})
    if un:
        out.append({"id": "unmeasured", "title": "What couldn\u2019t be checked", "items": un})
    warn = [_plainly(re.sub(r"^(?:main|[\w.-]+): ", "", str(w))) for w in m.get("warnings") or []]
    if isinstance(job.get("spec"), dict) and job.get("facts") is not None and make_spec.edits(job):
        warn.append("You changed this part after it was read, so the second reading of your words no longer applies and wasn\u2019t checked against it.")
    if m.get("not_bent") and m.get("status") == "verified":
        warn.append("A bracket bent from sheet would be cheaper to make, but no sheet a shop bends is strong enough here, so this one is milled.")
    if m.get("status") == "verified" and str(m.get("winner") or "").startswith("angle") and (m.get("spec") or {}).get("process") == "sheet" and isinstance(t := (m.get("params") or {}).get("t"), (int, float)) and t >= HEAVY:          # bending strength goes with width times thickness squared
        warn.append(f"This is one heavy bent bar, {_mm(t)} thick, because a thinner one weighs more: at half the thickness it would have to be four times as wide to be as strong. A rib welded into the corner would make it lighter, but welds can\u2019t be checked here, so that isn\u2019t offered.")
    p = m.get("pull") or {}
    if p.get("each_n"):
        lever = f"the load\u2019s turning moment, {_two(p['moment_nmm'] / 1000)} N m, shared over the screws by their distance from the edge the bracket tips about, {p['arm_mm']:.0f} mm at most"
        how = {"leverage": lever, "balance": f"what balances the load\u2019s turning moment, {_two(p['moment_nmm'] / 1000)} N m, with the wall pushing back {p.get('below_mm') or 0:.0f} mm below the screw that works hardest",
               "washer": "the force on that screw in the strength simulation, and what the bracket adds by prising over the edge of its washer. The screws are checked for the same pull"}.get(p.get("by"), "the force on that screw in the strength simulation, which is more than leverage alone gives because the back leg bends")
        if p.get("checked_n", 0) > 1.05 * p["each_n"]:
            how += f". The screws and the part under their heads are checked for more, {_two(p['checked_n'])} N, because that calculation holds the rims of the holes fast"
        warn.append(f"Pull on the wall screws: up to {_two(p['each_n'])} N each. That is {how}. Tightening isn\u2019t counted.")
    if warn:
        out.append({"id": "warnings", "title": "Worth knowing", "items": list(dict.fromkeys(warn))})
    return out


def record(out):
    r = _obj(os.path.join(out, "seal", "sealed_record.json"))
    s = r.get("seal") or {}
    return {"status": r.get("status"), "digest": s.get("digest") or s.get("sha256"), "sealed_at": s.get("sealed_at") or s.get("at"), "limits": r.get("limits_of_this_record") or [], "skipped": []} if r else None


def files(root, out, m):
    from . import view
    fs = [f for f in view._files(root, out) if not re.search(r"/(?:record|verify|search|howto)/", f["path"])]
    for f in fs:
        if f["name"] in ("pattern-letter.pdf", "pattern-a4.pdf"):
            with open(os.path.join(root, f["path"]), "rb") as fh:
                n = re.search(rb"/Type /Pages .*?/Count (\d+)", fh.read(), re.S)
            f.update(paper="letter" if "letter" in f["name"] else "A4", **({"sheets": int(n[1])} if n else {}))
    return fs


# ---------------------------------------------------------------- the shape before its checks, and what would cure a failure
def sketch(root, job, sub):
    """{"parts", "joints", "dims"} of the shape the base run chose, with the new numbers in it. Sizes the search chose stay as they were unless the job holds them; nothing is checked"""
    from ..request.run import defaults
    from ..request.schema import validate
    m = _obj(os.path.join(root, "out", "make.json"))
    r = make_spec.resolve(job)
    spec = defaults(validate(r["spec"]))
    spec["material"] = spec.get("material") or (m.get("spec") or {}).get("material") or "6061_T6"
    d = m.get("diagnosis") or {}
    c = _candidate({"spec": spec}, m.get("winner") or d.get("candidate"))
    had = m["params"] if m.get("params") is not None else d.get("params")
    if not c or had is None:
        return {"unsupported": True, "why": "This shape can\u2019t be drawn before it is worked out."}
    params = {}
    for k, v in c["free"].items():
        lo, hi = (v["choices"][0], v["choices"][-1]) if isinstance(v, dict) and "choices" in v else (v["low"], v["high"]) if isinstance(v, dict) else v
        now = had.get(k, (lo + hi) / 2 if isinstance(lo, (int, float)) else lo)
        params[k] = r["hold"].get(k, min(max(now, lo), hi) if isinstance(now, (int, float)) else now)
    return _drawn(root, spec, c, params, sub, make_spec.inputs(job))


def _known(parent):
    """the designs the version before this one found good, and the ones it saw pass with one change: the new search begins from them, so a change it offered holds when it is chosen"""
    from . import runs
    root = runs.root_of(parent) if parent else None
    m = _obj(os.path.join(root, "out", "make.json")) if root else {}
    d = m.get("diagnosis") or {}
    got = [{"candidate": m.get("winner"), "params": m.get("params")}, {"candidate": d.get("candidate"), "params": d.get("params")}, *({k: x.get(k) for k in ("candidate", "params")} for x in d.get("would_pass_with") or [])]
    return [g for g in got if g["candidate"] and isinstance(g["params"], dict)]


def _proved(parent, job):
    """the design behind the change that was chosen, when this job is the failed one before it with just that change"""
    from . import runs
    root = runs.root_of(parent) if parent else None
    m, had = (_obj(os.path.join(root, "out", "make.json")), _obj(os.path.join(root, "app.json")).get("job") or {}) if root else ({}, {})
    if m.get("status") != "failed" or not isinstance(had.get("spec"), dict):
        return None
    by, new = {i["key"]: i for i in make_spec.inputs(had)}, {k: v for k, v in job.items() if v != had.get(k)}
    return next(({k: w[k] for k in ("candidate", "params")} for w in (m.get("diagnosis") or {}).get("would_pass_with") or [] if isinstance(w.get("params"), dict) and new and (_put(w, by, m["spec"]) or ({"material": w["to"]} if w["change"] == "material" else None)) == new), None)


class Tries:
    """the best design so far, drawn while the search goes on: one thread, the newest design wins, and what it draws is a picture only. Called by request/run.py with each new best; `log` sends it to the window"""

    def __init__(self, root, job):
        self.root, self.job, self.n, self.next, self.thread, self.lock = root, job, 0, None, None, threading.Lock()

    def __repr__(self):          # run.json lists the options of a run
        return "draws the best design so far"

    def __call__(self, log, spec, cand, params, mass, passes):
        with self.lock:
            self.next = (log, spec, cand, params, mass, passes)
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()

    def _run(self):
        while True:
            with self.lock:
                if self.next is None:
                    self.thread = None
                    return
                (log, spec, cand, params, mass, passes), self.next, self.n = self.next, None, self.n + 1
            try:
                d = _drawn(self.root, spec, cand, params, f"tries/{self.n}", make_spec.inputs({**self.job, "spec": self.job.get("spec") or spec}))
                log("shape", mass_g=mass, passes=passes, **d)
            except Exception:  # noqa: BLE001 - a picture that can't be drawn is left out; the search doesn't need it
                continue

    def close(self):
        """the search is over: the file writer needs the CAD kernel for itself"""
        with self.lock:
            self.next, t = None, self.thread
        if t is not None:
            t.join(20)


def _drawn(root, spec, c, params, sub, ins):
    """{"parts", "joints", "dims"} of one design, with nothing checked"""
    from ..request.files import build as make
    from ..request.run import in_numbers
    from . import assembly, view
    solid = make(c, params)
    parts, joints = view.write_parts([assembly.part("part", make_spec.title(spec), solid, spec["material"], **_run_of(spec))], [], root, sub)
    spec = in_numbers(spec, {**_plain(c["design"].get("params") or {}), **params})
    spec = settle(spec, solid)
    N = Names(spec, ins)
    return {"parts": parts, "joints": joints, "dims": dims(spec, c["design"], params, parts[0]["bbox"], N, [k for k, v in c["free"].items() if k in make_spec.PARAM and _searched(v)])}


def _run_of(spec):
    """{"grain"} of a part in solid wood, as a direction, so that it is drawn the way it was worked out"""
    return {"grain": list(GR.AXES[spec["grain"]])} if timber.solid(spec) and spec.get("grain") in GR.AXES else {}


def _put(w, by, spec):
    """the job keys and values of one change run.py found (or of two together), {} when the sentence has no place for it"""
    put = {}
    for c in [w, *([w["also"]] if w.get("also") else [])]:
        p, to = str(c["change"]).split("."), c["to"]
        if c["change"] in ("material", "grain"):
            put[p[0]] = to
        elif p[0] == "loads" and p[-1] == "force_n":
            i = by.get(f"load{p[1]}") or {}
            put[f"load{p[1]}"] = round(to / (G0 if i.get("unit") == "kg" else 1.0), 4)
        elif p[0] == "interfaces" and p[-1] == "screw":
            put[f"i{p[1]}_screw"] = to
        elif p[0] == "interfaces" and p[-1] in ("wood_screw", "dy", "count"):
            put[f"i{p[1]}_{'wscrew' if p[-1] == 'wood_screw' else p[-1]}"] = to
        elif p[0] == "stated_dims":
            put[f"dim_{p[1]}"] = to
        elif p[0] == "interfaces" and p[-1] == "at":
            n = next(n for n, f in enumerate(spec["interfaces"]) if f["id"] == p[1])
            put[f"i{n}_reach"] = to
        elif p[0] == "size_mm" and len(p) == 2:
            key = next((q for q in (f"size_{p[1]}", f"size_{p[1]}_max") if q in by), None)
            if key is None:
                return {}
            put[key] = to
            on = next((n for n, f in enumerate(spec["interfaces"]) if spec.get("loads") and f["id"] == spec["loads"][0]["on"]), None)
            at = by.get(f"i{on}_reach")
            if at and at["label"] and p[1] == next((f["normal"][1] for f in spec["interfaces"] if f.get("role") == "fixed" and f.get("normal")), ""):          # the load stays as far from the end as it was
                put[f"i{on}_reach"] = round(to - (c["from"] - at["value"]), 4)
        else:
            return {}
    return put if put and all(k in by for k in put) else {}


def cures(root, job, unit=None):
    """single changes that were seen to pass while the run looked for them: [{text, set, change}], and a note. A smaller safety margin is never offered"""
    from .words import value_of
    m = _obj(os.path.join(root, "out", "make.json"))
    by, out, note = {i["key"]: i for i in make_spec.inputs(job)}, [], ""
    d = m.get("diagnosis") or {}
    say = lambda i, now, to: f"{i['label']} from {value_of(i, now, unit)} to {value_of(i, to, unit)}"
    for w in d.get("would_pass_with") or []:
        k = w["change"] if w["change"] in ("material", "grain") else f"limit_{w['change']}"
        if w["change"] == "min_safety_factor":
            note = "It would pass with a smaller safety margin. That hides the problem and doesn\u2019t cure it, so it isn\u2019t offered."
        elif w["change"] == "envelope":
            put = {f"size_{a}_max": s["max"] for a, s in (w.get("to") or {}).items() if f"size_{a}_max" in by and isinstance(s.get("max"), (int, float))}
            if put:
                out.append({"text": "Allow it to be larger: " + _list([f"{by[q]['label'].split(',')[0].lower()} up to {value_of(by[q], v, unit)}" for q, v in put.items()]), "set": put, "change": 0.3, "result": "verified", "says": "Run in full: a design this size passes every check."})
        elif (put := _put(w, by, m["spec"])):
            first = next(iter(put))
            said = [say(by[q], by[q]["value"], v) for q, v in put.items() if not (q.endswith("_reach") and len(put) > 1)]
            out.append({"text": " and ".join([said[0], *(x[:1].lower() + x[1:] for x in said[1:])]), "set": put, "change": round(abs(w["to"] / w["from"] - 1), 4) if isinstance(w["to"], (int, float)) else 0.1 if by[first]["source"] != "stated" else 0.3, "result": "verified", "says": "Run in full: a design with this passes every check."})
        elif k in by:
            now = m["spec"][k] if k in ("material", "grain") else w["from"]
            out.append({"text": say(by[k], now, w["to"]), "set": {k: w["to"]}, "change": 0.1 if by[k]["source"] != "stated" else 0.3, "result": "verified", "says": "Run in full: a design with this passes every check."})
    bad = [r for r in m.get("rows") or [] if not r.get("ok")]
    if not note and make_spec.WOOD_MARGIN in str((by.get("limit_min_safety_factor") or {}).get("hint")) and any("strength" in r["name"] for r in bad):          # why it has to be so strong, once
        note = make_spec.WOOD_MARGIN
    loads = [k for k in by if re.match(r"load\d+$", k)]
    if bad and len(loads) == 1 and not any(loads[0] in f["set"] for f in out) and all("strength" in r["name"] and isinstance(r.get("margin"), (int, float)) for r in bad):          # stress goes with the load, so the closest design's own margin says what it does carry
        i, f = by[loads[0]], 0.97 * min(r["margin"] for r in bad)
        from . import units as U
        own = U.pick(unit, i["unit"], i["key"]) if unit is not None else None
        to = U.round_to(i["value"] * f, i, own, down=True)          # "35 lb", not 39.68
        if 0.5 <= f < 1 and to >= i["min"]:
            out.append({"text": say(i, i["value"], to), "set": {i["key"]: round(to, 6)}, "change": round(1 - f, 4), "says": "Worked out from the closest design, which carries this much."})
    tried = {"thicker": "stated_dims", "deeper or shorter": "size_mm", "with larger screws": "interfaces"}
    wood = bool(m["spec"].get("grain"))
    if wood:          # the board and its screws, in a maker's words
        tried = {"with the grain up the back": r"grain", "with wider spacing": r"interfaces\.\d+\.dy", "with one more screw": r"interfaces\.\d+\.count", "with larger screws": r"interfaces\.\d+\.(wood_)?screw", "from a thicker board": r"size_mm\.y|stated_dims", "with another reach or height": r"size_mm\.[xz]|interfaces\.\w+\.at"}
    had = [w for w, k in tried.items() if any(re.match(k, str(t)) for t in d.get("tried") or [])]
    if had and out and all(f["set"].keys() <= {*loads, "material"} for f in out):
        note = (note + f" Nothing {', '.join(had[:-1]) + ' or ' * (len(had) > 1) + had[-1]} that was tried in {material(m['spec']['material'])} passed every check.").strip()
    if not out and not note and bad and d.get("tried"):
        note = f"Nothing that was tried makes this work in {material(m['spec']['material'])}: no single change of a size, the screws or the load, within reason, holds it."
    if wood:          # what nobody asked for gives way first, and the load last of all
        if bad and out and all(r["name"].startswith(("strength", "buckling")) or ": " in r["name"] for r in bad):
            note = (f"No shape sawn from one board of {material(m['spec']['material'])[:1].lower() + material(m['spec']['material'])[1:]} that was tried holds this as it is asked for. " + note).strip()
        mine = lambda f: not f["set"].keys() & {*loads} and not any(by[k]["source"] == "stated" for k in f["set"] if k in by and k != "material")
        if any(mine(f) for f in out):          # a change to our own guess or to the wood holds it: nobody is asked for less of what they wanted
            out = [f for f in out if f.get("result") == "verified" and not f["set"].keys() & {*loads}]
        return [{**f, "rank": n} for n, f in enumerate(sorted(out, key=lambda f: (bool(f["set"].keys() & {*loads}), any(by[k]["source"] == "stated" for k in f["set"] if k in by), f["change"])))], note
    return sorted(out, key=lambda f: f["change"]), note


# ---------------------------------------------------------------- the stress picture
def _sims(root, m, spec, N, drawn):
    """the stress the final check worked out. A design that never got that far is solved once more after the verdict (stress), so its picture is announced here"""
    import time
    if not spec.get("loads") or not drawn:
        return []
    d = {"candidate": m.get("winner"), "params": m.get("params")} if m.get("status") == "verified" else m.get("diagnosis") or {}
    if d.get("candidate") is None or d.get("params") is None:
        return []
    from ..request.run import field_name
    f = os.path.join(root, "stress", field_name(d["candidate"], d["params"]))
    if os.path.isfile(f):
        try:
            return pictures(root, f, m, spec)
        except Exception as e:  # noqa: BLE001 - the checks stand without their picture
            print(f"stress picture: {e!r}", flush=True)
            return []
    return [{"id": "stress", "kind": "stress", "title": "Stress", "part": "part", "state": "running", "started": time.time()}]


def _ring(i):
    """how wide the ring is round each screw of a hole pattern in which the judge leaves the stress out (judge._zones), in mm, or None"""
    from ..request.judge import washer_d
    if i.get("kind") != "bolt_pattern":
        return None
    try:
        return round(float(washer_d(i, i.get("d_mm") or 0.0)), 1) or None
    except (KeyError, TypeError, ValueError):
        return None


def pictures(root, f, m, spec):
    """one Sim for each load case kept in `f`"""
    import numpy as np
    from ..request.matdb import MATERIALS
    from .sims import between, write_glb
    z, cases = np.load(f), {}
    for k in z.files:
        n, what = k.split("|", 1)
        cases.setdefault(n, {})[what] = z[k]
    mat = MATERIALS[spec["material"]]
    sf = (spec.get("limits") or {}).get("min_safety_factor") or mat["sf"]
    fs = {i["id"]: i for i in spec.get("interfaces") or []}
    out = []
    for n, c in sorted(cases.items()):
        case = str(c["case"])
        peak, sy, row = float(c["peak"]), float(mat["sy"]), next((r for r in m.get("rows") or [] if r["name"] == f"strength ({c['case']})"), None)
        # the check keeps the worst of every way the part was worked out, and the picture is one of them: where the check found more right beside a screw, the picture shows what it has there up to that figure
        said = re.search(r"highest von Mises ([\d.]+) MPa", str((row or {}).get("method")))
        check = float(said[1]) if said else None
        seen = min(check, max(peak, float(c["vm"].max()))) if check and check > 1.02 * peak and "beside the washer" in row["method"] else peak
        url = f"view/stress{n if len(cases) > 1 else ''}.glb"
        p, tri, vm, u, out_ = c["p"], c["tri"], np.where(c["out"], np.minimum(c["vm"], seen), c["vm"]), c["u"], c["out"]
        if "s" in c:          # runs made before 2 Jan 2027 kept only the one figure
            g, run = mat.get("grain"), GR.AXES.get(spec.get("grain") or "")
            p, tri, vm, u, _, made = between(p, tri, vm, u, c["s"], **({"figure": lambda s: GR.worth(s.T, g, run)} if g and run else {}))
            for a, b in made[len(out_):]:
                out_ = np.append(out_, out_[a] | out_[b])
            vm = np.where(out_, np.minimum(vm, seen), vm)
        write_glb(os.path.join(root, url), p, tri, vm, u)
        loads, fixed, rings, more = [], [], set(), []          # more: the rings round the screws a load hangs on, where the stress is left out as well
        for w in spec.get("loads") or []:
            if w.get("case", "main") != case and len(cases) > 1:
                continue
            at, holes, n_, *_ = _world(fs[w["on"]])
            at, ring = at.tolist(), _ring(fs[w["on"]])
            if ring:
                rings.add(ring)
                more += [{"at": h.tolist(), "ring": ring, "axis": [float(x) for x in n_]} for h in holes]
            if w.get("force_n"):
                loads.append({"at": at, "vec": [float(x) for x in w["force_n"]], "label": f"{anchors.res('', math.hypot(*w['force_n']))['value']} N"})
            elif w.get("moment_nmm"):
                loads.append({"at": at, "vec": [float(x) / 1000 for x in w["moment_nmm"]], "label": f"{anchors.res('', math.hypot(*w['moment_nmm']) / 1000)['value']} N m", "kind": "torque"})
            elif w.get("pressure_mpa"):
                loads.append({"at": at, "vec": [-float(x) for x in _world(fs[w["on"]])[2]], "label": f"{w['pressure_mpa']:g} MPa", "kind": "pressure"})
        for i in fs.values():
            if i.get("role") == "fixed":
                at, holes, n_, *_ = _world(i)
                ring = _ring(i)
                rings |= {ring} - {None}
                fixed += [{"at": h.tolist(), "label": "screwed down", **({"ring": ring, "axis": [float(x) for x in n_]} if ring else {})} for h in holes] or [{"at": at.tolist(), "label": "held"}]
        way = {"yield": "gives way", "break": "breaks"}.get(str(mat.get("basis")).split(" ")[0], "gives way")
        solid_wood = timber.solid(spec)
        top = check if seen > peak else peak
        note = (f"The colours show how hard the wood is worked, along and across its grain together, as a pull across the grain. The highest is {top:.3g} MPa. " if solid_wood else f"The highest stress is {top:.3g} MPa. ") + f"{material(spec['material'])[:1].upper() + material(spec['material'])[1:]} {way} at {sy:g} MPa, so it could take {sy / max(top, 1e-9):.3g} times this, and {sf:g} times is asked. {'Inside the thin ring drawn round each screw' + (f', {min(rings):g} mm across,' if len(rings) == 1 else '') if rings else 'Right beside the screws'} the picture is held at that figure: the {'heads' if any(i.get('wood_screw') for i in fs.values()) else 'washers'} carry the load into the part there, and that is checked by itself."
        out.append({"id": f"stress{n if len(cases) > 1 else ''}", "kind": "stress", "title": "Stress" if len(cases) < 2 else f"Stress, {make_spec._nice(case).lower()}", "part": "part", "state": "done", "glb": url, "max_mpa": round(seen, 2), "peak_at": [round(float(x), 3) for x in c["at"]], "breaks": solid_wood or mat.get("basis") == "break",
                    **({"governs": {"mpa": round(check, 2), "from": "check", "reason": "This is the check's number: it was worked out more than once, with the part cut into small blocks of different sizes, and the check keeps the highest it found beside a screw."}} if check and check > 1.02 * seen else {}), "yield_mpa": sy, "max_disp_mm": round(float(c["disp"]), 5),
                    "loads": loads, "fixed": fixed, **({"rings": more} if more else {}), "compare": None, "note": note if row is None or row.get("ok") or top <= sy else note + (" It would break." if solid_wood else " It would stay bent or break."), "elements": int(c["tets"]), "seconds": None, "design_mpa": round(sy / sf, 2)})
    return out


def stress(root):
    """solve the closest design of a failed run the way the final check would, for its picture. It changes no check"""
    from ..request import judge as J
    from ..request.run import _judge_call, field_name
    m = _obj(os.path.join(root, "out", "make.json"))
    d = m.get("diagnosis") or {}
    c = _candidate(m, d.get("candidate"))
    if not c:
        raise ValueError("no such design")
    top = os.path.join(root, "stress")
    os.makedirs(top, exist_ok=True)
    os.environ["PHLASMA_STRESS_DIR"] = top
    from ..request.run import in_numbers
    r = _judge_call(J.judge, m["spec"], c, d["params"], "final")
    f = os.path.join(top, field_name(d["candidate"], d["params"]))
    if not os.path.isfile(f):
        raise ValueError(r.get("error") or "the design could not be solved")
    return pictures(root, f, m, in_numbers(m["spec"], {**_plain(c["design"].get("params") or {}), **d["params"]}))


__all__ = ["ready", "build", "stress", "_read"]
