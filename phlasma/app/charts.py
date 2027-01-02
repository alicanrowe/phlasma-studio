"""Charts of a run: why the verdict came out as it did, drawn from the run's own files and the engine's own formulas and vendor tables.
At most two per verb. Every curve is checked against the number the run recorded at its marked point; a chart that does not pass through
that number is left out rather than drawn wrong."""
import math
import os
import re

from .runs import _read

N = 41                # points along a smooth curve


def _xs(lo, hi, n=N):
    return [round(lo + (hi - lo) * i / (n - 1), 6) for i in range(n)]


def _r(v):
    return None if v is None else float(f"{v:.5g}")


PICK = {"hand-force": "Hand force", "spine": "Frame width", "motor-x": "X motor", "motor-y": "Y motor", "motor": "Motor", "heat": "Motor heat", "heat-x": "X motor heat", "heat-y": "Y motor heat", "buckling": "Buckling", "force": "Force", "wire-stress": "Wire stress", "tilt": "Tilt", "moment": "Bending", "teeth": "Tooth stress", "faces": "Tooth faces", "key-length": "Key length",
        "pressure": "Pressure", "cap": "Cap thickness"}          # a word or two for a picker; the title says the rest
DRAWN = 5             # goes up when what a chart shows changes, so that runs saved before are drawn again (words.dress)
CHAR, LINE = 0.0105, 0.05          # a letter's width and a line's height as shares of the plot, for 13 px type in a plot about 700 by 360


