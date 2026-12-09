"""Surfacing kit for vehicles: lofted bodies, cambered and twisted wings, ducts with real lips, panel grooves.

Everything here is plain OpenCascade through build123d (open source, shippable), so the result is a real B-rep that exports
as STEP. mm and degrees. Convention: X nose-forward, Y starboard, Z up.

The shapes are meant for phlasma.cad.mech: build parts with these, add joints and checks, let the judge decide.
"""
import math

from build123d import (Axis, Edge, Face, Plane, Pos, Rot, Solid, Vector, Wire, Cylinder, Box, Align, Sphere)

_C = (Align.CENTER, Align.CENTER, Align.CENTER)


# ----------------------------------------------------------------------------------------------- sections
def superellipse(x, hw, hh, zc=0.0, yc=0.0, n=2.4, pts=28):
    """closed section in the plane X = x. hw/hh half width/height; n = 2 is an ellipse, higher is boxier (chined)."""
    P = []
    for i in range(pts):
        t = 2 * math.pi * i / pts
        c, s = math.cos(t), math.sin(t)
        y = yc + hw * math.copysign(abs(c) ** (2 / n), c)
        z = zc + hh * math.copysign(abs(s) ** (2 / n), s)
        P.append(Vector(x, y, z))
    return Wire([Edge.make_spline(P, periodic=True)])


def body(stations, shrink=0.0):
    """Smooth lofted body. stations = [(x, half_width, half_height, z_centre, squareness), ...], nose to tail or reverse.
    shrink > 0 gives the same body made smaller by that many mm, used to cut panel grooves."""
    secs = [superellipse(x, max(hw - shrink, 0.4), max(hh - shrink, 0.4), zc, 0.0, n) for x, hw, hh, zc, n in stations]
    return Solid.make_loft(secs, ruled=False)


# ----------------------------------------------------------------------------------------------- wings
def _naca4(m, p, t, n=22):
    """NACA 4-digit with a closed trailing edge. returns upper and lower lists of (x/c, z/c) from LE to TE."""
    xs = [0.5 * (1 - math.cos(math.pi * i / (n - 1))) for i in range(n)]
    up, lo = [], []
    for x in xs:
        yt = 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
        if m and p and x < p:
            yc, dy = m / p ** 2 * (2 * p * x - x * x), 2 * m / p ** 2 * (p - x)
        elif m and p:
            yc, dy = m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x * x), 2 * m / (1 - p) ** 2 * (p - x)
        else:
            yc, dy = 0.0, 0.0
        th = math.atan(dy)
        up.append((x - yt * math.sin(th), yc + yt * math.cos(th)))
        lo.append((x + yt * math.sin(th), yc - yt * math.cos(th)))
    return up, lo


def airfoil(y, x_le, chord, z=0.0, thick=0.12, camber=0.02, camber_pos=0.4, twist=0.0):
    """closed airfoil in (roughly) the plane Y = y, leading edge at (x_le, y, z), chord running aft (-X to +X is nose-forward, so
    the chord runs toward -X). Twist in degrees about the quarter chord (nose up positive)."""
    up, lo = _naca4(camber, camber_pos, thick)
    pts = [(xc, zc) for xc, zc in up] + [(xc, zc) for xc, zc in reversed(lo[1:-1])]
    a = math.radians(twist)
    qc = 0.25
    out = []
    for xc, zc in pts:
        dx, dz = (xc - qc) * chord, zc * chord
        rx = dx * math.cos(a) + dz * math.sin(a)
        rz = -dx * math.sin(a) + dz * math.cos(a)
        out.append(Vector(x_le - (qc * chord + rx), y, z + rz))
    return Wire([Edge.make_spline(out, periodic=True)])


def wing(secs, shrink=0.0):
    """secs = [dict(y, x_le, chord, z, thick, camber, twist), ...] root to tip. Returns the lofted panel."""
    ws = [airfoil(s["y"], s["x_le"], s["chord"], s.get("z", 0.0), s.get("thick", 0.12) - shrink / s["chord"],
                  s.get("camber", 0.02), s.get("camber_pos", 0.4), s.get("twist", 0.0)) for s in secs]
    return Solid.make_loft(ws, ruled=False)


