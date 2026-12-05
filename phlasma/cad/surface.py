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


def mirror_y(shape):
    from build123d import mirror
    return mirror(shape, Plane.XZ)
