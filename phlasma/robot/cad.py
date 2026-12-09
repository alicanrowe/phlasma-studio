"""Geometry of the gantry design: every part as an exact solid (STEP), flat plates for cutting (DXF), printed parts (STL).
Built from the numbers of the chosen parts, so the plates change shape when the parts do (motor flange, wheel bore, tube size).
Bought parts are drawn as envelopes (box, cylinder) of their real outside dimensions; the vendor drawing wins over this envelope."""
import math

import numpy as np
from shapely import affinity
from shapely.geometry import Point, box as sbox

from phlasma.cad.part import Model, frame

T_PLATE = 4.7625        # 3/16 in plate (0.187 in in buildable_rules.json): thick enough for these loads, and thin enough that an M5 clearance hole (5.5 mm) is not smaller than the plate, which cutting services require
HOLE_M5, HOLE_M4, HOLE_M3 = 5.5, 5.0, 3.4   # M4 hole 5.0: loose fit, so a motor flange can be nudged and the hole is not smaller than the plate
PLATE_MAT = "aluminium"
SHEET_MM = (2440.0, 1220.0)


def _holes(poly, pts, d):
    for x, y in pts:
        poly = poly.difference(Point(x, y).buffer(d / 2.0, 24))
    return poly


def _rect(x0, y0, x1, y1, r=5.0):
    return sbox(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, 12)


def _nema(cx, cy, motor):
    p = motor["perf"]["bolt_pitch_mm"] / 2.0
    return [(cx + sx * p, cy + sy * p) for sx in (-1, 1) for sy in (-1, 1)]


def _tube(w, h, t, L, axis):
    """rectangular tube, w x h cross-section (x, z for a Y tube...), length L along axis; centred on the origin. axis in 'x','y','z'."""
    from build123d import Box, Pos, Rot
    outer = Box(w, h, L)
    inner = Box(w - 2 * t, h - 2 * t, L + 2)
    s = outer - inner
    return s


def _place(shape, c, rot=(0, 0, 0)):
    from build123d import Pos, Rot
    return Pos(*c) * Rot(*rot) * shape