def lay(c):
    """where a chart's own words go so that none sits on a line or on another: `at` {x, y, align: "start"|"end"|"middle", side: "above"|"below"} (data units) for the
    point, the limit and every series, with the axis `range` this was worked out for. Also `short`, and `met` on the limit (it is only red when it is not)."""
    X = c["x"]["values"]
    c["short"] = PICK.get(c["id"], c["title"])
    for q in (c["limit"], c["point"]):          # runs saved before the words changed
        if q:
            q["label"] = re.sub(r"(\d)x\b", "\\1\u00d7", q["label"]).replace("\u00d7 factor", "\u00d7 margin")
    ys = [v for q in c["series"] for v in q["values"] if v is not None] + [q[k] for q, k in ((c["limit"], "value"), (c["point"], "y"), (c.get("fix"), "y")) if q]
    px = [q["x"] for q in (c["point"], c.get("fix")) if q]
    if not ys:
        return c
    x0, x1, y0, y1 = min(X + px), max(X + px), min(0.0, *ys), max(ys)
    y1 += (y1 - y0 or 1.0) * 0.1
    w, h = (x1 - x0) or 1.0, (y1 - y0) or 1.0
    c["range"] = {"x": [_r(x0), _r(x1)], "y": [_r(y0), _r(y1)]}
    lines = []
    for q in c["series"]:
        pts = [((a - x0) / w, (b - y0) / h) for a, b in zip(X, q["values"]) if b is not None]
        dots = [(a[0] + (b[0] - a[0]) * k / 8, a[1] + (b[1] - a[1]) * k / 8) for a, b in zip(pts, pts[1:]) for k in range(8)] if len(pts) < 30 else pts
        lines.append(dots + pts[-1:])
    if c["limit"]:
        v = (c["limit"]["value"] - y0) / h
        lines.append([(k / 60, v) for k in range(61)])
        y, g = (c["point"] or {}).get("y"), c["limit"]["good"]
        c["limit"]["met"] = None if y is None else {"above": y >= c["limit"]["value"] * 0.9999, "below": y <= c["limit"]["value"] * 1.0001}.get(g, abs(y - c["limit"]["value"]) <= 0.1 * abs(c["limit"]["value"]))
    taken = [((c["point"]["x"] - x0) / w - 0.012, (c["point"]["y"] - y0) / h - 0.02, (c["point"]["x"] - x0) / w + 0.012, (c["point"]["y"] - y0) / h + 0.02)] if c["point"] else []

    def best(text, spots, away=0.2, beside=False):
        """spots: (x, y) shares of the plot the words may hang on; the first that is clear wins, else the least bad. `away`: what moving on to the next spot costs.
        `beside`: the first spot is where a line stops inside the plot, so the words may carry on from it at the same height."""
        n, pick = len(str(text)) * CHAR, None
        if beside and spots[0][0] + 0.014 + n <= 1:
            x, y = spots[0]
            box = (x + 0.014, y - LINE / 2, x + 0.014 + n, y + LINE / 2)
            if not any(min(box[2], t[2]) > max(box[0], t[0]) and min(box[3], t[3]) > max(box[1], t[1]) for t in taken) and not any(box[0] < u < box[2] and box[1] < v < box[3] for q in lines for u, v in q):
                taken.append(box)
                return {"x": _r(x0 + x * w), "y": _r(y0 + (y - 0.014 - LINE / 2) * h), "align": "start", "side": "above"}
        for k, (x, y) in enumerate(spots):
            for side in ("above", "below"):
                for align in ("start", "end", "middle"):
                    for far in (1, 2.4):          # close by, or a line further off
                        a = x + {"start": 0.014, "end": -0.014 - n, "middle": -n / 2}[align]
                        b = y + (0.014 + LINE * (far - 1) if side == "above" else -0.014 - LINE * far)
                        box = (a, b, a + n, b + LINE)
                        out = max(0, -a) + max(0, a + n - 1) + max(0, -b) + max(0, b + LINE - 1)
                        hit = sum(box[0] - 0.006 < u < box[2] + 0.006 and box[1] - 0.008 < v < box[3] + 0.008 for q in lines for u, v in q)
                        over = sum(min(box[2], t[2]) > max(box[0], t[0]) and min(box[3], t[3]) > max(box[1], t[1]) for t in taken)
                        cost = 400 * out + 60 * over + 4 * hit + away * k + (far - 1) + 0.1 * (align == "middle") + 0.5 * (side == "below")
                        if pick is None or cost < pick[0] - 1e-9:
                            pick = cost, box, {"x": _r(x0 + x * w), "y": _r(y0 + (y if far == 1 else y + (LINE * 1.4 if side == "above" else -LINE * 1.4)) * h), "align": align, "side": side}
        taken.append(pick[1])
        return pick[2]
    if c["point"]:
        c["point"]["at"] = best(c["point"]["label"], [((c["point"]["x"] - x0) / w, (c["point"]["y"] - y0) / h)])
    if c["limit"]:
        c["limit"]["at"] = best(c["limit"]["label"], [(u, (c["limit"]["value"] - y0) / h) for u in (0.0, 1.0, 0.25, 0.5, 0.75)])
    gone = sorted((d[-1][1], i) for i, (q, d) in enumerate(zip(c["series"], lines)) if d)          # the right-hand margin: one name a line, level with the line's end, a line of type apart
    place, low = {}, -1.0
    for v, i in gone:
        place[i] = low = max(v, low + LINE * 1.2)
    over = max(0.0, low - 1.0)
    for i, (q, dots) in enumerate(zip(c["series"], lines)):
        if not dots:
            q["at"] = q["end"] = None
            continue
        q["end"] = {"x": _r(x0 + dots[-1][0] * w), "y": _r(y0 + dots[-1][1] * h), "label_y": _r(y0 + (place[i] - over) * h)}
        q["at"] = best(q["label"], [dots[int(f * (len(dots) - 1))] for f in (1, 0.9, 0.8, 0.7, 0.6, 0.5)], 1.5, dots[-1][0] < 0.9)
    return c


def spare(point, limit, load=1):
    """", 1.11\u00d7 what's needed": the marked point against the limit on the scale every check uses. `load`: the power the stress goes up with when the load does, inverted (2 for a contact stress)"""
    from .words import times
    if not point or not limit or limit[2] not in ("above", "below") or point[1] <= 0 or limit[1] <= 0:
        return ""
    return f", {times((point[1] / limit[1] if limit[2] == 'above' else limit[1] / point[1]) ** load)} what's needed"


