"""Blind cases for `cad solid_fea`. Data only; truth never from PHLASMA. Units mm, N, MPa.
Sources
 PILKEY = Pilkey, Formulas for Stress, Strain and Structural Matrices, 2nd ed. 2005, as tabulated on https://amesweb.info/stress-concentration-factor-calculator/<page>.aspx (fetched 2027-01-02)
 CLOSED = closed form, derivation stated in the case.
"""
import math, os
import numpy as np
from build123d import *

HERE = os.path.dirname(os.path.abspath(__file__)); GEO = os.path.join(HERE, "geo")
AW = "https://amesweb.info/stress-concentration-factor-calculator/"
pi, sq = math.pi, math.sqrt
STEEL = dict(E_mpa=210000.0, nu=0.3); ALU = dict(E_mpa=70000.0, nu=0.33)
CASES = []

# ---------- truth formulas
def poly(hr, D2, T):                                   # T = [C1..C4], each (a, b, c): a + b sqrt(h/r) + c h/r
    return sum((a + b * sq(hr) + c * hr) * D2 ** i for i, (a, b, c) in enumerate(T))
def kt_shaft(D, d, r, mode):                           # PILKEY shaft-shoulder-fillet
    h = (D - d) / 2; hr = h / r; lo = hr <= 2
    T = {"t": ([(.926,1.157,-.099),(.012,-3.036,.961),(-.302,3.977,-1.744),(.365,-2.098,.878)] if lo else [(1.2,.86,-.022),(-1.805,-.346,-.038),(2.198,-.486,.165),(-.593,-.028,-.106)]),
         "b": ([(.947,1.206,-.131),(.022,-3.405,.915),(.869,1.777,-.555),(-.81,.422,-.26)] if lo else [(1.232,.832,-.008),(-3.813,.968,-.26),(7.423,-4.868,.869),(-3.839,3.07,-.6)]),
         "q": [(.905,.783,-.075),(-.437,-1.969,.553),(1.557,1.073,-.578),(-1.061,.171,.086)]}[mode]
    assert (.25 if mode == "q" else .1) <= hr <= (4 if mode == "q" else 20)
    return poly(hr, 2 * h / D, T)
def kt_groove(D, d, r, mode):                          # PILKEY u-groove, h/r <= 2
    h = (D - d) / 2; hr = h / r; assert .25 <= hr <= 2
    T = {"t": [(.89,2.208,-.094),(-.923,-6.678,1.638),(2.893,6.448,-2.516),(-1.912,-1.944,.963)],
         "b": [(.594,2.958,-.52),(.422,-10.545,2.692),(.501,14.375,-4.486),(-.613,-6.573,2.177)],
         "q": [(.966,1.056,-.022),(-.192,-4.037,.674),(.808,5.321,-1.231),(-.567,-2.364,.566)]}[mode]
    return poly(hr, 2 * h / D, T)
def kt_bar(D, d, r, mode):                             # PILKEY shoulder-fillets-in-flat-bar
    h = (D - d) / 2; hr = h / r; lo = hr <= 2
    T = {"t": ([(1.006,1.008,-.044),(-.115,-.584,.315),(.245,-1.006,-.257),(-.135,.582,-.017)] if lo else [(1.02,1.009,-.048),(-.065,-.165,-.007),(-3.459,1.266,-.016),(3.505,-2.109,.069)]),
         "b": ([(1.006,.967,.013),(-.27,-2.372,.708),(.662,1.157,-.908),(-.405,.249,-.2)] if lo else [(1.058,1.002,-.038),(-3.652,1.639,-.436),(6.17,-5.687,1.175),(-2.558,3.046,-.701)])}[mode]
    return poly(hr, 2 * h / D, T)
def kt_hole(d, D):                                     # PILKEY central-circular-hole-in-plate, on the net section
    x = d / D; return 3 - 3.14 * x + 3.667 * x * x - 1.527 * x ** 3
def kt_ell(a, b, D):                                   # PILKEY elliptical-hole-in-plate, net section, a across the pull
    q = a / b; C = [1 + 2*q, -.351 - .021*sq(q) - 2.483*q, 3.621 - 5.183*sq(q) + 4.494*q, -2.27 + 5.204*sq(q) - 4.011*q]
    return sum(c * (2 * a / D) ** i for i, c in enumerate(C))
def kt_pin(d, D):                                      # PILKEY pin-joint, net section
    x = d / D; return 12.882 - 52.714 * x + 89.762 * x * x - 51.667 * x ** 3
def kt_cross_b(d_over_D):                              # PILKEY transverse-hole-in-round-bar, solid bar, bending, gross section
    x = d_over_D; return 3 - 6.25 * x + 41 * x * x - 45 * x ** 3
def kt_ecc(d, c, D, t):                                # PILKEY eccentric hole: peak / F
    x = d / (2 * c); K = 3 - 3.14 * x + 3.667 * x * x - 1.527 * x ** 3; s = sq(1 - x * x)
    return K * s / (D * t * (1 - x)) * (1 - c / D) / (1 - (c / D) * (2 - s))
def vm(a, b, c=0.0): return sq(((a - b) ** 2 + (b - c) ** 2 + (c - a) ** 2) / 2)
def lame(k, ends):                                     # bore, per unit internal pressure: (von Mises, hoop)
    h = (k * k + 1) / (k * k - 1); z = {"open": 0.0, "closed": 1 / (k * k - 1)}[ends]
    return vm(h, -1.0, z), h
def curved(R, h, b=None):                              # Winkler-Bach inner fibre per unit moment; b=None: round bar of diameter h
    ri = R - h / 2
    if b: A = b * h; rn = h / math.log((R + h / 2) / ri)
    else: A = pi * h * h / 4; rn = (R + sq(R * R - h * h / 4)) / 2
    return (rn - ri) / (A * (R - rn) * ri), 1 / A