def build(design, spec):
    from build123d import Box, Cylinder, Pos, Rot
    d, pk, st = design["derived"], design["pick"], design["structure"]
    rail, beam, leg, wheel = pk["rail"], pk["beam"], pk["leg"], pk["wheel"]
    mot = pk["motors"]
    m = Model(f"gantry_{spec['task']}", "mm", "robot", sheet={"w": SHEET_MM[0], "h": SHEET_MM[1], "margin": 8.0, "thick": T_PLATE})
    info = {"custom": [], "cuts": {}, "lengths_mm": {}, "printed": [], "notes": []}
    G = d["gauge_m"] * 1000
    Lr = d["rail_len_m"] * 1000
    wr, hr = rail["perf"]["w_mm"], rail["perf"]["h_mm"]
    wd = wheel["perf"]["diameter_mm"]
    wb = st["wheelbase_m"] * 1000
    t = T_PLATE
    xc = wb / 2 + 45
    z_ax = hr + wd / 2
    zm = hr - 8
    fx = mot["X"]["perf"]["frame_mm"]
    y_p = G / 2 + wr / 2 + 12                                     # inner face of the end plates, |y|
    wl, hl = leg["perf"]["w_mm"], leg["perf"]["h_mm"]            # leg: x-extent hl (deep), y-extent wl
    wbm, hbm = beam["perf"]["w_mm"], beam["perf"]["h_mm"]
    z_leg0 = z_ax + wd / 2 + 8
    z_bb = d["beam_bottom_mm"]
    z_bt = z_bb + hbm
    z_leg1 = z_bt + 40
    beam_len = 2 * (y_p - wl)
    info["lengths_mm"].update({"rail": Lr, "beam": beam_len, "leg": z_leg1 - z_leg0})

    def tube_solid(name, prof, ex, ey, ez, c, role="bought", material="aluminium", **meta):
        """tube with its x,y,z extents ex,ey,ez (one is the length), wall t, centred at c."""
        pt = prof["perf"]["geometry"]["t"]
        outer = Box(ex, ey, ez)
        ln = max(ex, ey, ez)
        ix, iy, iz = (ex - 2 * pt if ex != ln else ex + 2, ey - 2 * pt if ey != ln else ey + 2, ez - 2 * pt if ez != ln else ez + 2)
        s = Pos(*c) * (outer - Box(ix, iy, iz))
        m.solid(name, s, material, role, profile=prof["id"], **meta)

    # ---- rails
    for side, sy in (("L", -1), ("R", 1)):
        tube_solid(f"rail_{side}", rail, Lr, wr, hr, (Lr / 2, sy * G / 2, hr / 2), cut_mm=Lr)
    # ---- end plates (wheels, X motor), legs
    ends = {}
    for side, sy in (("L", -1), ("R", 1)):
        x0, x1 = xc - wb / 2 - 38, xc + wb / 2 + 38
        z_lo = zm - max(fx / 2, 22) - 14
        z_hi = z_leg0 + 150
        poly = _rect(x0, z_lo, x1, z_hi)
        axle = [(xc - wb / 2, z_ax), (xc + wb / 2, z_ax)]
        poly = _holes(poly, axle, wheel["perf"]["bore_mm"] + 0.4)
        poly = _holes(poly, _nema(xc, zm, mot["X"]), HOLE_M4)
        poly = poly.difference(Point(xc, zm).buffer(mot["X"]["perf"]["pilot_d_mm"] / 2 + 0.5, 48))
        leg_x0 = xc - hl / 2
        legb = [(leg_x0 + hl * f, z_leg0 + 40 + k * 70) for f in ((0.5,) if hl < 40 else (0.3, 0.7)) for k in (0, 1)]
        poly = _holes(poly, legb, HOLE_M5)
        # plate occupies |y| in [y_p, y_p + t] on its side; extruded along +y from y0
        y0 = -(y_p + t) if sy < 0 else y_p
        M = frame((1, 0, 0), (0, 0, 1), (0, 1, 0), (0, y0, 0))
        m.plate(f"end_plate_{side}", poly, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
        ends[side] = poly
        # wheels (cylinders, axis along y), centre y over the rail
        for sx in (-1, 1):
            wc = (xc + sx * wb / 2, sy * G / 2, z_ax)
            m.solid(f"wheel_{side}{'f' if sx > 0 else 'r'}", Pos(*wc) * Rot(90, 0, 0) * Cylinder(wd / 2, wheel["perf"]["width_mm"]), "steel", "bought", part=wheel["id"])
        # X motor: body outboard of the plate, shaft through
        fr, ln = fx, mot["X"]["perf"]["length_mm"]
        yb = sy * (y_p + t + ln / 2)
        m.solid(f"motor_X_{side}", Pos(xc, yb, zm) * Box(fr, ln, fr), "steel", "bought", part=mot["X"]["id"])
        # leg: x-extent hl, y-extent wl, inside face of the plate
        yl = sy * (y_p - wl / 2)
        tube_solid(f"leg_{side}", leg, hl, wl, z_leg1 - z_leg0, (xc, yl, (z_leg0 + z_leg1) / 2), cut_mm=z_leg1 - z_leg0)
    # ---- beam (x-extent wbm, y-extent beam_len, z-extent hbm)
    tube_solid("beam", beam, wbm, beam_len, hbm, (xc, 0, z_bb + hbm / 2), cut_mm=beam_len)
    # beam brackets: YZ plate on the +x face joining leg and beam
    xb = xc + max(hl, wbm) / 2 + t / 2
    for side, sy in (("L", -1), ("R", 1)):
        y_in = sy * (y_p - wl)
        y_lo, y_hi = sorted((sy * (y_p - wl - 90), sy * (y_p - 4)))
        z_lo, z_hi = z_bb - 20, z_bt + 30
        poly = _rect(y_lo, z_lo, y_hi, z_hi)
        pts = [(y_lo + 20, z_lo + 22), (y_lo + 20, z_hi - 22), (y_hi - 20, z_lo + 22), (y_hi - 20, z_hi - 22)]
        poly = _holes(poly, pts, HOLE_M5)
        M = frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (xb - t / 2, 0, 0))
        m.plate(f"beam_bracket_{side}", poly, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    # ---- carriage plate on +x of the beam; wheels over beam top and bottom
    wcar = 150.0
    ycar = 0.0
    z_cb, z_ct = z_bb - wd - 22, z_bt + wd + 22
    xcp = xc + wbm / 2 + wheel["perf"]["width_mm"] / 2 + 8 + t / 2
    xcp = max(xcp, xb + t + 2)
    poly = _rect(ycar - wcar / 2, z_cb, ycar + wcar / 2, z_ct)
    car_w = [(ycar + sy * 45, z_bt + wd / 2) for sy in (-1, 1)] + [(ycar + sy * 45, z_bb - wd / 2) for sy in (-1, 1)]
    poly = _holes(poly, car_w, wheel["perf"]["bore_mm"] + 0.4)
    wcol, hcol = leg["perf"]["w_mm"], leg["perf"]["h_mm"]
    col_pts = [(ycar + sy * (wcol / 2 - 6) * 0 + sy * 25, zz) for sy in (-1, 1) for zz in ((z_ct + z_cb) / 2 - 40, (z_ct + z_cb) / 2 + 40)]
    poly = _holes(poly, col_pts, HOLE_M5)
    M = frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (xcp - t / 2, 0, 0))
    m.plate("carriage_plate", poly, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    for i, (y, z) in enumerate(car_w):
        wcn = (xcp - t / 2 - 3 - wheel["perf"]["width_mm"] / 2 + 0, y, z)
        m.solid(f"carriage_wheel_{i + 1}", Pos(xc, y, z) * Rot(0, 90, 0) * Cylinder(wd / 2, wheel["perf"]["width_mm"]), "steel", "bought", part=wheel["id"])
    # ---- Z column on the carriage plate, +x side; tool plate rides on it
    z_tip_min = 30.0
    z_trav = d["z_travel_m"] * 1000
    tool_plate_h = 170.0
    z_col0 = z_tip_min + 110 + 20                                         # lowest the tool plate bottom can reach, minus a stop
    z_tp_top_max = z_col0 + 20 + tool_plate_h + z_trav
    z_col1 = z_tp_top_max + 90
    col_x = xcp + t / 2 + hcol / 2
    tube_solid("z_column", leg, hcol, wcol, z_col1 - z_col0, (col_x, ycar, (z_col0 + z_col1) / 2), cut_mm=z_col1 - z_col0)
    info["lengths_mm"]["z_column"] = z_col1 - z_col0
    # Z motor on a top plate, shaft down to the leadscrew, which runs beside the column on +x and +y of the tool plate's centre
    fz = mot["Z"]["perf"]["frame_mm"]
    scr_x = col_x + hcol / 2 + 3 + T_PLATE + 14
    scr_y = ycar + 80.0
    ztp_poly = _rect(col_x - hcol / 2 - 10, ycar - wcol / 2 - 12, max(scr_x + fz / 2 + 12, col_x + hcol / 2 + 12), scr_y + fz / 2 + 12)
    ztp_poly = _holes(ztp_poly, _nema(scr_x, scr_y, mot["Z"]), HOLE_M4)
    ztp_poly = ztp_poly.difference(Point(scr_x, scr_y).buffer(mot["Z"]["perf"]["pilot_d_mm"] / 2 + 0.5, 48))
    small = min(hcol, wcol) < 40                                      # a small tube takes one bolt into an end plug instead of four
    ztp_poly = _holes(ztp_poly, [(col_x, ycar)] if small else [(col_x + sx * (hcol / 2 - 8), ycar + sy * (wcol / 2 - 8)) for sx in (-1, 1) for sy in (-1, 1)], HOLE_M5)
    info['notes'].append('Z column takes its top plate with one M5 bolt into a threaded end plug' if small else 'Z column takes its top plate with four M5 bolts')
    M = frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, z_col1))
    m.plate("z_top_plate", ztp_poly, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    m.solid("motor_Z", Pos(scr_x, scr_y, z_col1 + t + mot["Z"]["perf"]["length_mm"] / 2) * Box(fz, fz, mot["Z"]["perf"]["length_mm"]), "steel", "bought", part=mot["Z"]["id"])
    scr_len = z_col1 - z_col0 + 40
    sd = pk["screw"]["perf"]["diameter_mm"]
    m.solid("leadscrew", Pos(scr_x, scr_y, z_col1 - scr_len / 2) * Cylinder(sd / 2, scr_len), "steel", "bought", part=pk["screw"]["id"])
    info["lengths_mm"]["leadscrew"] = scr_len
    # tool plate: plate on the +x side of the column carrying the nut and the tool holder; wheels on the column's faces
    z_tp_bot = z_col0 + 20 + z_trav * 0.35                                  # drawn mid travel
    tp_poly = _rect(scr_x - 30, ycar - 55, scr_x + 30, ycar + 55) if False else None
    tp_x0, tp_x1 = col_x - hcol / 2 - 4, scr_x + 28
    poly = _rect(ycar - 60, 0, ycar + 60, tool_plate_h)          # (y, z-local)
    nut_hole = Point(ycar, 0).buffer(0)
    tp_pts = [(ycar + sy * 40, 30 + k * 110) for sy in (-1, 1) for k in (0, 1)]
    poly = _holes(poly, tp_pts, HOLE_M5)
    M = frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (col_x + hcol / 2 + 3, 0, z_tp_bot))
    m.plate("tool_plate", poly, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    # nut bracket: horizontal plate on top of the tool plate that carries the leadscrew nut (hole for the nut body)
    nb = _rect(col_x + hcol / 2 + 3, 20, scr_x + 22, scr_y + 22)
    nb = nb.difference(Point(scr_x, scr_y).buffer(8.5, 32))
    nb = _holes(nb, [(col_x + hcol / 2 + 3 + t / 2 + 0.0 + 0.0 + 3, 40), (col_x + hcol / 2 + 3 + t / 2 + 3, 80)], HOLE_M5) if False else nb
    m.plate("nut_bracket", nb, frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, z_tp_bot + tool_plate_h)), t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    # tool holder: printed block if the person has a printer, else two clamp plates
    pb = spec["fab"].get("printer_bed_mm")
    tx = col_x + hcol / 2 + 3 + t + 2
    bore = 12.0
    if pb and max(40, 80) <= min(pb[0], pb[1]):
        blk = Box(36, 70, 84)
        blk = blk - (Pos(0, 0, 0) * Rot(0, 0, 0) * Cylinder(bore / 2, 100))
        blk = blk - Pos(0, 0, 30) * Box(40, 2.4, 20) # clamp slit
        blk = blk - Pos(0, 20, 0) * Rot(0, 90, 0) * Cylinder(HOLE_M5 / 2, 60) - Pos(0, -20, 0) * Rot(0, 90, 0) * Cylinder(HOLE_M5 / 2, 60)
        m.solid("tool_holder", Pos(tx + 22, ycar, z_tp_bot - 20) * blk, "abs", "part", process="3D print, PETG or ASA, 0.2 mm layers, 4 walls, 40 % infill", custom=True, printed=True)
        info["printed"].append("tool_holder")
    else:
        hp_ = _rect(-30, -50, 30, 50)
        hp_ = _holes(hp_, [(0, -35), (0, 35), (0, 0)], HOLE_M5).difference(Point(0, 0).buffer(bore / 2, 32)) if False else _holes(hp_, [(-20, -35), (20, -35), (-20, 35), (20, 35)], HOLE_M5).difference(Point(0, 0).buffer(bore / 2, 32))
        M = frame((0, 1, 0), (1, 0, 0), (0, 0, 1), (tx + 8, 0, z_tp_bot - 10))
        m.plate("tool_clamp_plate", _holes(_rect(-30, -50, 30, 50), [(-20, -35), (20, -35), (-20, 35), (20, 35)], HOLE_M5).difference(Point(0, 0).buffer(bore / 2, 32)), frame((1, 0, 0), (0, 1, 0), (0, 0, 1), (tx + 30, ycar, z_tp_bot - 14 - t)), t, material=PLATE_MAT, process="waterjet or laser, 6061, 3/16 in", custom=True)
        info["notes"].append("no printer: the tool is held by a clamp plate cut from sheet instead of a printed holder")
    m.solid("tool", Pos(tx + (22 if pb else 30), ycar, z_tp_bot - 70) * Cylinder(5, 120), "brass", "bought", part="tool head")
    for i, (y, z) in enumerate([(ycar + sy * 40, z_tp_bot + 30 + k * 110) for sy in (-1, 1) for k in (0, 1)]):
        pass
    # ---- Y drive: motor plate at the +y end of the beam on its -x face, idler plate at the -y end
    fy = mot["Y"]["perf"]["frame_mm"]
    xm = xc - wbm / 2 - t / 2 - 1
    zmy = z_bt + 12
    ymy = beam_len / 2 - 20 - fy / 2
    pol = _rect(ymy - fy / 2 - 25, z_bb - 15, ymy + fy / 2 + 25, zmy + fy / 2 + 14)
    pol = _holes(pol, _nema(ymy, zmy, mot["Y"]), HOLE_M4).difference(Point(ymy, zmy).buffer(mot["Y"]["perf"]["pilot_d_mm"] / 2 + 0.5, 48))
    pol = _holes(pol, [(ymy - fy / 2 - 12, z_bb + 5), (ymy + fy / 2 + 12, z_bb + 5)], HOLE_M5)
    M = frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (xm - t / 2, 0, 0))
    m.plate("y_motor_plate", pol, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    m.solid("motor_Y", Pos(xm - t / 2 - mot["Y"]["perf"]["length_mm"] / 2, ymy, zmy) * Box(mot["Y"]["perf"]["length_mm"], fy, fy), "steel", "bought", part=mot["Y"]["id"])
    ip = _rect(-beam_len / 2 + 20, z_bb - 15, -beam_len / 2 + 110, z_bt + 24)
    ip = _holes(ip, [(-beam_len / 2 + 40, z_bb + 5), (-beam_len / 2 + 90, z_bb + 5), (-beam_len / 2 + 65, z_bt + 4)], HOLE_M5)
    M = frame((0, 1, 0), (0, 0, 1), (1, 0, 0), (xm - t / 2, 0, 0))
    m.plate("y_idler_plate", ip, M, t, material=PLATE_MAT, grain="u", process="waterjet or laser, 6061, 3/16 in", custom=True)
    info.update({"geometry": dict(xc=xc, z_ax=z_ax, G=G, y_p=y_p, z_bb=z_bb, z_bt=z_bt, z_col0=z_col0, z_col1=z_col1, wb=wb, home_x=xc)})
    info["custom"] = [p.name for p in m.parts if p.meta.get("custom")]
    return m, info


def plate_dxf(model, folder):
    """one DXF per custom plate with the cut layers the cutting services expect (CUT_INNER first, CUT_OUTER last), plus a nested sheet set."""
    import os
    import ezdxf
    from ezdxf import units as dxu
    from phlasma.cad import export
    os.makedirs(folder, exist_ok=True)
    out = []
    for p in model.parts:
        if p.kind != "plate":
            continue
        g = p.poly
        doc = ezdxf.new("R2010")
        doc.units = dxu.MM
        doc.layers.add("CUT_INNER", color=5)
        doc.layers.add("CUT_OUTER", color=1)
        msp = doc.modelspace()
        x0, y0 = g.bounds[0], g.bounds[1]
        gg = affinity.translate(g, -x0, -y0)
        for pg in getattr(gg, "geoms", [gg]):
            for ring in pg.interiors:
                msp.add_lwpolyline(list(ring.coords), close=True, dxfattribs={"layer": "CUT_INNER"})
            msp.add_lwpolyline(list(pg.exterior.coords), close=True, dxfattribs={"layer": "CUT_OUTER"})
        f = os.path.join(folder, f"{p.name}.dxf")
        doc.saveas(f)
        out.append(f)
    files, rep = export.laser_sheets(model, os.path.join(folder, "nested"), kerf=0.0, gap=6.0)
    return out, files, rep