# ----------------------------------------------------------------------------------------------- ducted fan
def duct(r_in=100.0, length=130.0, lip=16.0, wall=3.0, hub_r=28.0, hub_len=70.0, vanes=5, vane_chord=46.0, flare=1.18, fan_clear=None):
    """Ducted-fan housing on the Z axis, fan plane at z = 0, inlet toward +Z. Real aerodynamic lip (a rolled bell mouth on the
    inlet), a diffuser flare at the exit, a motor pod and straightening vanes. Returns (housing, fan_disc_radius).
    fan_clear: z of the lowest point of the rotor (e.g. -16.5 for a 30 mm hub). When given, the pod and the vanes stop below it and
    the nose cone is left to the rotor's own spinner, so the housing never occupies the space the rotor spins in."""
    zin, zout = 0.55 * length, -0.45 * length
    r_out = r_in + wall
    prof = [Vector(r_in, 0, zout), Vector(r_in, 0, zout + 0.12 * length)]
    # inner wall: throat at z=0 then bell mouth opening out to the lip at the inlet
    inner = Edge.make_spline([Vector(r_in * flare, 0, zout), Vector(r_in * 1.04, 0, zout + 0.32 * length), Vector(r_in, 0, 0),
                              Vector(r_in * 1.002, 0, 0.25 * length), Vector(r_in + lip * 0.55, 0, zin - lip * 0.15),
                              Vector(r_in + lip * 0.95, 0, zin)])
    top = Edge.make_spline([Vector(r_in + lip * 0.95, 0, zin), Vector(r_out + lip * 0.9, 0, zin - lip * 0.35),
                            Vector(r_out + lip * 0.2, 0, zin - lip * 1.6)], tangents=[(1, 0, -0.35), (-0.05, 0, -1)])
    # outer skin follows the inner wall at one wall thickness (it used to cut across the diffuser, a self-crossing profile
    # that revolved into an invalid solid with a wrong volume)
    outer = Edge.make_spline([Vector(r_out + lip * 0.2, 0, zin - lip * 1.6), Vector(r_out, 0, 0.1 * length),
                              Vector(r_in * 1.04 + wall, 0, zout + 0.32 * length), Vector(r_in * flare + 1.5, 0, zout)])
    bot = Edge.make_line(Vector(r_in * flare + 1.5, 0, zout), Vector(r_in * flare, 0, zout))
    w = Wire([inner, top, outer, bot])
    ring = Solid.revolve(Face(w), 360, Axis.Z)
    if fan_clear is None:
        pod = Pos(0, 0, -hub_len * 0.55) * Cylinder(hub_r, hub_len, align=_C)
        nose = Pos(0, 0, hub_len * 0.5 - hub_len * 0.55 - 0.1) * Solid.make_cone(hub_r, 5.0, 36)
    else:
        hub_top, bot_z = fan_clear, -hub_len * 1.05
        pod = Pos(0, 0, (hub_top + bot_z) / 2) * Cylinder(hub_r, hub_top - bot_z, align=_C)
        nose = None
    housing = ring + pod
    if nose is not None:
        housing = housing + nose
    # vanes run from the hub to the duct wall; cut to the outer skin so none pokes out where the diffuser is narrower
    top_env = zin - lip * 1.6
    env = Solid.revolve(Face(Wire([outer, Edge.make_line(Vector(r_in * flare + 1.5, 0, zout), Vector(0, 0, zout)),
                                   Edge.make_line(Vector(0, 0, zout), Vector(0, 0, top_env)),
                                   Edge.make_line(Vector(0, 0, top_env), Vector(r_out + lip * 0.2, 0, top_env))])), 360, Axis.Z)
    vh = vane_chord if fan_clear is None else min(vane_chord, fan_clear - zout - 2.0)
    vz = -hub_len * 0.35 if fan_clear is None else fan_clear - vh / 2
    reach = r_in * flare + 2.0
    for k in range(vanes):
        a = 360 * k / vanes
        v = Rot(0, 0, a) * Pos((hub_r + reach) / 2 - 1, 0, vz) * Box(reach - hub_r + 2, 3.0, vh, align=_C)
        housing = housing + (v & env)
    return housing, r_in * 0.985