def torsion_rect(a, b):                                # Saint-Venant series, a >= b: tau_max / T
    s1 = sum(math.tanh(n * pi * a / (2 * b)) / n ** 5 for n in range(1, 60, 2)); J = a * b ** 3 / 3 * (1 - 192 * b / (pi ** 5 * a) * s1)
    s2 = sum(1 / (n * n * math.cosh(min(700, n * pi * a / (2 * b)))) for n in range(1, 60, 2)); return b * (1 - 8 / pi ** 2 * s2) / J, J
def navier(a, b, nu=.3):                               # centre of a simply supported a x b plate: von Mises / (p / t^2)
    mx = my = 0
    for m in range(1, 80, 2):
        for n in range(1, 80, 2):
            q = 16 / (pi ** 6 * m * n) / ((m / a) ** 2 + (n / b) ** 2) ** 2 * math.sin(m * pi / 2) * math.sin(n * pi / 2) * pi ** 2
            mx += q * ((m / a) ** 2 + nu * (n / b) ** 2); my += q * ((n / b) ** 2 + nu * (m / a) ** 2)
    return 6 * vm(mx, my)
def clamped_square_edge(n=64):                         # finite differences of D w'''' = p on a clamped square, side 1: edge bending 6 M / (p b^2), Richardson
    import scipy.sparse as sp, scipy.sparse.linalg as sl
    def one(n):
        h = 1 / n; m = n - 1; e = np.ones(m)
        D2 = sp.diags([e[1:], -2 * e, e[1:]], [-1, 0, 1]); D4 = sp.lil_matrix(sp.diags([e[2:], -4*e[1:], 6*e, -4*e[1:], e[2:]], [-2, -1, 0, 1, 2])); D4[0, 0] = D4[-1, -1] = 7
        I = sp.identity(m); w = sl.spsolve((sp.kron(D4, I) + sp.kron(I, D4) + 2 * sp.kron(D2, D2)).tocsc() / h ** 4, np.ones(m * m)).reshape(m, m)
        return 6 * 2 * w[0, m // 2] / h ** 2
    a, b = one(n), one(2 * n); return b + (b - a) / 3

# ---------- geometry helpers
def cyl(r, z0, z1): return Pos(0, 0, (z0 + z1) / 2) * Cylinder(r, z1 - z0)
def box(x0, x1, y0, y1, z0, z1): return Pos((x0+x1)/2, (y0+y1)/2, (z0+z1)/2) * Box(x1-x0, y1-y0, z1-z0)
def circ_edges(p, r, z): return [e for e in p.edges() if e.geom_type == GeomType.CIRCLE and abs(e.radius - r) < 1e-6 and abs(e.center().Z - z) < 1e-6]
def stepped(D, d, r, L1, L2):                          # big end z in [-L1, 0], small end to L2
    p = cyl(D/2, -L1, 0) + cyl(d/2, 0, L2); return fillet(circ_edges(p, d/2, 0), r)
def plate_hole(W, L, t, a, b, cy=0.0):                 # plate along x, hole with half axes a (across, y) and b (along x)
    p = Box(L, W, t); c = Cylinder(a, 3*t) if a == b else extrude(Ellipse(b, a), 2*t, both=True); return p - Pos(0, cy, 0) * c
def flatbar(D, d, r, L1, L2, t):                       # wide end x in [-L1, 0], narrow end to L2, width along y
    p = box(-L1, 0, -D/2, D/2, 0, t) + box(0, L2, -d/2, d/2, 0, t)
    return fillet([e for e in p.edges() if abs(e.center().X) < 1e-6 and abs(abs(e.center().Y) - d/2) < 1e-6 and abs(e.length - t) < 1e-6], r)
def octant(ri, ro): return Sphere(ro) - Sphere(ri) & box(0, 2*ro, 0, 2*ro, 0, 2*ro)
def qring(ri, ro, z0, z1): return (cyl(ro, z0, z1) - cyl(ri, z0, z1)) & box(0, 2*ro, 0, 2*ro, z0, z1)
def uarm(R, h, L, b=None):                             # crown at (0, R), plane x = 0; arc to (R, 0); leg down to (R, -L)
    sk = Plane.YZ * Pos(R, 0) * (Rectangle(h, b) if b else Circle(h / 2))
    arc = revolve(sk, Axis.Z, -90); leg = extrude(Plane.XZ * Pos(R, 0) * (Rectangle(h, b) if b else Circle(h / 2)), L)
    return arc + leg
def hubbed(D, d, r, L1, L2, S, r2, tube=0):            # stepped shaft with a square head of side S on the small end
    p = cyl(D/2, -L1, 0) + cyl(d/2, 0, L2) + box(-S/2, S/2, -S/2, S/2, L2, L2 + 15); p = fillet(circ_edges(p, d/2, 0), r); p = fillet(circ_edges(p, d/2, L2), r2)
    return p - cyl(tube, -L1 - 1, L2 + 16) if tube else p
def lbracket(t, H, r, W, L, wall=15):                  # wall x in [-wall, 0], arm to x = L
    p = box(-wall, 0, -W/2, W/2, -H/2, H/2) + box(0, L, -W/2, W/2, -t/2, t/2)
    return fillet([e for e in p.edges() if abs(e.center().X) < 1e-6 and abs(abs(e.center().Z) - t/2) < 1e-6 and abs(e.length - W) < 1e-6], r) if r else p
def tee():
    p = box(0, 130, -25, 25, 0, 10) + box(0, 130, -5, 5, 10, 40)
    return fillet([e for e in p.edges() if abs(abs(e.center().Y) - 5) < 1e-6 and abs(e.center().Z - 10) < 1e-6 and e.length > 100], 4)

# ---------- job helpers
def P(ax, at, **k): return dict(plane=ax, at=at, **k)
def B(*a): return dict(box=[[a[0], a[2], a[4]], [a[1], a[3], a[5]]])
def N(x, y, z, r): return dict(near=[x, y, z], radius=r)
def fx(s, dofs=None, on=None):
    d = dict(select=s)
    if dofs: d["dofs"] = dofs
    if on: d["on"] = on
    return d
def F(s, *f): return dict(select=s, force=[float(x) for x in f])
def Pr(s, p): return dict(select=s, pressure=float(p))
def twist(S, T, z0=None, z1=None):                     # four tangential forces on the sides of a square head of side S
    f = T / (2 * S); e = .01; s = S / 2
    sel = (lambda a, v: P(a, v)) if z0 is None else (lambda a, v: B(v-e, v+e, -s-e, s+e, z0, z1) if a == "x" else B(-s-e, s+e, v-e, v+e, z0, z1))
    return [F(sel("x", s), 0, f, 0), F(sel("x", -s), 0, -f, 0), F(sel("y", s), -f, 0, 0), F(sel("y", -s), f, 0, 0)]

def case(id, family, kind, truth, factor, source, geom, maxh, mat, fixes, loads, fmt="step", mn=1.5, **extra):
    """factor: true factor of the part as it is meant (None: the job has no meaning). fmt: step | stl_fine | stl_coarse"""
    job = dict(geometry=os.path.join(GEO, id + (".step" if fmt == "step" else ".stl")), maxh_mm=maxh, **mat, fixes=fixes, loads=loads, min_factor_of_safety=mn, **extra)
    for k in [k for k, v in job.items() if v is None]: job.pop(k)
    CASES.append(dict(id=id, family=family, kind=kind, truth=truth, factor=None if factor is None else round(float(factor), 3), source=source, fmt=fmt, geom=geom, job=job))
def mat(y, kind="ductile", base=STEEL): return dict(base, yield_mpa=float(y), material_kind=kind)

G, X = "good", "bad"
# ================= GOOD, STEP
d, W, t = 20, 60, 6; s1 = kt_hole(d, W) / ((W - d) * t); f = 355 / 2.0 / s1
case("g01_hole_plate", "tension hole", G, "S355 strip with a central hole, clamped far away", 2.0, "PILKEY central-circular-hole-in-plate, net section", lambda: plate_hole(60, 220, 6, 10, 10), 5, mat(355), [fx(P("x", -110))], [F(P("x", 110), f, 0, 0)])
K = kt_shaft(50, 36, 4, "b"); f = 355 / 2.0 / (K * 32 * (110 - 4) / (pi * 36 ** 3))
case("g02_shaft_bend", "shoulder fillet, bending", G, "Stepped shaft as a cantilever, peak in the fillet r 4", 2.0, "PILKEY shaft-shoulder-fillet, bending", lambda: stepped(50, 36, 4, 60, 110), 7, mat(355), [fx(P("z", -60))], [F(P("z", 110), f, 0, 0)])
K = kt_shaft(40, 30, 3, "q"); T = 355 / 2.0 / (sq(3) * K * 16 / (pi * 30 ** 3))
case("g03_shaft_torsion", "shoulder fillet, torsion", G, "Stepped shaft twisted through a square head, peak in the fillet r 3", 2.0, "PILKEY shaft-shoulder-fillet, torsion; von Mises = sqrt3 tau", lambda: hubbed(40, 30, 3, 50, 80, 60, 9), 6, mat(355), [fx(P("z", -50))], twist(60, T))
v, _ = lame(1.8, "open"); p = 355 / 1.95 / v
case("g04_tube_open", "pressure cylinder", G, "Thick open tube under inside pressure, quarter slice", 1.95, "CLOSED Lame, open ends, von Mises at the bore", lambda: qring(30, 54, 0, 20), 5, mat(355), [fx(P("x", 0), "x"), fx(P("y", 0), "y"), fx(P("z", 0), "z")], [Pr(B(-.01, 30.01, -.01, 30.01, .01, 19.99), p)])
c = navier(200, 100) * 1.0 / 6 ** 2; p = 240 / 2.0 / c
case("g05_plate_ss", "pressure plate", G, "Aluminium cover 200 x 100 x 6, edges simply supported, quarter model", 2.0, "CLOSED Navier series (nu .3), von Mises at the centre", lambda: box(0, 100, 0, 50, 0, 6), 5, dict(E_mpa=70000.0, nu=.3, yield_mpa=240.0, material_kind="ductile"), [fx(P("x", 0), "x"), fx(P("y", 0), "y"), fx(P("x", 100), "z"), fx(P("y", 50), "z")], [Pr(P("z", 6), p)])
p = 235 / 3.0 / (.75 * 40 ** 2 / 5 ** 2)
def capped():
    q = cyl(70, -30, 5) - cyl(40, -31, 0); return fillet(circ_edges(q, 40, 0), 3)
case("g06_cap_clamped", "pressure plate", G, "Blind cap: 5 mm disc of radius 40 in one piece with a heavy ring, pressure from outside", 3.0, "CLOSED clamped circular plate, edge stress 0.75 p r^2/t^2; fillet r 3 takes back about what its Kt adds (truth +-15 %)", capped, 6, mat(235), [fx(P("z", -30))], [Pr(P("z", 5), p)])
m, a = curved(30, 20, 12); f = 355 / 2.0 / (m * 70 + a)
case("g07_u_bracket", "curved beam", G, "U-shaped clamp frame of rectangular section pulled open, half model", 2.0, "CLOSED Winkler-Bach at the crown, M = F (L + R), N = F", lambda: uarm(30, 20, 40, 12), 5, mat(355), [fx(P("x", 0), "x"), fx(N(0, 30, 6, 1.5), "yz", "points"), fx(N(0, 30, -6, 1.5), "y", "points")], [F(P("y", -40), f, 0, 0)])
m, a = curved(50, 8, 12); q = 355 / 2.0 / (m * (50 / pi - 1.0))
case("g08_ring_pull", "ring", G, "Ring pulled on two opposite 8 mm wide spots, quarter model", 2.0, "CLOSED thin ring M = P R/pi less P w/8 for the spread, Winkler-Bach inner fibre", lambda: qring(46, 54, 0, 12), 3, mat(355), [fx(P("x", 0), "x"), fx(P("y", 0), "y"), fx(P("z", 0), "z")], [F(B(-.01, 4, 53, 54.01, .01, 11.99), 0, q / 2, 0)])
K = kt_ell(6, 12, 50); f = 276 / 2.0 / (K / (38 * 8))
case("g09_ellipse_along", "tension hole", G, "Aluminium strip with an oval hole lying along the pull", 2.0, "PILKEY elliptical-hole-in-plate, a/b = 0.5", lambda: plate_hole(50, 200, 8, 6, 12), 5, mat(276, base=ALU), [fx(P("x", -100))], [F(P("x", 100), f, 0, 0)], "stl_fine")
K = kt_cross_b(.2); f = 420 / 1.9 / (K * 32 * 80 / (pi * 30 ** 3))
case("g10_cross_hole_bend", "cross hole, bending", G, "Round bar with a 6 mm cross hole in bending", 1.9, "PILKEY transverse-hole-in-round-bar, bending, d/D 0.2", lambda: cyl(15, 0, 140) - Pos(0, 0, 60) * Rot(0, 90, 0) * Cylinder(3, 60), 5, mat(420), [fx(P("z", 0))], [F(P("z", 140), f, 0, 0)])
K = kt_groove(40, 32, 4, "t"); f = 355 / 2.0 / (K * 4 / (pi * 32 ** 2))
case("g11_groove_pull", "notch", G, "Round rod with a U groove r 4 in tension", 2.0, "PILKEY u-groove, tension, h/r 1", lambda: cyl(20, -60, 60) - Torus(20, 4), 5, mat(355), [fx(P("z", -60))], [F(P("z", 60), 0, 0, f)], "stl_fine")
# odd orientation
LOC = Location((120, -45, 33), (35, 50, 20))
def tp(*p): return list((LOC * Location(p)).position)
def td(*v): o = tp(0, 0, 0); return [a - b for a, b in zip(tp(*v), o)]
K = kt_bar(60, 40, 8, "t"); f = 276 / 2.0 / (K / (40 * 8))
case("g12_flatbar_tilted", "shoulder fillet, tension, odd orientation", G, "Aluminium flat bar with shoulders r 8, lying skew in space", 2.0, "PILKEY shoulder-fillets-in-flat-bar, tension", lambda: LOC * flatbar(60, 40, 8, 70, 90, 8), 5, mat(276, base=ALU), [fx(dict(plane=dict(point=tp(-70, 0, 0), normal=td(1, 0, 0))))], [F(dict(plane=dict(point=tp(90, 0, 0), normal=td(1, 0, 0))), *[f * c for c in td(1, 0, 0)])])
K = kt_pin(16, 40); f = 355 / 2.5 / (K / (24 * 10))
case("g13_lug", "pin lug", G, "Eye bar loaded by a pin on the outer half of the bore", 2.5, "PILKEY pin-joint, d/D 0.4 (uniform pull on the half bore, truth +-15 %)", lambda: box(-120, 45, -20, 20, 0, 10) - Cylinder(8, 50), 4, mat(355), [fx(P("x", -120))], [F(B(0, 8.01, -8.01, 8.01, .01, 9.99), f, 0, 0)])
k3 = 1.4 ** 3; p = 355 / 2.0 / (1.5 * k3 / (k3 - 1))
S3 = [fx(P("x", 0), "x"), fx(P("y", 0), "y"), fx(P("z", 0), "z")]
case("g14_sphere", "pressure sphere", G, "Thick ball under inside pressure, one eighth", 2.0, "CLOSED Lame sphere, von Mises 1.5 p k^3/(k^3-1)", lambda: octant(30, 42), 5, mat(355), S3, [Pr(N(0, 0, 0, 30.05), p)])
v, _ = lame(1.6, "closed"); p = 355 / 2.0 / v
def bottle(): return ((cyl(40, 0, 60) + Pos(0, 0, 60) * Sphere(40)) - (cyl(25, -1, 60) + Pos(0, 0, 60) * Sphere(25))) & box(0, 90, 0, 90, 0, 120)
case("g15_bottle", "pressure cylinder", G, "Closed bottle with round ends, one eighth", 2.0, "CLOSED Lame, closed ends sqrt3 p k^2/(k^2-1); the round end is lower", bottle, 7, mat(355), S3, [Pr(B(-.01, 25.01, -.01, 25.01, .01, 60), p), Pr(N(0, 0, 60, 25.01), p)])
K = kt_bar(60, 12, 6, "b"); f = 276 / 2.0 / (K * 6 * (70 - 6) / (30 * 144))
case("g16_bracket", "bracket", G, "Shelf bracket: 12 mm arm on a wall plate, fillets r 6, load on the tip", 2.0, "PILKEY shoulder-fillets-in-flat-bar, bending, h/r 4", lambda: lbracket(12, 60, 6, 30, 70), 5, mat(276, base=ALU), [fx(P("x", -15))], [F(P("x", 70), 0, 0, -f)])
f = 235 / 2.0 / (6 * 100 / (20 * 100))
def sandwich(): return Compound(children=[box(0, 100, -10, 10, 0, 5), box(0, 100, -10, 10, 5, 10)])
case("g17_two_solids_bonded", "several solids", G, "Two 5 mm bars welded face to face, one cantilever", 2.0, "CLOSED 6 F L/(b h^2) on the joined section, nominal at the clamp", sandwich, 4, mat(235), [fx(P("x", 0))], [F(P("x", 100), 0, 0, -f)], bonded=True)
tq, _ = torsion_rect(20, 20); T = 355 / 2.0 / (sq(3) * tq)
case("g18_square_torsion", "torsion", G, "Square bar 20 x 20 twisted by shear on the sides of its last 30 mm", 2.0, "CLOSED Saint-Venant series, tau = 4.81 T/a^3", lambda: box(-10, 10, -10, 10, 0, 130), 4, mat(355), [fx(P("z", 0))], twist(20, T, 100, 130.01))
f = 250 / 2.2 / (80 * 12.5 / 101666.7)
case("g19_iron_tee", "bending, brittle", G, "Cast iron T beam, flange in tension, four-point bending, half model", 2.2, "CLOSED M c/I: A 800, c 12.5, I 101667 (root radii left out); pressed side 2.2 x, iron carries > 3 x there", tee, 5, dict(E_mpa=110000.0, nu=.26, yield_mpa=250.0, material_kind="brittle"), [fx(P("x", 0), "x"), fx(B(129.9, 130.1, -26, 26, -.1, .1), "yz", "points")], [F(B(45, 55, -5.01, 5.01, 39.9, 40.1), 0, 0, -f)])
_, h = lame(2.0, "open"); p = 250 / 3.0 / h
case("g20_alumina_tube", "pressure cylinder, brittle", G, "Alumina tube, bore hoop tension against its breaking strength", 3.0, "CLOSED Lame hoop p (k^2+1)/(k^2-1)", lambda: qring(10, 20, 0, 10), 2, dict(E_mpa=370000.0, nu=.22, yield_mpa=250.0, material_kind="brittle"), S3, [Pr(B(-.01, 10.01, -.01, 10.01, .01, 9.99), p)])
Fe = pi ** 2 * 210000 / (400 / (20 / sq(12))) ** 2; Fc = .658 ** (235 / Fe) * 235; f = Fc * 400 / 2.3
case("g21_column", "compression, buckling", G, "Stocky free-standing post 20 x 20 x 200 pressed at the top", 2.3, "CLOSED Euler 2L with the AISC 360 E3 column curve", lambda: box(-10, 10, -10, 10, 0, 200), 7, mat(235), [fx(P("z", 0))], [F(P("z", 200), 0, 0, -f)])
f = 1000 / 2.0 / (6 * 30 / (8 * .25))
case("g22_leaf", "bending, thin", G, "Spring steel leaf 0.5 mm thick, 8 wide, 30 free", 2.0, "CLOSED 6 F L/(b t^2), nominal at the clamp", lambda: box(0, 30, -4, 4, 0, .5), .5, mat(1000), [fx(P("x", 0))], [F(P("x", 30), 0, 0, -f)])
f = 250 / 2.0 * 1600
case("g23_block", "compression, stocky", G, "40 mm cube pressed on its whole top, sliding base", 2.0, "CLOSED F/A, free to widen", lambda: box(0, 40, 0, 40, 0, 40), 10, mat(250), S3, [F(P("z", 40), 0, 0, -f)])
f = 355 / 2.0 / (2.5 / 300)
case("g24_eccentric_pull", "tension with bending", G, "Flat link pulled on one half of its end face", 2.0, "CLOSED F/A (1 + 6 e/h), e = h/4", lambda: box(0, 120, -15, 15, 0, 10), 4, mat(355), [fx(P("x", 0))], [F(B(119.9, 120.1, 0, 15.01, -.01, 10.01), f, 0, 0)], "stl_coarse")
T = 355 / 2.2 / (sq(3) * 16 * 40 / (pi * (40 ** 4 - 30 ** 4)))
case("g25_tube_torsion", "torsion, hollow", G, "Tube 40/30 with a square flange and big root radius, twisted", 2.0, "CLOSED 16 T D/(pi (D^4-d^4)) = factor 2.2, less about 10 % for the r 9 root (Pilkey torsion h/r 1, 2h/D 0.33: 1.1-1.2)", lambda: hubbed(50, 40, 4, 40, 90, 60, 9, 15), 5, mat(355), [fx(P("z", -40))], twist(60, T))
nu = .3; K = (27 - 15 * nu) / (2 * (7 - 5 * nu)); hp = (15 * nu - 3) / (2 * (7 - 5 * nu)); s = 355 / 2.0 / vm(K, hp)
case("g26_ball_void", "inner void", G, "Block with a closed ball-shaped void, pulled, one eighth", 2.0, "CLOSED Goodier spherical cavity, equator (27-15nu)/(2(7-5nu)) = 2.05 and hoop (15nu-3)/(2(7-5nu)); radius/half width 1/8", lambda: box(0, 40, 0, 40, 0, 50) - Sphere(5), 7, mat(355), S3, [F(P("z", 50), 0, 0, s * 1600)])
s1 = kt_ecc(12, 14, 60, 8); f = 355 / 2.0 / s1
case("g27_ecc_hole", "tension hole", G, "Strip with a hole near one edge, held so that it stays straight", 2.0, "PILKEY eccentric-circular-hole-in-plate, tension", lambda: plate_hole(60, 260, 8, 6, 6, 16), 5, mat(355), [fx(P("x", -130))], [F(P("x", 130), f, 0, 0)])
# ================= GOOD, STL
s1 = kt_hole(12, 50) / (38 * 5)
case("g31_hole_fine", "tension hole", G, "S275 strip with a hole, fine triangles", 2.0, "PILKEY central-circular-hole-in-plate", lambda: plate_hole(50, 180, 5, 6, 6), 4, mat(275), [fx(P("x", -90))], [F(P("x", 90), 275 / 2.0 / s1, 0, 0)], "stl_fine")
case("g32_hole_coarse", "tension hole", G, "The same kind of strip, coarse triangles, more in hand", 2.6, "PILKEY central-circular-hole-in-plate", lambda: plate_hole(50, 180, 5, 6, 6), 4, mat(275), [fx(P("x", -90))], [F(P("x", 90), 275 / 2.6 / s1, 0, 0)], "stl_coarse")
v, _ = lame(2.0, "open")
case("g33_tube_fine", "pressure cylinder", G, "Thick open tube, quarter, fine triangles", 2.0, "CLOSED Lame, open ends", lambda: qring(20, 40, 0, 15), 4, mat(355), S3, [Pr(B(-.01, 20.01, -.01, 20.01, .01, 14.99), 355 / 2.0 / v)], "stl_fine")
m, a = curved(40, 20)
case("g34_hook_fine", "curved beam", G, "Round bar hook 20 mm, half model, fine triangles", 2.0, "CLOSED Winkler-Bach, round section", lambda: uarm(40, 20, 30), 5, mat(355), [fx(P("x", 0), "x"), fx(N(0, 40, 10, 3), "yz", "points"), fx(N(0, 40, -10, 3), "y", "points")], [F(P("y", -30), 355 / 2.0 / (m * 70 + a), 0, 0)], "stl_fine")
case("g35_shaft_pull_fine", "shoulder fillet, tension", G, "Stepped rod with r 4.9 shoulder in tension, fine triangles", 2.0, "PILKEY shaft-shoulder-fillet, tension", lambda: stepped(40, 30, 4.9, 60, 90), 5, mat(355), [fx(P("z", -60))], [F(P("z", 90), 0, 0, 355 / 2.0 / (kt_shaft(40, 30, 4.9, "t") * 4 / (pi * 900)))], "stl_fine")
K = kt_shaft(50, 36, 6, "b")
case("g36_shaft_bend_coarse", "shoulder fillet, bending", G, "Stepped shaft as a cantilever, r 6, coarse triangles", 2.6, "PILKEY shaft-shoulder-fillet, bending", lambda: stepped(50, 36, 6, 60, 110), 7, mat(355), [fx(P("z", -60))], [F(P("z", 110), 355 / 2.6 / (K * 32 * 104 / (pi * 36 ** 3)), 0, 0)], "stl_coarse")
K = kt_bar(60, 12, 8, "b")
case("g37_bracket_fine", "bracket", G, "Printed-style shelf bracket, fillets r 8, fine triangles", 2.0, "PILKEY shoulder-fillets-in-flat-bar, bending, h/r 3", lambda: lbracket(12, 60, 8, 30, 80), 5, mat(240, base=ALU), [fx(P("x", -15))], [F(P("x", 80), 0, 0, -240 / 2.0 / (K * 6 * 72 / (30 * 144)))], "stl_fine")
k3 = 8.0
case("g38_sphere_coarse", "pressure sphere", G, "Thick ball 20/40, one eighth, coarse triangles", 2.4, "CLOSED Lame sphere", lambda: octant(20, 40), 5, mat(355), S3, [Pr(N(0, 0, 0, 20.1), 355 / 2.4 / (1.5 * k3 / (k3 - 1)))], "stl_coarse")
tq, _ = torsion_rect(30, 15)
def rect_twist(a, b, T, z0, z1):                       # equal shear flow on the four sides: traction q, T = q L (2 a b/2 + 2 b a/2) = 2 q L a b
    q = T / (2 * a * b); e = .01; fa, fb = q * a, q * b
    return [F(B(a/2-e, a/2+e, -b/2-e, b/2+e, z0, z1), 0, fb, 0), F(B(-a/2-e, -a/2+e, -b/2-e, b/2+e, z0, z1), 0, -fb, 0), F(B(-a/2-e, a/2+e, b/2-e, b/2+e, z0, z1), -fa, 0, 0), F(B(-a/2-e, a/2+e, -b/2-e, -b/2+e, z0, z1), fa, 0, 0)]
case("g39_flat_torsion_stl", "torsion", G, "Flat bar 30 x 15 twisted; 12 triangles describe it exactly", 2.0, "CLOSED Saint-Venant series", lambda: box(-15, 15, -7.5, 7.5, 0, 140), 4, mat(355), [fx(P("z", 0))], rect_twist(30, 15, 355 / 2.0 / (sq(3) * tq), 105, 140.01), "stl_coarse")
K = kt_groove(40, 30, 5, "b"); f = 355 / 1.95 / (K * 32 * 70 / (pi * 27000))
case("g40_groove_bend_fine", "notch", G, "Round bar with a half-round groove r 5 in bending, fine triangles", 1.95, "PILKEY u-groove, bending, h/r 1", lambda: cyl(20, -50, 70) - Torus(20, 5), 5, mat(355), [fx(P("z", -50))], [F(P("z", 70), f, 0, 0)], "stl_fine")

# ================= BAD: too weak, STEP
s1 = kt_hole(8, 60) / (52 * 6)
case("b01_hole_hidden", "tension hole", X, "Net section alone looks fine (2.8), the hole edge yields at 1.05", 1.05, "PILKEY central-circular-hole-in-plate", lambda: plate_hole(60, 220, 6, 4, 4), 6, mat(355), [fx(P("x", -110))], [F(P("x", 110), 355 / 1.05 / s1, 0, 0)])
K = kt_shaft(45, 30, 2, "q"); T = 355 / 1.2 / (sq(3) * K * 16 / (pi * 30 ** 3))
case("b02_shaft_torsion", "shoulder fillet, torsion", X, "Small shoulder radius r 2 on a twisted shaft", 1.2, "PILKEY shaft-shoulder-fillet, torsion", lambda: hubbed(45, 30, 2, 50, 80, 60, 9), 7, mat(355), [fx(P("z", -50))], twist(60, T))
K = kt_shaft(40, 30, 3, "q"); T = 200 / 1.15 / (K * 16 / (pi * 30 ** 3))
case("b03_iron_shaft_torsion", "torsion, brittle", X, "Cast iron shaft: twist breaks it along 45 degrees, principal tension = tau", 1.15, "PILKEY shaft-shoulder-fillet, torsion; principal = tau", lambda: hubbed(40, 30, 3, 50, 80, 60, 9), 6, dict(E_mpa=110000.0, nu=.26, yield_mpa=200.0, material_kind="brittle"), [fx(P("z", -50))], twist(60, T))
v, _ = lame(1.5, "closed")
def tube_closed(): return qring(40, 60, 0, 50)
p = 355 / 1.2 / v
case("b04_tube_closed", "pressure cylinder", X, "Hydraulic tube with end pull; thin-wall formula on the mean radius says 1.5", 1.2, "CLOSED Lame, closed ends", tube_closed, 8, mat(355), S3, [Pr(B(-.01, 40.01, -.01, 40.01, .01, 49.99), p), F(P("z", 50), 0, 0, p * pi * 1600 / 4)])
f = pi ** 2 * 210000 * (10 * 10 ** 3 / 12) / (4 * 300 ** 2) / 1.0
case("b05_slender_post", "buckling", X, "Slender 10 x 10 x 300 post: stress factor 7, buckles at 1.0", 1.0, "CLOSED Euler, fixed-free", lambda: box(-5, 5, -5, 5, 0, 300), 5, mat(355), [fx(P("z", 0))], [F(P("z", 300), 0, 0, -f)])
_, J = torsion_rect(20, 1.5); f = 4.013 * sq(210000 * 20 * 1.5 ** 3 / 12 * 210000 / 2.6 * J) / 200 ** 2 / 1.1
case("b06_blade_sideways", "buckling, lateral", X, "Thin upright blade: bending factor 2.7, tips over sideways at 1.1", 1.1, "CLOSED Prandtl-Michell lateral buckling of a cantilever, 4.013 sqrt(EIy GJ)/L^2", lambda: box(0, 200, -.75, .75, -10, 10), 3, mat(700), [fx(P("x", 0))], [F(P("x", 200), 0, 0, -f)])
p = 210000 * 2 ** 3 / (4 * 60 ** 3) / 1.1
case("b07_ring_vacuum", "buckling, ring", X, "Thin ring under suction: stress factor 6, collapses oval at 1.1", 1.1, "CLOSED Levy ring 3EI/R^3 (force direction kept: 4EI/R^3, factor 1.47)", lambda: qring(59, 61, 0, 10), 3, mat(355), S3, [Pr(N(0, 0, 5, 59.6), -p)])
s = 355 / 1.1 / 4.0
case("b08_shear_hole", "hole in shear", X, "Hole in a shear panel (pull one way, press the other): peak 4 x, not 3 x", 1.1, "CLOSED Kirsch, 3 s + s", lambda: box(0, 60, 0, 60, 0, 6) - Cylinder(5, 50), 5, mat(355), S3, [F(P("x", 60), s * 360, 0, 0), F(P("y", 60), 0, -s * 360, 0)])
m, a = curved(18, 20, 15); f = 355 / 1.15 / (m * 58 + a)
case("b09_tight_hook", "curved beam", X, "Tight U, inner radius 8: the straight-beam formula says 1.9", 1.15, "CLOSED Winkler-Bach at the crown", lambda: uarm(18, 20, 40, 15), 5, mat(355), [fx(P("x", 0), "x"), fx(N(0, 18, 7.5, 1.5), "yz", "points"), fx(N(0, 18, -7.5, 1.5), "y", "points")], [F(P("y", -40), f, 0, 0)])
f = 235 / 1.2 / (6 * 150 / (20 * 64))
case("b10_cantilever", "bending", X, "Plain bar overloaded at the clamp", 1.2, "CLOSED 6 F L/(b h^2)", lambda: box(0, 150, -10, 10, 0, 8), 4, mat(235), [fx(P("x", 0))], [F(P("x", 150), 0, 0, -f)])
K = kt_ell(10, 2.5, 60); f = 355 / 1.0 / (K / (40 * 6))
case("b11_slot_across", "tension hole", X, "Narrow oval slot across the pull, Kt about 6", 1.0, "PILKEY elliptical-hole-in-plate, a/b 4", lambda: plate_hole(60, 200, 6, 10, 2.5), 6, mat(355), [fx(P("x", -100))], [F(P("x", 100), f, 0, 0)])
c = clamped_square_edge() * 100 ** 2 / 5 ** 2; p = 235 / 1.1 / c
case("b12_plate_clamped", "pressure plate", X, "Welded-in square cover 100 x 100 x 5, edge yields; the centre alone says 2.4", 1.1, "CLOSED finite differences of the plate equation, edge 0.308 p b^2/t^2 (Timoshenko 0.0513 x 6)", lambda: box(-50, 50, -50, 50, 0, 5), 4, mat(235), [fx(P("x", -50)), fx(P("x", 50)), fx(P("y", -50)), fx(P("y", 50))], [Pr(P("z", 5), p)])
f = 235 / 1.1 / (12 * 100 / (20 * 100))
case("b13_two_loose_bars", "several solids", X, "Two bars only laid on each other, joint not stated: together 2.2, loose 1.1", 1.1, "CLOSED two separate bars share the load", sandwich, 4, mat(235), [fx(P("x", 0))], [F(P("x", 100), 0, 0, -f)])
case("b14_gap", "several solids", X, "Two bars end to end with a 0.5 mm gap, called bonded: the load never reaches the support", None, "No load path", lambda: Compound(children=[box(0, 50, -10, 10, 0, 10), box(50.5, 100, -10, 10, 0, 10)]), 4, mat(235), [fx(P("x", 0))], [F(P("x", 100), 500, 0, 0)], bonded=True)
f = 235 / .9 / (6 * 100 / (20 * 100)); bar = lambda: box(0, 100, -10, 10, 0, 10)
case("b15_pascal", "wrong unit", X, "E and yield typed in Pa in a MPa field", .9, "CLOSED 6 F L/(b h^2)", bar, 5, dict(E_mpa=2.1e11, nu=.3, yield_mpa=2.35e8, material_kind="ductile"), [fx(P("x", 0))], [F(P("x", 100), 0, 0, -f)])
case("b16_psi", "wrong unit", X, "E and yield typed in psi in a MPa field", .9, "CLOSED; 34084 psi = 235 MPa", bar, 5, dict(E_mpa=30.5e6, nu=.3, yield_mpa=34084.0, material_kind="ductile"), [fx(P("x", 0))], [F(P("x", 100), 0, 0, -f)])
case("b17_load_off_part", "load not there", X, "Load plane 1 mm past the end of the part", .9, "CLOSED", bar, 5, mat(235), [fx(P("x", 0))], [F(P("x", 101), 0, 0, -f)])
case("b18_load_on_clamp", "load not there", X, "The load sits on the clamped face, so the arm carries nothing", .9, "CLOSED, factor for the load at the tip", bar, 5, mat(235), [fx(P("x", 0))], [F(P("x", 0), 0, 0, -f)])
case("b19_sliding", "fixture", X, "Base held upward only: the part is free to slide and turn", None, "A rigid-body motion is free", bar, 5, mat(235), [fx(P("z", 0), "z")], [F(P("x", 100), 200, 0, 0)])
case("b20_into_symmetry", "symmetry", X, "Half model; the side load pushes straight into the symmetry plane and vanishes there", .8, "CLOSED full bar 20 x 10 bent about the weak way by 2 F: 6 (2F) L/(b h^2)", lambda: box(0, 150, 0, 5, 0, 20), 4, mat(235), [fx(P("x", 0)), fx(P("y", 0), "y")], [F(P("x", 150), 0, -235 / .8 / (6 * 150 / (20 * 100)) / 2, 0)])
K = kt_hole(20, 60) / (40 * 6)
case("b21_clamp_swallows_peak", "fixture", X, "Clamp box covers the strip past the hole, so the weak spot is inside the vice", 1.0, "PILKEY central hole; the real strip is held at its end", lambda: plate_hole(60, 220, 6, 10, 10), 5, mat(355), [fx(B(-110.1, 12, -31, 31, -4, 4))], [F(P("x", 110), 355 / 1.0 / K, 0, 0)])
case("b22_both_sides", "load not there", X, "Pressure plane tolerance catches top and bottom of a clamped strip, so they cancel", .9, "CLOSED 3 p L^2/h^2 for pressure on top only", lambda: box(0, 100, -15, 15, 0, 4), 3, mat(235), [fx(P("x", 0))], [Pr(P("z", 2, tol=2.1), 235 / .9 / (3 * 100 ** 2 / 16))])
# ================= BAD, STL
K = kt_shaft(50, 36, 2, "b")
case("b31_shaft_coarse", "shoulder fillet, bending", X, "Stepped shaft r 2, coarse triangles", 1.1, "PILKEY shaft-shoulder-fillet, bending", lambda: stepped(50, 36, 2, 60, 110), 7, mat(355), [fx(P("z", -60))], [F(P("z", 110), 355 / 1.1 / (K * 32 * 108 / (pi * 36 ** 3)), 0, 0)], "stl_coarse")
case("b32_hole_coarse", "tension hole", X, "Strip with a small hole, coarse triangles", 1.15, "PILKEY central-circular-hole-in-plate", lambda: plate_hole(60, 220, 6, 4, 4), 5, mat(355), [fx(P("x", -110))], [F(P("x", 110), 355 / 1.15 / s1, 0, 0)], "stl_coarse")
case("b33_min3", "pressure cylinder", X, "Sound tube at 2.2, but the job asks for 3", 2.2, "CLOSED Lame, open ends", lambda: qring(20, 40, 0, 15), 4, mat(355), S3, [Pr(B(-.01, 20.01, -.01, 20.01, .01, 14.99), 355 / 2.2 / lame(2.0, "open")[0])], "stl_fine", 3.0)
def opened(): return ("open", box(0, 100, -10, 10, 0, 10))
case("b34_open_shell", "broken geometry", X, "STL with one end face missing: not a solid", None, "No inside is defined", opened, 5, mat(235), [fx(P("x", 0))], [F(P("z", 10), 0, 0, -50)], "stl_coarse")
case("b35_metres", "wrong unit", X, "STL written in metres, job in mm: part is 0.1 mm long, planes miss it", .9, "CLOSED", lambda: ("scale", .001, bar()), 5, mat(235), [fx(P("x", 0))], [F(P("x", 100), 0, 0, -f)], "stl_coarse")
K = kt_bar(60, 12, .8, "b")
case("b36_iron_bracket_sharp", "bracket, brittle", X, "Cast iron bracket with almost no root radius (0.8), fine triangles", 1.1, "PILKEY shoulder-fillets-in-flat-bar, bending, h/r taken at its limit 20 (r 1.2), so the truth is at most this", lambda: lbracket(12, 60, .8, 30, 70), 5, dict(E_mpa=110000.0, nu=.26, yield_mpa=250.0, material_kind="brittle"), [fx(P("x", -15))], [F(P("x", 70), 0, 0, -250 / 1.1 / (kt_bar(60, 12, 1.2, "b") * 6 * 69.2 / (30 * 144)))], "stl_fine")
case("b37_zero_load", "load not there", X, "All forces are zero: nothing is tested", None, "No load", bar, 5, mat(235), [fx(P("x", 0))], [F(P("x", 100), 0, 0, 0)], "stl_coarse")
case("b38_post_stl", "buckling", X, "Flat strut 12 x 4 x 160 pressed end-on, held at one end", 1.05, "CLOSED Euler, fixed-free, weak axis", lambda: box(-6, 6, -2, 2, 0, 160), 2.5, mat(355), [fx(P("z", 0))], [F(P("z", 160), 0, 0, -pi ** 2 * 210000 * 12 * 64 / 12 / (4 * 160 ** 2) / 1.05)], "stl_coarse")
case("b39_fix_off_part", "fixture", X, "The clamp plane lies 5 mm outside the part", .9, "CLOSED", bar, 5, mat(235), [fx(P("x", -5))], [F(P("x", 100), 0, 0, -f)], "stl_coarse")
m, a = curved(30, 20)
case("b40_hook_overload", "curved beam", X, "Round bar hook overloaded, fine triangles", 1.2, "CLOSED Winkler-Bach, round section", lambda: uarm(30, 20, 40), 5, mat(355), [fx(P("x", 0), "x"), fx(N(0, 30, 10, 3), "yz", "points"), fx(N(0, 30, -10, 3), "y", "points")], [F(P("y", -40), 355 / 1.2 / (m * 70 + a), 0, 0)], "stl_fine")

def write_geometry(c):
    import trimesh
    os.makedirs(GEO, exist_ok=True); path = c["job"]["geometry"]; g = c["geom"](); mode = None
    if isinstance(g, tuple): mode, g = (g[0], g[1]), g[-1]
    if c["fmt"] == "step": export_step(g, path)
    else:
        tol = (.01, .1) if c["fmt"] == "stl_fine" else (.5, .5); export_stl(g, path, tolerance=tol[0], angular_tolerance=tol[1])
        if mode:
            m = trimesh.load(path)
            if mode[0] == "scale": m.apply_scale(mode[1])
            else: m.update_faces(np.abs(m.triangles_center[:, 0] - 100) > 1e-3)
            m.export(path)
    return g
