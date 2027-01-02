"""Verb `flat_guide`: the flat-face honing guide Stinger actually uses (not a roller guide): a wedge that fills a sector of the drum face, with a slot
the blade's flat sits in, a side jaw that closes on it, a spring-plunger bore under the blade, a relief bore for the handle neck, jaw screws and dock
screws, and a cut by the stone plane so nothing stands above the stone. Parametric in the blade (width, thickness) and the drum sector.
This is the geometry of examples/mech/stinger_r14's cartridge (stinger.py `cartridge`) written as a requirements-in generator; `compare_stl`
reports its volume and bounding box against a hand-built wedge STL. No friction or load model: it makes the part and checks fits (slot clearance
about the blade, jaw travel), nothing else. Simulation only.
"""
import json
import math
import os

from . import generator_contract as GC


def build(req):
    from build123d import Box, Cylinder, Pos, Rot, Align, Plane, Location, Wire, Line, ThreePointArc, make_face, extrude, Axis, Compound, chamfer
    w, t = float(req["blade_width_mm"]), float(req["blade_thickness_mm"])
    phi = math.radians(float(req.get("sector_half_angle_deg", 28.5)))
    RI, RO, RC = float(req.get("inner_radius_mm", 40.0)), float(req.get("outer_radius_mm", 92.0)), float(req.get("drum_axis_to_blade_back_mm", 58.0))
    PROJ = float(req.get("projection_mm", 38.10))
    jw, thick = float(req.get("jaw_width_mm", 10.0)), float(req.get("body_length_mm", 64.0))
    side_clear, depth_clear = float(req.get("slot_side_clearance_mm", 0.05)), float(req.get("slot_depth_clearance_mm", 1.5))
    stone_deg = float(req.get("stone_plane_deg", 25.0))
    jroom = float(req.get("jaw_room_mm", 0.05))         # gap beyond the jaw's outer face when it is closed on a blade of the design width (jaw travel outward)

    def C(u):
        return u - PROJ

    def bx(x0, x1, y0, y1, z0, z1):
        return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0))

    def cyl_y(r, x, z, y0, y1):
        return Pos(x, (y0 + y1) / 2, z) * (Rot(90, 0, 0) * Cylinder(r, abs(y1 - y0)))

    def cyl_x(r, y, z, x0, x1):
        return Pos((x0 + x1) / 2, y, z) * (Rot(0, 90, 0) * Cylinder(r, abs(x1 - x0)))

    def cyl_z(r, x, y, z0, z1):
        return Pos(x, y, (z0 + z1) / 2) * Cylinder(r, abs(z1 - z0))

    pts = [(-RI * math.sin(phi), RC - RI * math.cos(phi)), (RI * math.sin(phi), RC - RI * math.cos(phi)),
           (RO * math.sin(phi), RC - RO * math.cos(phi)), (-RO * math.sin(phi), RC - RO * math.cos(phi))]
    wire = Wire([Line(pts[0], pts[3]), ThreePointArc(pts[3], (0, RC - RO), pts[2]), Line(pts[2], pts[1]), ThreePointArc(pts[1], (0, RC - RI), pts[0])])
    body = Location(Plane(origin=(0, C(-thick), 0), x_dir=(-1, 0, 0), z_dir=(0, 1, 0))) * extrude(make_face(wire), thick)
    try:
        body = chamfer(body.edges().filter_by(Axis.Y), 1.2)
    except Exception:
        pass
    stone = Pos(0, C(PROJ), 0) * Rot(stone_deg, 0, 0) * Pos(0, 0, 2.0) * Box(200, 400, 80, align=(Align.CENTER, Align.MAX, Align.MAX))
    body = body - stone
    body -= bx(-w / 2 - side_clear, w / 2 + jw + 0.2 + jroom, C(-65), C(1), -t - depth_clear, 0.0)          # blade slot with the jaw's room
    body -= cyl_y(13.5, 0, -t / 2, C(-42), C(-66))                                                      # relief for the handle neck
    pl_d = float(req.get("plunger_bore_d_mm", 6.1))                                                    # spring-plunger bore (6.1: the r14b M6 ball plunger)
    pl_u = float(req.get("plunger_u_mm", -20.0))                                                       # bore position behind the guide front
    pl_cb_d, pl_cb_depth = float(req.get("plunger_counterbore_d_mm", 0.0)), float(req.get("plunger_counterbore_depth_mm", 0.0))
    if pl_cb_d > 0 and pl_cb_depth > 0:                                                                 # collar counterbore of a press-in plunger
        body -= cyl_z(pl_cb_d / 2, 0, C(pl_u), -t - depth_clear, -t - depth_clear - pl_cb_depth)
    body -= cyl_z(pl_d / 2, 0, C(pl_u), -t - depth_clear, -t - float(req.get("plunger_bore_bottom_below_blade_mm", 14.0)))
    xo = RO * math.sin(phi) + 5
    for uu in (-12, -32):
        body -= cyl_x(2.1, C(uu), -t / 2, w / 2, xo)
        body -= cyl_x(3.6, C(uu), -t / 2, w / 2 + jw + 6.5, xo)
    for sx in (-1, 1):                                                                                  # dock screws into the drum face
        body -= cyl_y(2.1, sx * 12, 12.5, C(-66), C(1))
        body -= cyl_y(4.1, sx * 12, 12.5, C(-6), C(1))
    jaw = bx(w / 2 + 0.05, w / 2 + jw + 0.2, C(-40), C(0), -t - depth_clear + 0.1, -0.1)               # 0.1 above the slot floor (was -t-1.4, which cut into a floor shallower than 1.5)
    for uu in (-12, -32):
        jaw -= cyl_x(2.1, C(uu), -t / 2, w / 2, w / 2 + jw + 1)
    jaw = jaw - stone
    return body, jaw