def chart(id_, title, x, series, y, limit=None, point=None, note="", load=1, fix=None, room=None):
    """`room`: how many times what's needed the point has, where its check isn't counted from zero on this chart"""
    if point:
        from .words import times
        point = (*point[:2], point[2] + (spare(point, limit, load) if room is None else f", {times(room)} what's needed"))
    return lay({"id": id_, "kind": "chart", "drawn": DRAWN, "title": title, "x": {"label": x[0], "unit": x[1], "values": [_r(v) for v in x[2]]}, "series": [{"label": k, "values": [_r(v) for v in vs]} for k, vs in series],
            "y": {"label": y[0], "unit": y[1]}, "limit": {"label": limit[0], "value": _r(limit[1]), "good": limit[2]} if limit else None, "point": {"x": _r(point[0]), "y": _r(point[1]), "label": point[2]} if point else None, **({"fix": {"x": _r(fix[0]), "y": _r(fix[1]), "label": fix[2]}} if fix else {}), "note": note})


def _same(a, b, tol=0.02):
    if abs(a - b) > tol * max(abs(a), abs(b), 1e-12):
        raise ValueError(f"chart gives {a:g}, the run recorded {b:g}")


# ---------------------------------------------------------------- clamp
def _hand_force(job, screw=None, fix=None):
    """`fix`: the hand torque that a fix beside the chart offers, which is marked too with the screw it comes out with"""
    from ..cad import clamp as C
    F, T, opening = float(job["force_n"]), float(job["hand_torque_nm"]), float(job.get("opening_mm") or 0)
    rows, need = [], []
    for name, d, pitch, At in C.ISO_COARSE:
        tired, top = not C.lasts(F, At), C.hand_limit_n(d, pitch)          # the tests of clamp.pick_screw: this, and the two in clamp.winds_to
        if (screw and name != screw["name"]) or (not screw and tired):
            continue
        rows.append((name, d, pitch))
        if top >= F:
            need.append(F * C.K_TORQUE * d / 1000)
    if not rows:
        return None
    def f(t, d, pitch):
        return C.winds_to(d, pitch, t, opening)
    mark, why = None, ""
    if fix:
        s = C.pick_screw(F, fix, fatigue_force_n=F, opening_mm=opening)
        bare = [n for n, d, _, At in C.ISO_COARSE if d < s["d"] and C.lasts(F, At) and not C.lasts(F, At, 1.5 * C.ROOM)]          # 1.5: what lasts() asks for
        why = f" An {bare[-1]} would only just last at this force, so the fix takes an {s['name']}." if bare else ""
        mark = (fix, s["f_hand_n"], f"The fix: {fix:g} N m on an {s['name']} gives {s['f_hand_n']:.0f} N")
    xs = _xs(0, max(1.6 * T, 1.15 * min(need, default=T), 1.15 * mark[0] if mark else 0))
    here = max((f(T, d, pitch) or 0.0 for _, d, pitch in rows), default=0.0)
    if screw:
        _same(here, screw["f_hand_n"])
    return chart("hand-force", "Clamp force your hand can make", ("Hand torque", "N m", xs), [(f"{n} screw", [f(t, d, pitch) for t in xs]) for n, d, pitch in rows], ("Clamp force", "N"),
                 ("Force you asked for", F, "above"), (T, here, f"Your {T:g} N m gives {here:.0f} N") if here else None,
                 "A line stops where the hand could overload that screw or bow it." + ("" if screw else " Screws that would crack from repeated use at this force are left out.") + why, fix=mark)