def fan_rotor(r=98.0, blades=9, hub_r=24.0, hub_len=30.0, pitch=26.0, chord=42.0, thick=2.2):
    """rotor: hub plus twisted blades (each blade a three-section loft whose pitch washes out toward the tip)."""
    hub = Cylinder(hub_r, hub_len, align=_C) + Pos(0, 0, hub_len / 2 - 1) * Solid.make_cone(hub_r, 6.0, 12)
    rotor = hub
    for k in range(blades):
        secs = []
        for rr, ch, pt in ((hub_r - 2, chord * 0.8, pitch + 10), ((hub_r + r) / 2, chord, pitch), (r, chord * 0.55, pitch - 9)):
            a = math.radians(pt)
            L = ch / 2
            pts = [Vector(rr, -L * math.cos(a), -L * math.sin(a)), Vector(rr, 0, thick * 0.9 - 0.0 + 0.0),
                   Vector(rr, L * math.cos(a), L * math.sin(a)), Vector(rr, 0, -thick * 0.9)]
            # lens-shaped section laid at the pitch angle
            c, s = math.cos(a), math.sin(a)
            q = []
            for u, v in ((-L, 0), (-L * 0.5, thick), (0, thick * 1.1), (L * 0.5, thick * 0.7), (L, 0), (L * 0.5, -thick * 0.4),
                         (0, -thick * 0.6), (-L * 0.5, -thick * 0.5)):
                q.append(Vector(rr, u * c - v * s, u * s + v * c))
            secs.append(Wire([Edge.make_spline(q, periodic=True)]))
        blade = Solid.make_loft(secs, ruled=False)
        rotor = rotor + Rot(0, 0, 360 * k / blades) * blade
    return rotor


# ----------------------------------------------------------------------------------------------- finishing
def groove(shape_fn, x0, x1=None, width=0.9, depth=0.5, bounds=(-4000, 4000)):
    """panel line: a shallow ring cut around a lofted body at x0 (and a second at x1 if given). shape_fn(shrink) returns the
    body made smaller by that many mm, so the groove follows the skin exactly."""
    outer, inner = shape_fn(0.0), shape_fn(depth)
    skin = outer - inner
    cuts = None
    for x in (x0,) if x1 is None else (x0, x1):
        slab = Pos(x, 0, 0) * Box(width, 6000, 6000, align=_C)
        c = skin & slab
        cuts = c if cuts is None else cuts + c
    return cuts


def plan_groove(body, segs, width=1.4, depth=0.7, step=45.0, sides=(1, -1)):
    """panel lines drawn in plan (control-surface outlines, access panels): a shallow channel cut into the skin of a body
    along each straight segment ((x0, y0), (x1, y1)) seen from above, on the top (1) and bottom (-1) skins. The channel
    follows the skin: the surface height is probed every `step` mm and a small bar is laid between the probes.
    Where the body is thinner than four channel depths (a knife trailing edge) no channel is cut: the top and bottom
    channels would meet there and leave a skin with no thickness. Returns the body with the channels cut."""
    from build123d import Axis, Compound
    bars = []
    for (x0, y0), (x1, y1) in segs:
        n = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / step)))
        P = {1: [], -1: []}
        for i in range(n + 1):
            x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
            hits = sorted(pt.Z for pt, _ in body.find_intersection_points(Axis((x, y, -3000), (0, 0, 1))))
            for sd in sides:
                P[sd].append(Vector(x, y, hits[-1] if sd > 0 else hits[0]) if hits and hits[-1] - hits[0] >= 4.0 * depth else None)
        for sd in sides:
            for a, b in zip(P[sd], P[sd][1:]):
                if a is None or b is None:
                    continue
                d = b - a
                L = d.length
                yaw, pitch = math.degrees(math.atan2(d.Y, d.X)), -math.degrees(math.asin(d.Z / L))
                mid = (a + b) * 0.5
                bars.append(Pos(mid.X, mid.Y, mid.Z) * (Rot(0, 0, yaw) * (Rot(0, pitch, 0) * Box(L + width, width, 2 * depth, align=_C))))
    out = body
    for k in range(0, len(bars), 12):
        out = out - Compound(bars[k:k + 12])
    return out


