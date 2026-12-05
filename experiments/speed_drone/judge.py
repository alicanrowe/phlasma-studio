"""Physics judge for the speed quad: powertrain + flight + thermal + structure, from the geometry and the BEMT prop model.

Everything is a simulation of a stated model; nothing is measured. Each constant that is an assumption is in ASSUME with its
range, and Monte Carlo (mc) draws from those ranges so the evidence record carries P(pass) and a pessimistic margin, not one number.

Axes: thrust axis tilt tau from vertical, flight level at speed V. T cos(tau) = m g, T sin(tau) = D. The motors are canted
`cant` degrees from the body's up axis; body angle of attack is cant - tau (degrees, nose up positive).
"""
import math
import numpy as np

from prop import Prop, RHO, A_SOUND
import airframe as AF

G = 9.81
M_ADV = 1.0              # advancing-blade tip Mach the throttle is held under: the BEMT wave-drag model is not trusted past it
# assumption -> (nominal, low, high)  [all are stated, none measured]
ASSUME = {
    "ct_mult":    (0.92, 0.85, 1.00, "BEMT thrust vs a real moulded prop (static BEMT runs high)"),
    "cp_mult":    (1.00, 0.90, 1.12, "BEMT shaft power vs a real prop"),
    "cda_mult":   (1.15, 0.95, 1.45, "unmodelled drag: cables, hatch lines, prop H-force, interference"),
    "rb_mult":    (1.00, 0.80, 1.40, "battery internal resistance vs the nominal pack"),
    "voc_cell":   (4.02, 3.95, 4.10, "volts per cell at the start of the run"),
    "mass_mult":  (1.06, 1.00, 1.14, "wiring, glue, fasteners, print tolerances"),
    "strength":   (1.00, 0.80, 1.15, "printed PA-CF strength vs the nominal 55 MPa across layers"),
    "rear_ov":    (0.40, 0.20, 0.70, "share of the front prop wake that enters the rear props"),
    "kv_mult":    (1.00, 0.97, 1.03, "motor Kv tolerance"),
}


def nominal():
    return {k: v[0] for k, v in ASSUME.items()}


def sample(rng):
    return {k: float(rng.triangular(v[1], v[0], v[2])) for k, v in ASSUME.items()}


# ----------------------------------------------------------------------------------------------- mass
def mass(d, br, m):
    """kg, from the B-rep areas plus bought-part masses (marked estimates)."""
    wall = d["wall"]
    shell = br["shell_area_mm2"] * wall * 1.2e-6 * 1.15                   # 1.2 g/cc PA-CF, +15 % joints and ribs
    struts = br["strut_area_mm2"] * 1.2 * 1.2e-6 * 1.1
    nacs = br["nac_area_mm2"] * 0.8 * 2.7e-6
    motors = 4 * 0.072
    props = 4 * 0.007
    esc = 0.038
    avionics = 0.030 + 0.050 + 0.020
    gim = 0.040 + 0.000045 * d["gimbal_r"] ** 2
    wh = d["S"] * 3.7 * d["cap_Ah"]
    batt = wh / 150.0 + 0.030
    parts = dict(shell=shell, struts=struts, nacelles=nacs, motors=motors, props=props, esc=esc, avionics=avionics, gimbal=gim, battery=batt, wiring=0.030)
    tot = sum(parts.values()) * m["mass_mult"]
    return tot, parts, wh


# ----------------------------------------------------------------------------------------------- drag
def cf_turb(re, mach):
    return 0.455 / (math.log10(max(re, 1e5)) ** 2.58) * (1 + 0.144 * mach ** 2) ** -0.65