def clamp(job, out, s):
    if not s:
        return [_hand_force(job)]
    a, t, d = float(s["rounded"]["a"]), float(s["rounded"]["t"]), float(s["screw"]["d"])
    from ..cad.clamp import K_CORNER
    from ..cad.materials import MATERIALS
    F, T, sy, need = float(job["force_n"]), float(job["throat_mm"]), MATERIALS[job.get("frame_material", "6061_T6")]["sy"], float(job.get("n_frame", 2.0))

    def n(w):
        return sy / (F / (w * t) + K_CORNER * 6 * F * (T + w / 2) / (t * w * w))
    rows = {r["name"]: r["value"] for r in _read(os.path.join(out, "verify", "work", "formulas.json"), [])}
    if "inside corners hold the load" not in rows:          # a run from before the corners were checked
        return [_hand_force(job, s["screw"])]
    hard = float(s["screw"]["f_hand_n"]) > F * need          # over-tightening asks for 1x at the hand's force: then that is the closer of the two
    F, need = (float(s["screw"]["f_hand_n"]), 1.0) if hard else (F, need)
    _same(n(a), rows["inside corners hold a hard twist" if hard else "inside corners hold the load"])
    xs = _xs(min(1.5 * d, 0.8 * a), max(30.0, 1.25 * a))
    return [chart("spine", f"How strong the inside corners are{', over-tightened' if hard else ''}, {t:g} mm plate", ("Frame width", "mm", xs), [("Times what's needed", [n(w) / need for w in xs])], ("Times what's needed", "x"), ("What's needed", 1.0, "above"), (a, n(a) / need, f"This frame: {a:g} mm")),
            _hand_force(job, s["screw"])]


# ---------------------------------------------------------------- motors
def _motor(id_, title, name, xs, have, need, here, label, what, margin, amps):
    """a motor's torque over its speed, as times what's needed (`need` has the margin in it), so that one line at 1 says what it has to clear. The torques themselves are in the note"""
    return chart(id_, title, ("Motor speed", "rpm", xs), [(f"{name} motor", [h / need for h in have])], ("Times what's needed", "x"), ("What's needed", 1.0, "above"), (here[0], here[1] / need, label),
                 f"At that speed it gives {here[1]:.3g} N m. {what[:1].upper() + what[1:]} takes {need / margin:.2g} N m, or {need:.2g} N m with the {margin:g}× margin. The line joins the points read off the maker's own chart, so its kinks are the motor's. It is drawn for {amps:.3g} A.")


def _heat(id_, title, r, row, spare_):
    """how hot a motor gets against the current through it, by the formula its check uses (cad/lifecycle.py), with the room as warm as the record has it"""
    from ..cad.lifecycle import thermal_check
    amps, room = r["run_current_a"], float(re.search(r" K on ([\d.]+) C", row["what"])[1])

    def at(i):
        return thermal_check({"name": "", "kind": "motor_winding", "motor": r["motor"], "current_a": i, "ambient_c": room})["value"] if i else room
    _same(at(amps), row["value"], 1e-6)
    xs = _xs(0, 1.1 * amps * max(1.0, math.sqrt(max(0.0, row["limit"] - room) / (row["value"] - room))))
    return chart(id_, title, ("Current through the motor", "A", xs), [("Inside the motor", [at(i) for i in xs])], ("Temperature", "\u00b0C"), ("Most its insulation is made for", row["limit"], "below"), (amps, row["value"], f"At its {amps:.3g} A, {row['value']:.0f} \u00b0C"),
                 f"Held on without a break, in still air at {room:g} \u00b0C. Turning force is not what limits it: there is {spare_:.0f}\u00d7 what's needed. The limit here is on how far it warms up over the room, so that is what the figure counts.", room=_cool(row))


def _cool(row):
    """how many times over its rise a motor may warm up: degrees over the room, as the check is shown"""
    room = float(re.search(r" K on (-?[\d.]+) C", row["what"])[1])
    return (row["limit"] - room) / max(row["value"] - room, 1e-9)