def fasteners(body, pts, d=5.0, sink=0.8, proud=0.5, side=1):
    """flush screws on a skin: at each plan point (x, y) the skin is probed from above (side 1) or below (-1), a shallow
    counterbore is cut square to the skin, and a socket-head screw is seated in it. Returns (body with counterbores,
    [screw heads]). Points that miss the body are skipped."""
    from build123d import Axis, Compound, RegularPolygon, extrude, Location, Plane
    heads, bores = [], []
    for x, y in pts:
        hits = sorted(body.find_intersection_points(Axis((x, y, -3000), (0, 0, 1))), key=lambda h: h[0].Z)
        if not hits:
            continue
        pt, nrm = hits[-1] if side > 0 else hits[0]
        nrm = nrm if nrm.Z * side > 0 else nrm * -1.0
        if abs(nrm.Z) < 0.35:
            continue
        loc = Plane(origin=pt, z_dir=nrm).location
        bores.append(loc * (Pos(0, 0, -sink + 25.0) * Cylinder(d / 2 + 0.7, 50.0, align=_C)))
        head = Pos(0, 0, (proud - sink - 3.0) / 2) * Cylinder(d / 2, sink + proud + 3.0, align=_C)
        hexa = Pos(0, 0, proud - 0.9) * extrude(RegularPolygon(d * 0.28, 6), 2.0)
        heads.append(loc * (head - hexa))
    out = body
    for k in range(0, len(bores), 12):
        out = out - Compound(bores[k:k + 12])
    return out, heads


def mirror_y(shape):
    from build123d import mirror
    return mirror(shape, Plane.XZ)


# ----------------------------------------------------------------------------------------------- production surfacing
# The second kit: chined hulls with a real crease edge, airfoil-section blades anywhere in space, shrouded fans with an
# airfoil ring, bodies of revolution, wheels and landing gear. Same kernel, same STEP out.
def _V(p):
    return p if isinstance(p, Vector) else Vector(*p)


def chine_section(x, hw, hu, hd, zc=0.0, chine=0.6, yc=0.0, pts=12):
    """closed section in the plane X = x with a crease along each side (the chine): a rounded back of height hu above the
    chine line and a flatter belly of depth hd below it. chine 0 = plain ellipse, 1 = hard edge and flat belly.
    Two spline edges (back, belly), so a loft through these keeps the crease as a real edge."""
    ez = 1.0 + 0.8 * chine

    def half(h, ey, t0):
        P = []
        for i in range(pts + 1):
            t = t0 + math.pi * i / pts
            c, s = math.cos(t), math.sin(t)
            P.append(Vector(x, yc + hw * math.copysign(abs(c) ** ey, c), zc + h * math.copysign(abs(s) ** ez, s)))
        return P
    up, dn = half(hu, 1.0 - 0.12 * chine, 0.0), half(hd, 1.0 - 0.42 * chine, math.pi)
    return Wire([Edge.make_spline(up), Edge.make_spline(dn)])


def hull(stations, shrink=0.0, chine=0.6):
    """Chined lofted hull. stations = [(x, half_width, height_above_chine, depth_below_chine, z_of_chine), ...]."""
    g = lambda v: max(v - shrink, 0.4)
    return Solid.make_loft([chine_section(x, g(hw), g(hu), g(hd), zc, chine) for x, hw, hu, hd, zc in stations], ruled=False)


def pod(stations, n=2.3):
    """small streamlined body along X: stations = [(x, half_width, half_height, y_centre, z_centre), ...]."""
    return Solid.make_loft([superellipse(x, hw, hh, zc, yc, n, pts=20) for x, hw, hh, yc, zc in stations], ruled=False)