def cda(d, br, V, alpha_deg, m):
    """drag area (m^2) = sum of component C_f * FF * S_wet, flat-plate friction at the component's own Reynolds number."""
    mu = 1.8e-5
    M = V / A_SOUND
    L = d["L"] * 1e-3
    re = RHO * V * L / mu
    dmax = math.sqrt(4 * br["fus_frontal_mm2"] / math.pi) * 1e-3
    f = L / dmax
    ff = 1 + 60 / f ** 3 + f / 400
    A = cf_turb(re, M) * ff * br["fus_area_mm2"] * 1e-6
    cs = d["strut_chord"] * 1e-3
    A += cf_turb(RHO * V * cs / mu, M) * (1 + 2 * 0.14 + 60 * 0.14 ** 4) * br["strut_area_mm2"] * 1e-6
    A += cf_turb(RHO * V * 0.06 / mu, M) * 1.3 * br["nac_area_mm2"] * 1e-6
    A *= 1.10                                           # strut/pod/body junction interference
    # crossflow drag when the body is not nose-on (slender body, sin^3), planform from the length and width
    a = math.radians(abs(alpha_deg))
    splan = 0.72 * L * 2 * d["w"] * 1e-3
    A += 1.1 * splan * abs(math.sin(a)) ** 3
    return A * m["cda_mult"]


# ----------------------------------------------------------------------------------------------- powertrain
class Power:
    """prop tables over (rpm, axial speed) and the motor + pack equations."""

    def __init__(self, d, m):
        self.d, self.m = d, m
        self.prop = Prop(d["D_in"], d["pitch_in"])
        self.rpm_g = np.linspace(6000, 70000, 17)
        self.v_g = np.linspace(0, 190, 15)
        RR, VV = np.meshgrid(self.rpm_g, self.v_g, indexing="ij")
        T, Q, mt = self.prop.solve(RR, VV)
        self.T, self.Q, self.M = T * m["ct_mult"], Q * m["cp_mult"], mt
        self.Kv = d["Kv"] * m["kv_mult"]
        self.ke = 60.0 / (2 * math.pi * self.Kv)          # V s/rad = N m/A
        self.Rm = 0.040 * (d["Kv"] / 900.0) ** 2           # ohm, generic 2807-class winding scaled with Kv^2 (assumed)
        self.i0 = 1.8
        self.Rb = 4.0e-3 * d["S"] / d["cap_Ah"] * m["rb_mult"]
        self.Voc = d["S"] * m["voc_cell"]
        self.i_lim_motor = min(80.0, 120.0 * d["cap_Ah"] / 4.0)          # ESC burst rating, or the pack's C limit shared over four
        self.rpm_f = np.linspace(6000, 70000, 220)

    def _interp(self, tab, rpm, vax):
        # bilinear in (rpm, v)
        from scipy.interpolate import RegularGridInterpolator
        f = RegularGridInterpolator((self.rpm_g, self.v_g), tab, bounds_error=False, fill_value=None)
        pts = np.stack([rpm, np.full_like(rpm, vax)], axis=1)
        return f(pts)

    def curve(self, vax, vip=0.0):
        T = self._interp(self.T, self.rpm_f, vax)
        Q = self._interp(self.Q, self.rpm_f, vax)
        Mt = self._interp(self.M, self.rpm_f, vax)
        om = self.rpm_f * 2 * math.pi / 60.0
        mu = vip / (om * self.prop.R)                    # edgewise advance ratio of the rotor disc
        Q = Q * (1.0 + 2.3 * mu ** 2)                    # profile power rises with edgewise flow (helicopter theory, Bailey; not fitted)
        madv = np.sqrt((om * self.prop.R + vip) ** 2 + vax ** 2) / A_SOUND
        I = np.maximum(Q / self.ke, 0.0) + self.i0
        return T, Q, I, madv, mu

    def full_throttle(self, vax_f, vax_r, vip=0.0):
        """thrusts of the front and rear pair at full throttle with pack sag; returns dict. The motors are held to the current limit
        and the advancing blade tip to Mach M_ADV (throttle backs off to stay inside both)."""
        Tf, Qf, If, Mf, muf = self.curve(vax_f, vip)
        Tr, Qr, Ir, Mr, mur = self.curve(vax_r, vip)
        w = self.rpm_f * 2 * math.pi / 60.0
        itot = 4 * 20.0
        for _ in range(6):
            vt = self.Voc - self.Rb * itot - 0.03 * itot / 4.0 * 0.0
            vt = vt * 0.985                                    # ESC drop
            ok_f = (self.ke * w + If * self.Rm <= vt) & (If <= self.i_lim_motor) & (Mf <= M_ADV)
            ok_r = (self.ke * w + Ir * self.Rm <= vt) & (Ir <= self.i_lim_motor) & (Mr <= M_ADV)
            jf = np.where(ok_f)[0]
            jr = np.where(ok_r)[0]
            jf = jf.max() if len(jf) else 0
            jr = jr.max() if len(jr) else 0
            itot = 2 * If[jf] + 2 * Ir[jr]
        lim = "current" if (If[jf] >= self.i_lim_motor * 0.97 or Ir[jr] >= self.i_lim_motor * 0.97) else ("tip Mach" if (Mf[jf] >= M_ADV - 0.02 or Mr[jr] >= M_ADV - 0.02) else "voltage")
        return dict(Tf=float(Tf[jf]), Tr=float(Tr[jr]), If=float(If[jf]), Ir=float(Ir[jr]), rpm_f=float(self.rpm_f[jf]), rpm_r=float(self.rpm_f[jr]),
                    Mf=float(Mf[jf]), Mr=float(Mr[jr]), muf=float(muf[jf]), Itot=float(itot), Vt=float(vt), limit=lim, Qf=float(Qf[jf]), Qr=float(Qr[jr]))