def stage(job, out, s):
    from ..cad import vendor as V
    res, drives = [], _read(os.path.join(out, "verify", "work", "drives.json"), [])
    hot = {r["name"][:1]: r for r in _read(os.path.join(out, "verify", "work", "thermal.json"), []) if "motor winding" in r["name"]}
    close = [(r, hot[r["name"][:1]]) for r in drives if r["name"][:1] in hot and _cool(hot[r["name"][:1]]) < r["margin"] / r["required_margin"]]          # heat is nearer its limit than torque: that is the one to draw
    if len(close) == 2 and len({(r["motor"], r["run_current_a"], h["value"]) for r, h in close}) == 1:
        return [_heat("heat", "How hot the motors get", *close[0], min(r["margin"] / r["required_margin"] for r, _ in close))]          # two alike motors at the same current: one chart
    for r in drives:
        if any(r is q for q, _ in close):
            n = r["name"][:1]
            res.append(_heat(f"heat-{n.lower()}", f"How hot the {n.upper()} motor gets", r, hot[n], r["margin"] / r["required_margin"]))
            continue
        pts = V.PULLOUT[r["motor"]]["points_rpm_ncm"]
        xs, top, need = [p[0] for p in pts], r["motor_rpm_max"], max(r["required_nm_max"].values())
        if top not in xs and top < xs[-1]:
            xs = sorted([*xs, top])
        have = [V.pullout_nm(r["motor"], q, r["run_current_a"]) for q in xs]
        ax, drive = r["name"][:1].upper(), r["required_margin"] * need
        res.append(_motor(f"motor-{ax.lower()}", f"{ax} motor: how much more it has than the move needs", r["motor"], xs, have, drive, (top, V.pullout_nm(r["motor"], top, r["run_current_a"])), f"At top speed, {top:.0f} rpm", "the move", r["required_margin"], r["run_current_a"]))
    return res


def jack_best(job):
    """what the listed screws and motors manage, by the generator's own rules (cad/screw_jack.py): {screw, motor, rpm, need, have, ratio, load, speed} of the pair that comes
    nearest, where `load` is the most they raise at this speed and `speed` the fastest they raise this load (0: not at any speed). None when no screw is strong enough."""
    from ..cad import friction as FR, friction_data as FD, materials as MAT, screw_jack as J, vendor as V
    mu_lo, mu_hi = FD.mu_range("steel", job.get("nut", "bronze"), job.get("lubrication", "oiled"))
    m, K, nf, margin = MAT.MATERIALS[job.get("screw_material", "1018_cold_drawn")], J.K_END[job.get("end_condition", "pinned")], float(job.get("strength_factor", 3.0)), float(job.get("margin", 1.5))

    def best(F, v):
        got = None
        for d, P in J.SCREWS:
            g = J.geometry(d, P)
            T = FR.power_screw_torque(F, P, g["d2"], mu_hi)
            vm = math.hypot(4 * F / (math.pi * g["d3"] ** 2), math.sqrt(3) * 16000 * T / (math.pi * g["d3"] ** 3))
            if m["sy"] / vm < nf or math.pi ** 2 * m["E"] * 1000 * math.pi * g["d3"] ** 4 / 64 / (K * float(job["stroke_mm"])) ** 2 / F < nf or math.pi * mu_lo / math.cos(math.radians(15)) * g["d2"] < P or J.thrust(d, F, v / P * 60) is None:
                continue
            for name, mt in V.PULLOUT.items():
                if not mt.get("output_is_gearbox"):
                    have = V.pullout_nm(name, v / P * 60, 0.7 * mt["rated_a"])
                    if got is None or have / T > got["ratio"]:
                        got = {"screw": f"Tr{d}x{P}", "motor": name, "rpm": v / P * 60, "need": T, "have": have, "ratio": have / T}
        return got
    F, v = float(job["load_n"]), float(job["speed_mm_s"])
    b = best(F, v)
    if not b:
        return None

    def most(top, step, ok):
        return next((round(n * step, 4) for n in range(int(round(top / step)), 0, -1) if ok(n * step)), 0)

    def enough(q):
        return bool(q) and q["ratio"] >= margin
    return {**b, "load": most(F, 10, lambda x: enough(best(x, v))), "speed": most(v, 0.1, lambda x: enough(best(F, x)))}


def _jack_refused(job):
    """the motor that comes nearest, and what lifting needs: why there is no such jack"""
    from ..cad import vendor as V
    b = jack_best(job)
    if not b or b["ratio"] >= float(job.get("margin", 1.5)):
        return []
    m, marg = V.PULLOUT[b["motor"]], float(job.get("margin", 1.5))
    xs = sorted({p[0] for p in m["points_rpm_ncm"]} | {round(b["rpm"], 3)})
    have = [V.pullout_nm(b["motor"], q, 0.7 * m["rated_a"]) for q in xs]
    return [_motor("motor", "The strongest motor here, against what lifting needs", b["motor"], xs, have, marg * b["need"], (b["rpm"], b["have"]), f"At {b['rpm']:.0f} rpm", "lifting", marg, 0.7 * m["rated_a"])]


