"""Requirements in, a verified stepper-driven trapezoidal screw jack out.
Requirements (JSON): load_n (axial, held and raised), stroke_mm, speed_mm_s, end_condition ("pinned" K = 1, "fixed_free" K = 2, "fixed_pinned" K = 0.7, default "pinned"),
screw_material (default 1018_cold_drawn), nut ("bronze", default) and lubrication ("oiled" default or "dry"), strength_factor (default 3.0, chosen), margin (motor torque margin, default 1.5), name.
Steps: (1) the smallest single-start trapezoidal screw in SCREWS (ISO 2904 geometry: d2 = d - P/2, d3 = d - P - 2 a_c, a_c = 0.25 mm for P of 2 to 5) that passes the root checks:
combined axial stress 4 F / (pi d3^2) and torsion 16 T / (pi d3^3) by distortion energy against yield over the factor, and Euler column buckling P_cr = pi^2 E I / (K L)^2 on the root diameter with
L = stroke, over the factor (Shigley ch. 4 and 8); (2) the raising torque from the power-screw equation at the worse end of the published nut friction range (friction.py), self-locking at the
better end (a screw that does not lock needs a brake); (3) the smallest motor in the vendor chart table whose pull-out torque at the speed's rpm, at 70 % of rated current, is at least `margin` times that torque;
(4) a verify manifest with the formulas, sealed with explain.md; (5) STEP files and drawings of the screw (a plain rod, the thread cut on it) and a round bronze nut with a flange, a shopping list
and what is left to do; (6) the smallest listed thrust ball bearing that goes over the screw and whose static rating is at least FS times the load, at a speed its grease allows. It stands on a plate over the
motor and carries the screw by a collar, so the motor's own bearings carry no load. Its life at this speed is worked out and reported.
Limits: the collar's hold on the thread, the plate, its posts and the coupling are not checked; nut thread bearing pressure and wear are NOT checked (no sourced allowable here; the pressure is reported), no friction in the thrust bearing, rod-end fixity is the chosen K, no
acceleration load, nothing built or tested."""
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, generator_contract as GC

# (nominal diameter mm, pitch mm = lead for a single start) trapezoidal threads, ISO 2904 geometry; the formulas are from the standard as quoted, not fetched from it
SCREWS = [(10, 2), (12, 3), (14, 4), (16, 4), (20, 4), (24, 5)]
WHIRL = {"pinned": math.pi, "fixed_free": 1.8751, "fixed_pinned": 3.9266}          # first root of the beam frequency equation for the same ends
K_END = {"pinned": 1.0, "fixed_free": 2.0, "fixed_pinned": 0.7}


def geometry(d, P):
    ac = 0.25 if P <= 5 else 0.5
    return {"d": d, "P": P, "d2": d - 0.5 * P, "d3": d - P - 2 * ac}


# thread diameter -> body, flange, bolt circle, hole, length, flange thickness of the nut. 16 and up: Neff's EFM flanged bronze nuts (TGT catalogue table, six holes). 10: the body, flange,
# hole and length of Accu's Tr10x2 flanged bronze nut, its bolt circle put halfway by me. 12 and 14 take the 16 mm nut's outside: my choice, no maker's table read.
NUTS = {10: (25.0, 42.0, 34.0, 5.0, 25.0, 10.0), 12: (28.0, 48.0, 38.0, 6.0, 44.0, 12.0), 14: (28.0, 48.0, 38.0, 6.0, 44.0, 12.0), 16: (28.0, 48.0, 38.0, 6.0, 44.0, 12.0),
        20: (32.0, 55.0, 45.0, 7.0, 44.0, 12.0), 24: (32.0, 55.0, 45.0, 7.0, 44.0, 12.0)}
END = 10.0                # mm of screw left past the nut at each end of its travel