def thrust_avail(pw, d, V, tau):
    vax = V * math.sin(tau)
    vip = V * math.cos(tau)
    ff = pw.full_throttle(vax, vax, vip)
    A = math.pi * pw.prop.R ** 2
    vi = -vax / 2 + math.sqrt(vax ** 2 / 4 + max(ff["Tf"], 1e-3) / (2 * RHO * A))
    vax_r = vax + pw.m["rear_ov"] * 2 * vi
    ff = pw.full_throttle(vax, vax_r, vip)
    ff["T"] = 2 * ff["Tf"] + 2 * ff["Tr"]
    ff["vi"] = vi
    return ff


# ----------------------------------------------------------------------------------------------- flight
def top_speed(d, br, m, pw=None, vmax=262.0):
    """highest V where thrust available at full throttle >= thrust needed, with the body at its own trim angle."""
    mt, parts, wh = mass(d, br, m)
    W = mt * G
    pw = pw or Power(d, m)
    cant = d["cant"]
    best = None
    prev_ok = None
    rows = []
    for V in np.arange(20.0, vmax, 4.0):
        def f(t):
            al = cant - math.degrees(t)
            return math.atan2(0.5 * RHO * V * V * cda(d, br, V, al, m), W) - t
        lo, hi = 0.0, math.radians(89.0)
        for _ in range(30):                          # trim angle: the thrust tilt at which thrust balances weight and drag
            mid = 0.5 * (lo + hi)
            if f(mid) > 0:
                lo = mid
            else:
                hi = mid
        tau = 0.5 * (lo + hi)
        alpha = cant - math.degrees(tau)
        Dr = 0.5 * RHO * V * V * cda(d, br, V, alpha, m)
        Treq = math.hypot(W, Dr)
        ff = thrust_avail(pw, d, V, tau)
        rows.append((V, Treq, ff["T"], math.degrees(tau), alpha))
        if ff["T"] >= Treq:
            best = (V, ff, Dr, Treq, math.degrees(tau), alpha)
        else:
            break
    if best is None:
        return dict(v_top=0.0, mass=mt, parts=parts, wh=wh, rows=rows)
    V, ff, Dr, Treq, tau, alpha = best
    # refine the crossing linearly between the last passing row and the first failing row
    if len(rows) >= 2 and rows[-1][2] < rows[-1][1] and len(rows) > 1:
        a, b = rows[-2], rows[-1]
        fa, fb = a[2] - a[1], b[2] - b[1]
        V = a[0] + (b[0] - a[0]) * fa / (fa - fb) if fa != fb else a[0]
    p_el = 2 * ff["If"] * ff["Vt"] + 2 * ff["Ir"] * ff["Vt"]
    p_shaft = 2 * ff["Qf"] * ff["rpm_f"] * 2 * math.pi / 60 + 2 * ff["Qr"] * ff["rpm_r"] * 2 * math.pi / 60
    return dict(clipped=bool(V >= vmax - 5), v_top=float(V), mass=mt, parts=parts, wh=wh, drag_n=Dr, thrust_n=Treq, tau_deg=tau, alpha_deg=alpha, ff=ff, p_el=p_el, p_shaft=p_shaft,
                eta=p_shaft / max(p_el, 1.0), rows=rows, W=W, pw=pw)