def screw_jack(job, out, s):
    if not s:
        return _jack_refused(job)
    from ..cad import materials as MAT, screw_jack as J, vendor as V
    m = V.PULLOUT[s["motor"]]
    cur, need, rpm, marg = 0.7 * m["rated_a"], s["raising_torque_nm"], s["rpm"], float(job.get("margin", 1.5))
    xs = sorted({p[0] for p in m["points_rpm_ncm"]} | {round(rpm, 3)})
    _same(V.pullout_nm(s["motor"], rpm, cur), s["motor_torque_nm"])
    L, F, nf, K = float(job["stroke_mm"]), float(job["load_n"]), float(job.get("strength_factor", 3.0)), J.K_END[job.get("end_condition", "pinned")]
    EI = MAT.MATERIALS[job.get("screw_material", "1018_cold_drawn")]["E"] * 1000.0 * math.pi * s["geometry"]["d3"] ** 4 / 64

    def pcr(x):
        return math.pi ** 2 * EI / (K * x) ** 2
    _same(pcr(L), s["buckling_load_n"])
    ls = _xs(0.6 * L, max(1.3 * L, 1.15 * L * math.sqrt(pcr(L) / (F * nf))))
    have = [V.pullout_nm(s["motor"], q, cur) for q in xs]
    return [_motor("motor", "Motor: how much more it has than lifting needs", s["motor"], xs, have, marg * need, (rpm, s["motor_torque_nm"]), f"At {rpm:.0f} rpm", "lifting", marg, cur),
            chart("buckling", f"Load that would buckle the {s['screw']} screw", ("Stroke", "mm", ls), [("Buckling load", [pcr(x) for x in ls])], ("Load", "N"), (f"Your load with the {nf:g}× margin", F * nf, "above"), (L, pcr(L), f"This stroke: {pcr(L):.0f} N"))]


# ---------------------------------------------------------------- spring
def spring(job, out, s):
    from ..cad import spring as S
    k, y, F, clash = s["rate_n_per_mm"], float(job["deflection_mm"]), float(job["force_n"]), float(job.get("clash", 0.15))
    solid, (lo, hi) = (1 + clash) * y, s["rate_band_n_per_mm"]
    _same(s["free_length_mm"] - s["solid_length_mm"], solid)
    _same(k * solid, s["force_at_solid_n"])
    xs = _xs(0, solid)
    nf, dmax = float(job.get("solid_factor", 1.2)), 0.45 * S.sut(s["wire_mm"])
    tau = s["shear_solid_mpa"] * hi / k / solid                      # MPa per mm at the stiff end of the wire's modulus, as the record checks it
    return [chart("force", "Force as it squeezes", ("Squeezed by", "mm", xs), [("Expected", [k * x for x in xs]), ("Softest wire", [lo * x for x in xs]), ("Stiffest wire", [hi * x for x in xs])], ("Force", "N"),
                  ("Force you asked for", F, "near"), (y, k * y, f"At {y:g} mm: {k * y:.1f} N"), f"The lines end at {solid:g} mm, where the coils touch."),
            chart("wire-stress", "Stress in the wire as it squeezes", ("Squeezed by", "mm", xs), [("Twist stress in the wire", [tau * x for x in xs])], ("Stress", "MPa"), (f"Most allowed, with the {nf:g}× margin", dmax / nf, "below"),
                  (solid, tau * solid, f"Coils touching: {tau * solid:.0f} MPa"))]