# single-direction thrust ball bearings with a flat seat: bore, outside, height mm, Ca, C0a N, speed limit with grease 1/min, least diameter of the shoulder that carries the shaft washer mm.
# NSK, www.nsk.com/engineering/products/bearings/ball-bearings/thrust-ball-bearings/single-direction-thrust-ball-bearings.html, and the same table in the Rolling Bearings catalogue E1102m; both read 2 Jan 2027
THRUST = {"51100": (10, 24, 9, 10100, 14000, 6700, 18), "51200": (10, 26, 11, 12800, 17100, 6000, 20), "51101": (12, 26, 9, 10400, 15400, 6700, 20), "51201": (12, 28, 11, 13300, 19000, 5600, 22), "51102": (15, 28, 9, 10600, 16800, 6300, 23), "51202": (15, 32, 12, 16700, 24800, 5000, 25),
          "51103": (17, 30, 9, 11400, 19500, 6000, 25), "51203": (17, 35, 12, 17300, 27300, 4800, 28), "51104": (20, 35, 10, 15100, 26600, 5300, 29), "51204": (20, 40, 14, 22500, 37500, 4300, 32), "51105": (25, 42, 11, 19700, 37000, 4800, 35), "51205": (25, 47, 15, 28000, 50500, 3800, 38)}
FS = 2.0                  # static load factor f_s = C0 / P0 with P0 = Fa. 2.0 is the most NSK asks of a ball bearing (for quiet running; 1.5 under shock, 1.0 usual): catalogue E1102m, table 5.8 and eq. 5.33, p. A32
# collar that carries the screw on the bearing: outside, width mm, part. Ruland threaded collars: 24 x 9 and 28 x 11 as listed by zoro.com for AMTCL-10-2-SS and AMTCL-12-3-SS, 40 x 15 from
# Ruland's own sheet of AMTCL-20-4-F (docs.rs-online.com/49a4/A700000013916810.pdf). For the other threads no listed one was found: one to make, its size my choice
COLLARS = {10: (24.0, 9.0, "Ruland AMTCL-10-2-SS"), 12: (28.0, 11.0, "Ruland AMTCL-12-3-SS"), 14: (30.0, 12.0, ""), 16: (34.0, 13.0, ""), 20: (40.0, 15.0, "Ruland AMTCL-20-4-F"), 24: (46.0, 16.0, "")}


def thrust(d, F, rpm=0.0):
    """the thrust bearing under a screw of this size -> its sizes and ratings, f_s and L10h, or None when no listed one is strong and fast enough"""
    bore = min(b[0] for b in THRUST.values() if b[0] >= d)
    for name, (b, D, T, Ca, C0a, grease, da) in sorted(THRUST.items(), key=lambda q: q[1][4]):
        if b == bore and C0a >= FS * F and rpm <= grease:
            return {"name": name, "bore": b, "outside": D, "height": T, "Ca_n": Ca, "C0a_n": C0a, "grease_rpm": grease, "shoulder": da, "static_factor": C0a / F if F else None, "L10h": (Ca / F) ** 3 * 1e6 / (60 * rpm) if F and rpm else None}
    return None


def foot(s):
    """heights in mm of what stands between the motor and the nut, from the top of the plate that the bearing stands on (z = 0), for a summary: the bearing, the collar on it, and below, the plate,
    the coupling in the gap over the motor, and how far the screw reaches down into it. The plate and the gap are our own layout"""
    d = s["geometry"]["d"]
    b = s.get("thrust") or thrust(d, 0.0)
    od, wide, part = COLLARS[int(d)]
    plate, coupling = 8.0 if d < 16 else 12.0, {"od": round(1.9 * d + 2, 1), "long": round(2.4 * d + 6, 1)}
    gap = coupling["long"] + 4.0
    return {"bearing": b, "collar": {"od": od, "wide": wide, "part": part}, "nut": b["height"] + wide + END, "plate": plate, "coupling": coupling, "gap": gap, "below": plate + 2.0 + coupling["long"] / 2, "motor": -(plate + gap)}


def nut_size(d):
    return dict(zip(("body", "flange", "circle", "hole", "length", "flange_t"), NUTS[int(d)]))


def rod_length(s, stroke):
    f = foot(s)
    return stroke + nut_size(s["geometry"]["d"])["length"] + f["nut"] + END + f["below"]


def nut_solid(d, P):
    """centred on its length, the flange at the top; bored to the thread's core diameter D1 = d - P (ISO 2904), ready to tap"""
    from build123d import Axis, Cylinder, Pos, chamfer
    k = nut_size(d)
    s = Cylinder(k["body"] / 2, k["length"]) + Pos(0, 0, (k["length"] - k["flange_t"]) / 2) * Cylinder(k["flange"] / 2, k["flange_t"])
    round_ = s.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE").sort_by(Axis.Z)
    s = chamfer([e for e in round_ if abs(e.radius - k["body"] / 2) > 1e-6 or e.center().Z < 0], 0.5)
    s = s - Cylinder((d - P) / 2, k["length"] + 2)
    return s - [Pos(k["circle"] / 2 * math.cos(i * math.pi / 3), k["circle"] / 2 * math.sin(i * math.pi / 3), k["length"] / 2) * Cylinder(k["hole"] / 2, 3 * k["flange_t"]) for i in range(6)]