def hover_tw(d, br, m, res):
    """static thrust at full throttle over weight."""
    pw = res["pw"]
    ff = pw.full_throttle(0.0, 0.0)
    return (2 * ff["Tf"] + 2 * ff["Tr"]) / res["W"], ff


# ----------------------------------------------------------------------------------------------- thermal and energy
def thermal(d, res, m, t_run=30.0, t_amb=30.0):
    ff = res["ff"]
    Cth, Tm = 55.0, t_amb
    for _ in range(int(t_run / 0.1)):
        I = 0.5 * (ff["If"] + ff["Ir"])
        P = I * I * 0.040 * (d["Kv"] / 900.0) ** 2 * (1 + 0.0039 * (Tm - 20))
        G = 0.35 + 0.015 * res["v_top"]
        Tm += 0.1 * (P - G * (Tm - t_amb)) / Cth
    pk = ff["Itot"] ** 2 * 4.0e-3 * d["S"] / d["cap_Ah"] * m["rb_mult"]
    Tb = t_amb + 0.8 * pk * t_run / ((res["parts"]["battery"]) * 1000.0)
    e = res["p_el"] * t_run * 0.8 / 3600.0
    return dict(winding_c=Tm, pack_c=Tb, energy_wh=e, pack_wh=res["wh"], pack_c_rate=ff["Itot"] / d["cap_Ah"], cell_v_load=ff["Vt"] / d["S"])


# ----------------------------------------------------------------------------------------------- structure
def _shell_I(d, x_frac, wall):
    """second moment (m^4) and radius of the thin-wall superellipse shell at a station, about the horizontal axis, plus dims."""
    st = AF.stations(d)
    xs = [s[0] for s in st]
    L = d["L"]
    x = L / 2 - x_frac * L
    w = float(np.interp(x, xs[::-1], [s[1] for s in st][::-1]))
    h = float(np.interp(x, xs[::-1], [s[2] for s in st][::-1]))
    n = 2.3
    t = np.linspace(0, 2 * math.pi, 200, endpoint=False)
    y = w * np.sign(np.cos(t)) * np.abs(np.cos(t)) ** (2 / n)
    z = h * np.sign(np.sin(t)) * np.abs(np.sin(t)) ** (2 / n)
    ds = np.hypot(np.diff(np.append(y, y[0])), np.diff(np.append(z, z[0])))
    I = float((z ** 2 * ds * wall).sum()) * 1e-9 * 1e-3 * 1e3 * 1e-3      # mm^3 -> m^4: (mm^2*mm*mm)=mm^4 -> *1e-12
    I = float((z ** 2 * ds * wall).sum()) * 1e-12
    return I, h * 1e-3, w * 1e-3