# ---------------------------------------------------------------- shaft
def shaft_bearing(job, out, s):
    import numpy as np
    from ..cad import materials as MAT, shaft_bearing as B
    F, L, a = float(job["radial_load_n"]), float(job["span_mm"]), float(job.get("load_position", 0.5))
    d, body = s["shaft_diameter_mm"], s.get("body_diameter_mm")
    x = np.linspace(0, L, 801)
    M = np.where(x <= a * L, F * (1 - a) * x, F * a * (L - x))
    step = min(float(job.get("shoulder_offset_mm", 10.0)), L / 2)
    dia = np.where((x < step) | (x > L - step), d, body) if body else np.full_like(x, d)
    kappa = M / (MAT.MATERIALS[job.get("shaft_material", "1018_cold_drawn")]["E"] * 1000.0 * math.pi * dia ** 4 / 64)
    h = x[1]
    th = np.concatenate([[0], np.cumsum((kappa[1:] + kappa[:-1]) * h / 2)])
    th -= ((th[1:] + th[:-1]) * h / 2).sum() / L                     # the shaft sits on both bearings
    _same(max(abs(th[0]), abs(th[-1])), max(s["slope_rad"]))
    lim = float(job.get("max_slope_rad", B.slope_limit()))
    fat = _read(os.path.join(out, "verify", "work", "fatigue.json"))[0]
    sut, need = MAT.MATERIALS[fat["material"]]["sut"], fat["required"]
    allow = fat["Se_mpa"] * (1 / need - fat["rows"][0]["sigma_m"] / sut) * math.pi * (body or d) ** 3 / 32000.0
    peak = F * a * (1 - a) * L / 1000
    _same(fat["rows"][0]["sigma_a"], 32000 * peak / (math.pi * (body or d) ** 3))
    i = np.unique(np.append(np.arange(0, 801, 20), int(round(a * 800))))
    end = 0 if abs(th[0]) >= abs(th[-1]) else L
    worst = max(s["slope_rad"]) * 1000
    return [chart("tilt", "How far the shaft tilts along its length", ("Distance from the first bearing", "mm", x[i]), [("Tilt", np.abs(th[i]) * 1000)], ("Tilt", "thousandths of a radian"), ("Most a bearing should take", lim * 1000, "below"), (end, worst, f"At the bearing: {worst:.2f}")),
            chart("moment", "Bending along the shaft", ("Distance from the first bearing", "mm", x[i]), [("Bending moment", M[i] / 1000)], ("Bending moment", "N m"), (f"Most it can take turning for ever, with the {need:g}× margin", allow, "below"), (a * L, peak, f"Under the load: {peak:.1f} N m"))]


# ---------------------------------------------------------------- gears, key, vessel
def _through_zero(id_, title, xl, unit, x0, rows, allow, label):
    xs = _xs(0, 1.15 * x0 * max(1.0, allow / max(v for _, v in rows)))
    worst = max(v for _, v in rows)
    return chart(id_, title, (xl, unit, xs), [(k, [v * x / x0 for x in xs]) for k, v in rows], ("Stress", "MPa"), (label, allow, "below"), (x0, worst, f"At {x0:g} {unit}: {worst:.0f} MPa"))


def spur_gear(job, out, s):
    from ..cad import spur_gear as G
    T = float(job["torque_nm"]) if "torque_nm" in job else float(job["power_kw"]) * 1000.0 / (2 * math.pi * float(job["pinion_rpm"]) / 60.0)
    a = G.VELOCITY_A[job.get("profile", "milled")]
    for z, v in zip((s["pinion_teeth"], s["gear_teeth"]), s["bending_stress_mpa"]):
        _same(G.bending_stress(2000 * T / s["pitch_diameters_mm"][0], s["face_width_mm"], s["module_mm"], G.lewis_y(z) * G.THINNER, s["pitch_line_speed_ms"], a), v)
    sc, sf = s.get("surface_strength_mpa"), s.get("contact_stress_mpa")
    faces = []
    if sc and sf and s.get("contact_load_factor"):          # Hertz stress goes with the square root of the load
        xs, most = [x * x / (1.6 * T) for x in _xs(0, 1.6 * T)], sc / math.sqrt(s["contact_load_factor"])
        faces = [chart("faces", "How hard the tooth faces press on each other", ("Torque on the small gear", "N m", xs), [("Tooth faces", [sf * math.sqrt(x / T) for x in xs])], ("Stress", "MPa"), ("Most before they wear into pits, with its margin", most, "below"), (T, sf, f"At {T:g} N m: {sf:.0f} MPa"), load=2)]
    return faces + [_through_zero("teeth", "Bending stress in the teeth", "Torque on the small gear", "N m", T, list(zip((f"Small gear, {s['pinion_teeth']} teeth", f"Large gear, {s['gear_teeth']} teeth"), s["bending_stress_mpa"])), s["allowable_mpa"], f"Most allowed, with the {float(job.get('design_factor', 3.0)):g}× margin")]