def rod_solid(d, P, long):
    from build123d import Cylinder, chamfer
    rod = Cylinder(d / 2, long)
    return chamfer(rod.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE"), P / 2)


def _deliver(s, req, mat, out, log):
    d, P, k, S = s["geometry"]["d"], s["geometry"]["P"], nut_size(s["geometry"]["d"]), DL.size
    L, h = s["screw_length_mm"], k["length"] / 2
    rod = rod_solid(d, P, L)
    files = {}
    for nm, solid, title, m, info, dims in (
            ("screw", rod, "Jack screw", mat, f"Trapezoidal thread {s['screw']}, right hand, over the full length. Cut from rolled bar.", [S("Length", L, (d / 2, 0, -L / 2), (d / 2, 0, L / 2), "right"), S("Thread", d, (-d / 2, 0, L / 2), (d / 2, 0, L / 2), "diameter")]),
            ("nut", nut_solid(d, P), "Jack nut", req.get("nut", "bronze"), f"Bore {d - P:g} mm, then tap {s['screw']}. Six holes {k['hole']:g} mm through the flange.",
             [S("Body", k["body"], (-k["body"] / 2, 0, -h), (k["body"] / 2, 0, -h), "diameter"), S("Flange", k["flange"], (-k["flange"] / 2, 0, h), (k["flange"] / 2, 0, h), "diameter"), S("Bolt circle", k["circle"], (-k["circle"] / 2, 0, h), (k["circle"] / 2, 0, h), "diameter"),
              S("Bore", d - P, (-(d - P) / 2, 0, -h), ((d - P) / 2, 0, -h), "diameter"), S("Length", 2 * h, (k["flange"] / 2, 0, -h), (k["flange"] / 2, 0, h), "right"), S("Flange thickness", k["flange_t"], (-k["flange"] / 2, 0, h - k["flange_t"]), (-k["flange"] / 2, 0, h), "left")])):
        f, _ = DL.part(out, nm, solid, title, dims, info=info, log=log, material=m, bought=True)
        files.update(f)
    b, c = s["thrust"], foot(s)["collar"]
    screw_d = int(k["hole"]) - 1 if k["hole"] < 7 else 6
    files.update(DL.lists(out, [
        DL.item(f"Trapezoidal screw {s['screw']}", 1, f"{L:g} mm long, right hand", "Ready-rolled bar is cheaper than cutting the thread."), DL.item(f"Flanged nut {s['screw']}", 1, f"{req.get('nut', 'bronze')}, {k['flange']:g} mm flange", "Or make it from the file."),
        DL.item(f"Stepper motor {s['motor']}", 1, "with a driver and a supply"), DL.item("Shaft coupling", 1, f"motor shaft to {d:g} mm", "It only turns the screw. It carries none of the load."), DL.item("Thrust bearing", 1, f"NSK {b['name']}, {b['bore']} x {b['outside']} x {b['height']} mm", f"Carries the load at the foot of the screw. Rated for {b['C0a_n'] / 1000:g} kN standing still. Any maker's {b['name']} has the same size; check its rating."),
        DL.item(f"Collar {s['screw']}", 1, f"{c['part']}, {c['od']:g} x {c['wide']:g} mm" if c["part"] else f"threaded, {c['od']:g} mm across, {c['wide']:g} mm wide", "Clamps on the thread and sits on the bearing." + ("" if c["part"] else " No listed one was found: make it from the nut's bar, and pin it.")),
        DL.item(f"Screw M{screw_d}", 6, "class 8.8", "Through the nut's flange.")],
        [f"Stand the {b['name']} bearing on a plate fixed over the motor, with the wider of its two holes at the bottom. Clamp the collar on the screw so that it rests on the bearing and the coupling carries nothing." + (f" The bearing's hole is {b['bore'] - d:g} mm wider than the screw: turn a step on the collar to centre it." if b["bore"] > d else ""),
         "The plate under the bearing and its posts aren't designed here. They carry the whole load.", "Keep the nut from turning: bolt its flange to the part it lifts and guide that part.",
         f"Oil the screw. Its thread carries {s['nut_pressure_mpa']:.1f} MPa in the nut at {s['rubbing_speed_m_min']:.1f} m/min; wear is not checked, so ask the nut's maker."]))
    return files


def critical_rpm(d3, L, E_gpa, ends):
    """first bending critical speed of the bare screw on its root diameter: (lam / L)^2 sqrt(E I / (rho A)), steel 7850 kg/m^3"""
    return (WHIRL[ends] / (L / 1000.0)) ** 2 * math.sqrt(E_gpa * 1e9 / 7850.0) * d3 / 4000.0 * 60.0 / (2 * math.pi)


def screw_jack(job, out, log, **opts):
    from . import verify as VF, materials as MAT, friction as FR, friction_data as FD, vendor as V
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("load_n", "stroke_mm", "speed_mm_s"):
        if k not in req:
            raise BadJob(f"screw_jack: requirements need {k!r}")
    GC.check_requirements("screw_jack", req, positive=("load_n", "stroke_mm", "speed_mm_s"), factors=("strength_factor", "margin"), known=("end_condition", "screw_material", "nut", "lubrication",))
    if req.get("end_condition", "pinned") not in K_END:
        raise BadJob(f"screw_jack: end_condition must be one of {sorted(K_END)}")
    os.makedirs(out, exist_ok=True)
    F, L, v = float(req["load_n"]), float(req["stroke_mm"]), float(req["speed_mm_s"])
    K = K_END[req.get("end_condition", "pinned")]
    mat = req.get("screw_material", "1018_cold_drawn")
    m = MAT.MATERIALS[mat]
    nf = float(req.get("strength_factor", 3.0))
    margin = float(req.get("margin", 1.5))
    mu_lo, mu_hi = FD.mu_range("steel", req.get("nut", "bronze"), req.get("lubrication", "oiled"))
    chosen = motor = None
    strong = 0
    last = whips = weak = bearing = None
    for room, (d, P) in [(r, x) for r in (1.1, 1.0) for x in SCREWS]:          # 1.1 times what is needed first (a choice made here), then a plain pass
        g = geometry(d, P)
        T = FR.power_screw_torque(F, P, g["d2"], mu_hi)               # N m, worse end
        sig = 4 * F / (math.pi * g["d3"] ** 2)
        tau = 16 * T * 1000.0 / (math.pi * g["d3"] ** 3)
        vm = math.sqrt(sig ** 2 + 3 * tau ** 2)
        Icr = math.pi * g["d3"] ** 4 / 64.0
        Pcr = math.pi ** 2 * m["E"] * 1000.0 * Icr / (K * L) ** 2
        if not (m["sy"] / vm >= nf * room and Pcr / F >= nf * room):
            continue
        if math.pi * mu_lo / math.cos(math.radians(15)) * g["d2"] < P:
            continue                                                  # would not self-lock at the better friction end: its own record row would fail
        strong += 1
        rpm = v / P * 60.0
        if rpm > 0.8 * critical_rpm(g["d3"], L, m["E"], req.get("end_condition", "pinned")):
            whips = f"Tr{d}x{P} at {rpm:.0f} rpm"
            continue
        bearing = thrust(d, F, rpm)
        if bearing is None:
            weak = f"Tr{d}x{P} at {rpm:.0f} rpm"
            continue
        last = (f"Tr{d}x{P}", T, rpm)
        for name, mt in V.PULLOUT.items():
            if mt.get("output_is_gearbox"):
                continue
            avail = V.pullout_nm(name, rpm, 0.7 * mt["rated_a"])
            if avail >= margin * T * room:
                motor = (name, avail)
                break
        if motor:
            chosen = {**g, "T_nm": T, "sigma": sig, "tau": tau, "vm": vm, "Pcr_n": Pcr}
            break
    if chosen is None and strong == 0:
        raise BadJob("screw_jack: no listed screw (Tr10x2 to Tr24x5) passes the strength, buckling and self-lock rows at this load and stroke")
    if chosen is None and last is None and weak:
        raise BadJob(f"screw_jack: no listed thrust bearing that fits round the screw carries {F:g} N with a static factor of {FS:g} at this speed (last tried {weak}); lower the load or the speed")
    if chosen is None and last is None:
        raise BadJob(f"screw_jack: every screw strong enough turns faster than 80 % of its first critical speed over {L:g} mm and would whip (last tried {whips}); lower the speed, shorten the stroke or fix the ends")
    if chosen is None:
        raise BadJob(f"screw_jack: no listed motor delivers {margin:g}x of the raising torque on any screw that passes the strength rows (last tried {last[0]}: {last[1]:.3f} N m at {last[2]:.0f} rpm); lower the speed or add a reducer")
    P = chosen["P"]
    log("picked", screw=f"Tr{chosen['d']}x{P}", motor=motor[0])
    rpm = v / P * 60.0
    locks = FR.power_screw_self_locks(P, chosen["d2"], mu_lo)
    man = {"name": req.get("name", "screw_jack"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "screw root von Mises stress (axial plus torsion) against yield over the factor", "expr": f"{m['sy'] / nf} / {chosen['vm']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"Tr{chosen['d']}x{P}: root d3 {chosen['d3']:g} mm, axial {chosen['sigma']:.1f} MPa, torsion {chosen['tau']:.1f} MPa, Sy {m['sy']} MPa ({mat}, materials.py), factor {nf:g} chosen"},
               {"name": "Euler column buckling load over the load times the factor", "expr": f"{chosen['Pcr_n']} / ({F} * {nf})", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"P_cr = pi^2 E I / (K L)^2, E {m['E']} GPa, I of the root diameter, K {K:g} ({req.get('end_condition', 'pinned')}), L {L:g} mm; slenderness not checked against the Johnson limit (Euler is used throughout)"},
               {"name": "motor pull-out torque at the speed over the raising torque", "expr": f"{motor[1]} / {chosen['T_nm']}", "limit": margin, "op": ">=", "unit": "x",
                "source": f"{motor[0]} chart at {rpm:.0f} rpm and 70 % of rated current (vendor.py, StepperOnline) against the raising torque {chosen['T_nm']:.3f} N m at friction {mu_hi:g} (worse end of the published range for steel on {req.get('nut', 'bronze')}, {req.get('lubrication', 'oiled')}); no collar friction"},
               {"name": "first critical (whip) speed of the screw over its speed", "expr": f"{critical_rpm(chosen['d3'], L, m['E'], req.get('end_condition', 'pinned'))} / {rpm}", "limit": 1.25, "op": ">=", "unit": "x",
                "source": "bare screw on its root diameter over the stroke, steel, same ends as the buckling row; run at most at 80 % of it (Thomson and MISUMI ball screw guides)"},
               {"name": "thrust bearing under the screw: static rating over the load", "expr": f"{bearing['C0a_n']} / {F}", "limit": FS, "op": ">=", "unit": "x",
                "source": f"NSK {bearing['name']}, {bearing['bore']} x {bearing['outside']} x {bearing['height']} mm: C0a {bearing['C0a_n']} N against the load {F:g} N, P0 = Fa; f_s 2.0 is the most NSK asks of a ball bearing (catalogue E1102m, table 5.8); L10 {bearing['L10h']:.0f} h of lifting at {rpm:.0f} rpm from Ca {bearing['Ca_n']} N (ISO 281, (Ca / P)^3); grease allows {bearing['grease_rpm']} rpm"},
               {"name": "screw self-locks at the better end of the friction range", "expr": f"{math.pi * mu_lo / math.cos(math.radians(15)) * chosen['d2']} / {P}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"pi mu' d2 >= lead with mu {mu_lo:g}, 30 degree thread (friction.py); a vibrating load can still back-drive a screw that locks statically"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    summary = {"requirements": req, "screw": f"Tr{chosen['d']}x{P}", "geometry": {k: chosen[k] for k in ("d", "P", "d2", "d3")}, "raising_torque_nm": chosen["T_nm"],
               "buckling_load_n": chosen["Pcr_n"], "von_mises_mpa": chosen["vm"], "motor": motor[0], "motor_torque_nm": motor[1], "rpm": rpm, "nut": nut_size(chosen["d"]), "screw_length_mm": rod_length({"geometry": chosen, "thrust": bearing}, L), "thrust": bearing, "nut_pressure_mpa": F * P / (math.pi * chosen["d2"] * (P / 2) * nut_size(chosen["d"])["length"]),
               "rubbing_speed_m_min": math.pi * chosen["d2"] * rpm / 1000.0, "self_locks": bool(locks),
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "screw_jack.json"), "w"), indent=1, default=float)
    files = _deliver(summary, req, mat, out, log)
    return {"outputs": {"summary": os.path.join(out, "screw_jack.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"screw": summary["screw"], "motor": motor[0], "verified": summary["verified"]}}