def foil_wire(origin, chord_dir, thick_dir, chord, thick=0.12, camber=0.0, camber_pos=0.4, n=18):
    """closed airfoil anywhere in space: leading edge at origin, chord along chord_dir, thickness along thick_dir."""
    o, c, t = _V(origin), _V(chord_dir).normalized(), _V(thick_dir).normalized()
    up, lo = _naca4(camber, camber_pos, thick, n)
    pts = list(up) + list(reversed(lo[1:-1]))
    return Wire([Edge.make_spline([o + c * (xc * chord) + t * (zc * chord) for xc, zc in pts], periodic=True)])


def blade(sections):
    """lofted airfoil-section blade (fin, strut, vane, antenna): sections = [dict(origin, chord_dir, thick_dir, chord, thick)...]"""
    return Solid.make_loft([foil_wire(**s) for s in sections], ruled=False)


def revolved(profile, axis=Axis.Z):
    """body of revolution about Z from a profile [(r, z), ...] that starts and ends on the axis (r = 0); corners are kept
    where a point is repeated, the rest is one smooth spline."""
    runs, cur = [], [profile[0]]
    for p in profile[1:]:
        if p == cur[-1]:
            runs.append(cur)
            cur = [p]
        else:
            cur.append(p)
    runs.append(cur)
    edges = []
    for r in runs:
        P = [Vector(a, 0, b) for a, b in r]
        edges.append(Edge.make_line(P[0], P[1]) if len(P) == 2 else Edge.make_spline(P))
    edges.append(Edge.make_line(Vector(profile[-1][0], 0, profile[-1][1]), Vector(profile[0][0], 0, profile[0][1])))
    return Solid.revolve(Face(Wire(edges)), 360, axis)


def shroud(r_in=105.0, length=150.0, thick=0.17, fan_at=0.32, bell=7.0, diffuse=5.0, te=1.4, n=26):
    """annular wing for a ducted fan, on Z, fan plane at z = 0, inlet toward +Z. The wall is an airfoil: round lip, thickest
    near the fan, thin trailing edge; the bore opens into a bell mouth ahead of the fan and a mild diffuser behind it.
    Returns (ring solid, z of the lip, z of the exit, outer radius)."""
    zin, zout = fan_at * length, -(1 - fan_at) * length
    xs = [0.5 * (1 - math.cos(math.pi * i / (n - 1))) for i in range(n)]
    inner, outer = [], []
    for x in xs:
        yt = 5 * thick * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4) * length
        ri = r_in + (bell * (1 - x / fan_at) ** 2 if x < fan_at else diffuse * ((x - fan_at) / (1 - fan_at)) ** 1.5)
        z = zin - x * length
        inner.append(Vector(ri, 0, z))
        outer.append(Vector(ri + 2 * yt + te * x, 0, z))
    loop = list(reversed(inner[1:])) + outer            # exit (inner) -> lip -> exit (outer)
    e = Edge.make_spline(loop)
    ring = Solid.revolve(Face(Wire([e, Edge.make_line(loop[-1], loop[0])])), 360, Axis.Z)
    return ring, zin, zout, max(v.X for v in outer)