def shaft_key(job, out, s):
    from ..cad import shaft_key as K, materials as MAT
    T, n, mk = float(job["torque_nm"]), float(job.get("safety_factor", 2.0)), MAT.MATERIALS[job.get("key_material", "1018_cold_drawn")]["sy"]
    weak = MAT.MATERIALS[job.get(s["weakest_part"] + "_material", "1018_cold_drawn")]["sy"]
    b, h, d = s["key_width_mm"], s["key_height_mm"], float(job["shaft_diameter_mm"])
    _same(K.stresses(T, d, b, h, s["key_length_mm"])[1], s["crushing_mpa"])
    lens = [x for x in K.LENGTHS if x <= max(float(job["hub_length_mm"]), s["key_length_mm"])]
    use = [(0.577 * mk / K.stresses(T, d, b, h, x)[0], weak / K.stresses(T, d, b, h, x)[1]) for x in lens]
    i = lens.index(s["key_length_mm"])
    return [chart("key-length", f"Strength against key length, {b} x {h} mm key", ("Key length", "mm", lens), [("Against shearing", [u[0] / n for u in use]), ("Against crushing", [u[1] / n for u in use])], ("Times what's needed", "x"), ("What's needed", 1.0, "above"), (lens[i], min(use[i]) / n, f"This key: {lens[i]} mm"))]


def pressure_vessel(job, out, s):
    p, t, allow = float(job["pressure_mpa"]), s["cap_thickness_mm"], s["stresses_mpa"]["allowed"]          # a flat plate's bending stress goes with 1 / thickness squared
    nf = float(job.get("yield_factor", 2.0))
    lo = max(1, int(t / 2))
    xs = [lo + i for i in range(int(2 * t) + 2 - lo)]
    return [_through_zero("pressure", "Stress as the pressure rises", "Pressure", "MPa", p, [*([("Wall beside the flange", s["wall_bend_mpa"])] if s.get("wall_bend_mpa") else []), ("Cap", s["cap_stress_mpa"]), ("Tube", s["stresses_mpa"]["von_mises"])], allow, f"Most allowed, with the {nf:g}× margin"),
            chart("cap", "Stress in the cap against its thickness", ("Cap thickness", "mm", xs), [("Cap", [s["cap_stress_mpa"] * (t / x) ** 2 for x in xs])], ("Stress", "MPa"), (f"Most allowed, with the {nf:g}× margin", allow, "below"), (t, s["cap_stress_mpa"], f"This cap: {t:g} mm, {s['cap_stress_mpa']:.0f} MPa"))]


CHARTS = {"clamp": clamp, "stage": stage, "screw_jack": screw_jack, "spring": spring, "shaft_bearing": shaft_bearing, "spur_gear": spur_gear, "shaft_key": shaft_key, "pressure_vessel": pressure_vessel}


def build(verb, job, out):
    """the charts of a finished run (an empty list when there is nothing true to draw)"""
    s = _read(os.path.join(out, verb + ".json"), {})
    if verb not in CHARTS or (not s and verb not in ("clamp", "screw_jack")):
        return []
    try:
        return [c for c in CHARTS[verb]({k: v for k, v in job.items() if v is not None}, out, s) if c][:2]
    except Exception:  # noqa: BLE001 - a chart that cannot be drawn truthfully is left out; the checks stand on their own
        if os.environ.get("PHLASMA_APP_STRICT"):
            raise
        return []