def flat_guide(job, out, log, **opts):
    """verb: {"blade_width_mm", "blade_thickness_mm", optional sector and slot parameters, "compare_stl": path (optional)} -> wedge and jaw STL, STEP, report"""
    import trimesh
    os.makedirs(out, exist_ok=True)
    GC.check_requirements("flat_guide", {k: v for k, v in job.items() if not k.startswith("_")}, known=(
        "blade_width_mm", "blade_thickness_mm", "body_length_mm", "compare_stl", "drum_axis_to_blade_back_mm", "inner_radius_mm", "jaw_room_mm", "jaw_width_mm", "min_wall_mm", "outer_radius_mm",
        "plunger_bore_bottom_below_blade_mm", "plunger_bore_d_mm", "plunger_counterbore_d_mm", "plunger_counterbore_depth_mm", "plunger_u_mm", "projection_mm", "sector_half_angle_deg",
        "slot_depth_clearance_mm", "slot_side_clearance_mm", "stone_plane_deg"))
    body, jaw = build(job)
    from build123d import export_step
    from ._occ import write_stl
    export_step(body, os.path.join(out, "guide_wedge.step"))
    export_step(jaw, os.path.join(out, "moving_jaw.step"))
    closed = bool(write_stl(body, os.path.join(out, "guide_wedge.stl")).is_watertight)
    w, t = float(job["blade_width_mm"]), float(job["blade_thickness_mm"])
    gap_side = float(job.get("slot_side_clearance_mm", 0.05))
    depth_room, bore = float(job.get("slot_depth_clearance_mm", 1.5)), float(job.get("plunger_bore_d_mm", 6.1))
    jaw_room = float(job.get("jaw_room_mm", 0.05))          # slot room beyond the jaw's outer face
    rep = {"volume_mm3": round(body.volume, 1), "jaw_volume_mm3": round(jaw.volume, 1), "blade_slot": {"width_mm": round(w + gap_side + float(job.get("jaw_width_mm", 10.0)) + 0.2 + jaw_room, 2), "depth_mm": round(t + float(job.get("slot_depth_clearance_mm", 1.5)), 2)},
           "fits": {"blade_side_clearance_mm": gap_side, "jaw_room_mm": round(jaw_room, 3), "jaw_closes_on_blade_by_mm": 0.05}}
    RC = float(job.get("drum_axis_to_blade_back_mm", 58.0))
    half = RC * math.tan(math.radians(float(job.get("sector_half_angle_deg", 28.5))))          # half width of the sector in the blade-back plane
    wall = round(half - (w / 2 + float(job.get("jaw_width_mm", 10.0)) + 0.2 + jaw_room), 2)              # what is left of the sector wall beside the jaw
    rep["wall_beside_jaw_mm"] = wall
    checks = {"jaw_side_wall_at_least_1p5_mm": {"pass": wall >= float(job.get("min_wall_mm", 1.5)), "wall_mm": wall}, "wedge_stl_is_closed": {"pass": closed}, "wedge_is_one_solid": {"pass": len(body.solids()) == 1}, "jaw_is_one_solid": {"pass": len(jaw.solids()) == 1},
              "jaw_clears_slot": {"pass": jaw_room > 0.0},
              # the jaw's underside sits 0.1 mm above the slot floor, so the slot must be deeper than that below the blade
              "blade_fits_slot": {"pass": gap_side >= 0.0 and depth_room > 0.1, "side_clearance_mm": gap_side, "depth_clearance_mm": depth_room},
              "plunger_bore_under_blade": {"pass": bore < w, "bore_mm": bore, "blade_width_mm": w}}
    ref = job.get("compare_stl")
    if ref and os.path.exists(ref):
        m = trimesh.load(ref)
        mine = trimesh.load(os.path.join(out, "guide_wedge.stl"))
        import numpy as np

        def pm(x):          # principal moments of inertia over volume^(5/3): independent of where the part sits and how it is rotated
            return np.sort(np.linalg.eigvalsh(x.moment_inertia)) / x.volume ** (5.0 / 3.0)
        a, b = pm(m), pm(mine)
        ext_ref, ext_mine = a, b
        rep["compared_with"] = {"stl": os.path.basename(ref), "reference_volume_mm3": round(float(m.volume), 1), "volume_difference_pct": round(100 * (body.volume - m.volume) / m.volume, 2),
                                "normalised_principal_moments_reference": [round(float(x), 3) for x in ext_ref], "normalised_principal_moments_generated": [round(float(x), 3) for x in ext_mine],
                                "max_moment_difference_pct": round(float(100 * np.max(np.abs(b - a) / a)), 2)}
    json.dump(rep, open(os.path.join(out, "flat_guide.json"), "w"), indent=1)
    return {"outputs": {"wedge_step": os.path.join(out, "guide_wedge.step"), "jaw_step": os.path.join(out, "moving_jaw.step"), "report": os.path.join(out, "flat_guide.json")},
            "checks": checks, "metrics": rep}