def structure(d, br, m, res, n_limit=2.5):
    ff = res["ff"]
    uts = 55e6 * m["strength"]                       # Pa, printed PA-CF across layers (assumed)
    E = 6.0e9
    out = {}
    # 1. strut root: thrust of the pair's motor times the strut length, at the limit load factor
    cs = d["strut_chord"] * 1e-3
    Lstrut = (d["D_in"] * 25.4 / 2 + d["gap"]) * 1e-3
    a_o, b_o = 0.5 * cs * 1.25 * 0.95, 0.5 * 0.14 * cs * 1.25
    tw = 1.2e-3
    a_i, b_i = a_o - tw, b_o - tw
    I_chord = math.pi / 4 * (a_o ** 3 * b_o - a_i ** 3 * b_i)
    I_thick = math.pi / 4 * (a_o * b_o ** 3 - a_i * b_i ** 3)
    T_m = max(ff["Tf"], ff["Tr"], 1e-3)
    cant = math.radians(d["cant"])
    Mx = n_limit * T_m * math.sin(cant) * Lstrut          # load along the chord: strong axis
    Mz = n_limit * T_m * math.cos(cant) * Lstrut          # load along the thickness: weak axis
    s = Mx * a_o / I_chord + Mz * b_o / I_thick
    out["strut_root_mpa"] = s / 1e6
    out["strut_margin"] = uts / s
    # 2. fuselage bending: gust normal force + motor vertical loads vs weight, along the length
    q = 0.5 * RHO * res["v_top"] ** 2
    splan = 0.72 * d["L"] * 1e-3 * 2 * d["w"] * 1e-3
    dalpha = 6.0 / max(res["v_top"], 20.0)
    N = q * splan * 1.8 * dalpha
    xs = np.linspace(0.02, 0.98, 49)
    Lm = d["L"] * 1e-3
    F = n_limit * res["W"]
    xf = 0.5 * Lm - (0.5 * Lm - d["L"] * 0.10 * 1e-3)       # position of front motors from the nose
    xf = (0.5 - 0.10) * Lm * 0 + (0.5 * Lm - d["L"] * 0.10e-3)
    xr = (0.5 * Lm + d["L"] * 0.26e-3)
    Fz_f = 2 * ff["Tf"] * math.cos(cant) * n_limit
    Fz_r = 2 * ff["Tr"] * math.cos(cant) * n_limit
    best = 0.0
    for xp in xs:
        xx = xp * Lm
        M = 0.0
        # moment at xx from the nose side
        M += -F * (xx ** 2) / (2 * Lm)             # weight uniform (down)
        M += N * 1.0 * (xx ** 2) / (2 * Lm)        # gust normal force uniform (up)
        if xx > xf:
            M += Fz_f * (xx - xf)
        if xx > xr:
            M += Fz_r * (xx - xr)
        I, h, w = _shell_I(d, xp, d["wall"] * 1e0)
        sig = abs(M) * h / max(I, 1e-14)
        best = max(best, sig)
    out["fuselage_mpa"] = best / 1e6
    out["fuselage_margin"] = uts / max(best, 1.0)
    # 3. skin buckling in the same bending
    I, h, w = _shell_I(d, 0.30, d["wall"])
    r_eff = 0.5 * (w + h)
    sig_cr = 0.6 * E * (d["wall"] * 1e-3) / r_eff * 0.30
    out["skin_buckling_mpa"] = sig_cr / 1e6
    out["buckling_margin"] = sig_cr / max(best, 1.0)
    # 4. canopy pressure (stagnation + 30 %), clear PC 2.0 mm, clamped plate of the nose radius
    p = 1.3 * q
    a = d["w"] * 0.86 * 1e-3
    sc = 0.75 * p * (a / 2.0e-3) ** 2
    out["canopy_mpa"] = sc / 1e6
    out["canopy_margin"] = 60e6 / max(sc, 1.0)
    # 5. rotor centrifugal stress at the highest rpm used, carbon prop (assumed 350 MPa)
    om = max(ff["rpm_f"], ff["rpm_r"]) * 2 * math.pi / 60
    sc2 = 1550.0 * om ** 2 * (res["pw"].prop.R ** 2) / 2 * 0.55
    out["prop_centrifugal_mpa"] = sc2 / 1e6
    out["prop_margin"] = 350e6 / sc2
    # 6. arm natural frequency vs blade-pass frequency at the run rpm (three blades), cantilever of the strut
    mass_end = 0.072 + 0.007 + br["nac_area_mm2"] / 4 * 0.8 * 2.7e-9
    fn = 0.5 / math.pi * math.sqrt(3 * E * I_thick / (Lstrut ** 3 * mass_end))
    f1 = max(ff["rpm_f"], ff["rpm_r"]) / 60.0
    out["strut_fn_hz"] = fn
    out["prop_1p_hz"] = f1
    out["resonance_note"] = "1P excites the strut weak axis"
    return out