def fan_unit(r_in=105.0, length=150.0, hub_r=30.0, vanes=7, vane_chord=44.0, boss=None, thick=0.17):
    """Shrouded fan housing as separate solids for separate finishes: {"shroud", "pod", "vanes", "boss"}. The pod is the
    motor fairing with a tail cone behind the fan; the vanes are airfoil stators that carry it; boss = list of +1/-1 for a
    faired trunnion boss on the +Y / -Y side of the ring. "vanes" and "boss" are lists of solids."""
    ring, zin, zout, r_out = shroud(r_in, length, thick)
    z0 = -16.0
    podp = [(0.0, z0), (hub_r, z0), (hub_r, z0), (hub_r, z0 - 30.0), (hub_r * 0.86, z0 - 58.0), (hub_r * 0.45, z0 - 86.0), (0.0, z0 - 100.0)]
    body = revolved(podp)
    vs = []
    for k in range(vanes):
        a = math.radians(360.0 * k / vanes + 12.0)
        rad, tan = Vector(math.cos(a), math.sin(a), 0), Vector(-math.sin(a), math.cos(a), 0)
        v = blade([dict(origin=rad * (hub_r - 3) + Vector(0, 0, z0 - 8), chord_dir=(0, 0, -1), thick_dir=tan, chord=vane_chord, thick=0.11),
                   dict(origin=rad * (r_in + 3) + Vector(0, 0, z0 - 4), chord_dir=(0, 0, -1), thick_dir=tan, chord=vane_chord * 1.15, thick=0.10)])
        vs.append(v)
    out = {"shroud": ring, "pod": body, "vanes": vs, "zin": zin, "zout": zout, "r_out": r_out}
    bs = []
    for s in boss or ():
        b = Rot(-90 * s, 0, 0) * revolved([(0.0, r_in + 6.0), (17.0, r_in + 6.0), (17.0, r_in + 6.0), (15.0, r_out + 3.0), (11.5, r_out + 9.0), (11.5, r_out + 9.0), (0.0, r_out + 9.0)])
        bs.append(b)
    out["boss"] = bs
    return out


def rotor(r=101.0, blades=9, hub_r=27.0, pitch=30.0, chord=40.0):
    """fan rotor: spinner of revolution plus twisted airfoil blades whose pitch washes out to the tip."""
    spin = revolved([(0.0, -15.0), (hub_r, -15.0), (hub_r, -15.0), (hub_r, 6.0), (hub_r * 0.9, 22.0), (hub_r * 0.62, 40.0), (hub_r * 0.25, 52.0), (0.0, 55.0)])
    out = []
    for k in range(blades):
        secs = []
        for rr, ch, pt, th in ((hub_r - 3, chord * 0.85, pitch + 16, 0.11), ((hub_r + r) / 2, chord, pitch, 0.08), (r, chord * 0.72, pitch - 10, 0.06)):
            a = math.radians(pt)
            cd = Vector(0, math.cos(a), -math.sin(a))                 # chord: mostly tangential, tilted down by the pitch
            td = Vector(0, math.sin(a), math.cos(a))
            secs.append(dict(origin=Vector(rr, 0, 0) - cd * (ch * 0.4), chord_dir=cd, thick_dir=td, chord=ch, thick=th, camber=0.04))
        out.append(Rot(0, 0, 360.0 * k / blades) * blade(secs))
    return {"spinner": spin, "blades": out}


def wheel(r=45.0, width=26.0, rim=0.62):
    """wheel on the Y axis, centred at the origin: {"tyre", "hub"}. The tyre is a rounded section revolved; the hub is dished."""
    w, ri = width / 2, r * rim
    tyre = revolved([(0.0, -w * 0.2), (ri, -w * 0.2), (ri, -w * 0.2), (ri, -w * 0.8), (ri + (r - ri) * 0.35, -w), (r - 3.0, -w * 0.82), (r, -w * 0.3), (r, w * 0.3),
                     (r - 3.0, w * 0.82), (ri + (r - ri) * 0.35, w), (ri, w * 0.8), (ri, w * 0.8), (ri, w * 0.2), (ri, w * 0.2), (0.0, w * 0.2)])
    tyre = tyre - Cylinder(ri - 0.5, width * 2, align=_C)
    hub = revolved([(0.0, -w * 0.5), (ri * 0.3, -w * 0.62), (ri * 0.75, -w * 0.55), (ri + 0.5, -w * 0.7), (ri + 0.5, -w * 0.7), (ri + 0.5, w * 0.7), (ri + 0.5, w * 0.7),
                    (ri * 0.75, w * 0.55), (ri * 0.3, w * 0.62), (0.0, w * 0.5)])
    turn = Rot(90, 0, 0)
    return {"tyre": turn * tyre, "hub": turn * hub}
