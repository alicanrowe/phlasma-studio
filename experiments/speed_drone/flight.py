"""System model and judge for the speed platform: battery -> ESC -> motor -> propeller (blade-element table) -> airframe drag,
lift and trim -> top speed, acceleration run, motor temperature, battery limits, pylon stress. Then Monte Carlo over the
uncertain inputs so every requirement carries P(pass) and a margin, the way phlasma.cad.judge does for plates and drives.

Everything marked ASSUMED below is a catalogue-trend or textbook value, not a measurement. The evidence record lists them.
SI units inside; the design dict uses mm, in, mAh.
"""
import math

import numpy as np

from . import geometry as G
from . import prop as PR

RHO0, A0, MU, G0 = 1.225, 340.3, 1.81e-5, 9.81
ASSUMED = {
    "motor_Rm_I0_scaling": "winding resistance and no-load current follow catalogue trends with stator volume and KV; no vendor sheet used",
    "battery": "165 Wh/kg pack, 3.5 mOhm per cell at 1300 mAh scaled 1/capacity, 4.1 V/cell at the start of a run, 120C 10 s burst",
    "airfoil_polar": "prop blade section lift/drag/transonic rise are generic thin-section values (prop.py)",
    "carbon_laminate": "pylon flexural strength N(380, 60) MPa, E 55 GPa: 2-ply twill carbon/epoxy with bonded-joint knockdown",
    "drag": "skin-friction + form factor + pod bluff-body Cd 0.25 + 10 percent interference; no tunnel data",
    "prop_in_oblique_flow": "thrust and power derated by (1 - 0.5 sin^2 psi) for inclined-disc flow; textbook trend",
    "avionics": "60 g avionics, 3 A draw",
}


# ------------------------------------------------------------------------------------------------ masses
def motor(P):
    d, h, m = G.MOTORS[int(round(P["mc"]))]
    d2h = d * d * h
    kv = P["kv"]
    Rm = 0.0026 * (kv / 1000) ** 2 * (3174 / d2h) ** 1.2
    I0 = 0.5 * (d2h / 3174) ** 0.7 * (kv / 1000) ** 0.8
    return dict(d=d, h=h, m=m * 1e-3, Rm=Rm, I0=I0, kv=kv, Kt=60 / (2 * math.pi * kv),
                Cth=m * 1e-3 * 450.0, area=(math.pi * (d + 2) * 1e-3 * (h + 8) * 1e-3 * 1.8))


def pack(P):
    S, cap = P["S"], P["cap"]
    Wh = S * 3.7 * cap / 1000
    return dict(m=Wh / 165.0 + 0.020, R=S * 0.0035 * 1300 / cap, V0=S * 4.1, Wh=Wh, vol_cc=Wh / 165.0 / 2.0 * 1000 / 1.0 * 0.001 * 1000,
                Imax=120 * cap / 1000)


def masses(P, est):
    mo = motor(P)
    pk = pack(P)
    esc = 0.016 + 0.00017 * P.get("esc_a", 80)
    m_props = 4 * 0.0065
    m = dict(structure=est["m_struct"] * 1e-3, motors=4 * mo["m"], props=m_props, battery=pk["m"], esc=esc, avionics=0.060, wiring=0.018)
    m["total"] = sum(m.values())
    return m


# ------------------------------------------------------------------------------------------------ aero
def aero_coeffs(est, V, rho, ksc=1.0):
    M = V / A0
    L = est["L_m"]
    Re = max(rho * V * L / MU, 1e5)
    cf = 0.455 / (math.log10(Re) ** 2.58) / (1 + 0.144 * M * M) ** 0.65
    f = est["fineness"]
    ff = 1 + 60 / f ** 3 + f / 400
    CdA = (cf * ff * 1.10 * est["S_wet"] + 0.25 * est["A_pod"]) * ksc
    return CdA


def lift_curve(est):
    b = est["span"]
    AR = b * b / est["S_plan"]
    cla = 2 * math.pi * AR / (2 + math.sqrt(4 + AR * AR))            # Helmbold, per rad
    return cla, AR


# ------------------------------------------------------------------------------------------------ motor + prop operating point
def operate(P, V, psi, n=None, ksc=1.0, kct=1.0, kcp=1.0, Rb_scale=1.0, throttle=1.0, limit=True):
    """with limit=True the controller backs the throttle off to keep the pack and each ESC inside their current ratings"""
    o = _operate(P, V, psi, n, ksc, kct, kcp, Rb_scale, throttle)
    if not limit:
        return o
    Ilim = min(P.get("_cmax", 120.0) * P["cap"] / 1000, 4 * P.get("esc_a", 80.0))
    over = o["Itot"] > Ilim
    if not np.any(over):
        return o
    V, psi = np.broadcast_arrays(np.asarray(V, float), np.asarray(psi, float))
    lo = np.full(V.shape, 0.2); hi = np.full(V.shape, float(throttle))
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        oo = _operate(P, V, psi, n, ksc, kct, kcp, Rb_scale, mid)
        lo = np.where(oo["Itot"] <= Ilim, mid, lo); hi = np.where(oo["Itot"] <= Ilim, hi, mid)
    o2 = _operate(P, V, psi, n, ksc, kct, kcp, Rb_scale, lo)
    return {k: np.where(over, o2[k], o[k]) for k in o}


def _operate(P, V, psi, n=None, ksc=1.0, kct=1.0, kcp=1.0, Rb_scale=1.0, throttle=1.0):
    """full-throttle (or given-n) operating point for arrays V, psi (rad). Returns dict of arrays.
    Solves the motor/pack voltage balance for the shaft speed with a vectorised bisection."""
    mo, pk = motor(P), pack(P)
    D = P["Dp_in"] * 0.0254
    V, psi = np.broadcast_arrays(np.asarray(V, float), np.asarray(psi, float))
    rho = RHO0
    Vax = V * np.cos(psi)
    skew = 1 - 0.5 * np.sin(psi) ** 2
    Ke = mo["Kt"]
    def state(nn):
        J = Vax / np.maximum(nn * D, 1e-6)
        Mt = np.sqrt((math.pi * nn * D) ** 2 + Vax ** 2) / A0
        ct, cp = PR.coeffs(J, Mt, P["pd"])
        ct = ct * kct * skew; cp = cp * kcp * skew
        Q = cp * rho * nn ** 2 * D ** 5 / (2 * math.pi)
        I = Q / mo["Kt"] + mo["I0"]
        T = ct * rho * nn ** 2 * D ** 4
        return J, Mt, ct, cp, Q, I, T
    def resid(nn):
        _, _, _, _, _, I, _ = state(nn)
        Itot = 4 * I * (1.0) + 3.0
        Vp = pk["V0"] - Itot * pk["R"] * Rb_scale
        return throttle * Vp - Ke * 2 * math.pi * nn - I * mo["Rm"] * 1.15       # 15 percent for ESC FET + wiring resistance
    lo = np.full(V.shape, 1.0); hi = np.full(V.shape, 1200.0)
    for _ in range(36):
        mid = 0.5 * (lo + hi)
        r = resid(mid)
        lo = np.where(r > 0, mid, lo); hi = np.where(r > 0, hi, mid)
    nn = 0.5 * (lo + hi) if n is None else np.full(V.shape, n)
    J, Mt, ct, cp, Q, I, T = state(nn)
    rear = np.where(True, 1.0, 1.0)
    ovl = max(0.0, 1 - P["o"])
    wake = 1.0 - 0.0                                           # per-prop thrust handled below with the pair factor
    T4 = 2 * T * (1 + (1 - 0.14 * ovl * np.minimum(1.0, V / 40)))        # rear pair loses up to 14 percent at full overlap
    Itot = 4 * I + 3.0
    Vp = pk["V0"] - Itot * pk["R"] * Rb_scale
    Pel = Vp * Itot
    Pshaft = 4 * Q * 2 * math.pi * nn
    return dict(n=nn, rpm=nn * 60, J=J, Mtip=Mt, T=T4, I=I, Itot=Itot, Vp=Vp, Pel=Pel, Pshaft=Pshaft, Q=Q,
                ploss=I * I * mo["Rm"] * 1.0 + 3.0 * (nn / 500) ** 1.7 * (mo["d"] * mo["d"] * mo["h"] / 3174) ** 0.6,
                eta_p=np.where(Pshaft > 1, T4 * V * np.cos(psi) / np.maximum(Pshaft, 1e-6), 0.0), vcell=Vp / P["S"])


# ------------------------------------------------------------------------------------------------ trim and top speed
def trim_grid(P, est, mass, V, ksc=1.0, kct=1.0, kcp=1.0, Rb_scale=1.0, kcl=1.0):
    """for each V (array) find the level-flight trim at full throttle by scanning alpha. Returns dict of arrays at the trim and
    net axial acceleration a = (T cos psi - D) / m."""
    beta = math.radians(P["beta"])
    al = np.radians(np.linspace(-6, 13, 20))
    Vv, Aa = np.meshgrid(V, al, indexing="ij")
    psi = Aa + beta
    op = operate(P, Vv, psi, ksc=ksc, kct=kct, kcp=kcp, Rb_scale=Rb_scale)
    cla, AR = lift_curve(est)
    q = 0.5 * RHO0 * Vv ** 2
    CL = cla * kcl * (Aa + math.radians(1.0))
    Lf = q * est["S_plan"] * CL
    e = 0.65
    Di = Lf ** 2 / np.maximum(q * math.pi * e * est["span"] ** 2, 1e-9)
    D0 = np.array([aero_coeffs(est, v, RHO0, ksc) for v in V])[:, None] * q
    D = D0 + Di
    W = mass * G0
    vert = op["T"] * np.sin(psi) + Lf - W
    ax = (op["T"] * np.cos(psi) - D) / mass
    # root of vert in alpha for each V (vert rises with alpha)
    out = {k: np.full(len(V), np.nan) for k in ("alpha", "ax", "T", "I", "Itot", "rpm", "Mtip", "Pel", "vcell", "ploss", "D", "eta_p", "L")}
    out["ok"] = np.zeros(len(V), bool)
    for i in range(len(V)):
        v = vert[i]
        if v[-1] < 0:
            continue                      # cannot hold altitude at full throttle even at max alpha
        if v[0] > 0:
            k, f = 0, 0.0                 # excess vertical capacity at the lowest alpha: use it (descend not allowed), take alpha_min
        else:
            k = int(np.argmax(v > 0)) - 1
            f = float(-v[k] / (v[k + 1] - v[k]))
        def at(a):
            return a[i, k] + f * (a[i, min(k + 1, len(al) - 1)] - a[i, k])
        out["alpha"][i] = math.degrees(at(Aa))
        out["ax"][i] = at(ax)
        for kk, arr in (("T", op["T"]), ("I", op["I"]), ("Itot", op["Itot"]), ("rpm", op["rpm"]), ("Mtip", op["Mtip"]),
                        ("Pel", op["Pel"]), ("vcell", op["vcell"]), ("ploss", op["ploss"]), ("D", D), ("eta_p", op["eta_p"]), ("L", Lf)):
            out[kk][i] = at(arr)
        out["ok"][i] = True
    return out


def top_speed(P, est, mass, **k):
    V = np.linspace(8, 230, NV)
    t = trim_grid(P, est, mass, V, **k)
    ok = t["ok"]
    ax = np.where(ok, t["ax"], -1e9)
    # the flight envelope: the last speed with positive net acceleration (below it everything is reachable by flying through)
    pos = np.where(ax > 0)[0]
    if len(pos) == 0:
        return 0.0, V, t
    i = pos[-1]
    if i + 1 >= len(V):
        return float(V[-1]), V, t
    a0, a1 = ax[i], ax[i + 1]
    vt = V[i] + (V[i + 1] - V[i]) * (a0 / (a0 - a1)) if a1 > -1e8 else V[i]
    return float(vt), V, t


def run_profile(P, est, mass, vtop, V, t, T0=70.0, hold=10.0, dt=0.05):
    """accelerate from 30 m/s at full throttle to 99 percent of top speed, then hold: time, battery energy, motor temperature,
    peak currents. Interpolates the trim table."""
    mo, pk = motor(P), pack(P)
    ok = t["ok"]
    def f(key, v):
        return np.interp(v, V[ok], t[key][ok])
    v, tt, Tm, E, Imax, Vmin = 30.0, 0.0, T0, 0.0, 0.0, 99.0
    t99 = None
    Tpeak = T0
    while tt < 60 + hold:
        a = f("ax", v) if v < vtop else 0.0
        if t99 is None and v >= 0.99 * vtop:
            t99 = tt
        if t99 is not None and tt - t99 > hold:
            break
        vv = min(v, vtop)
        I, Itot, vc, pl = f("I", vv), f("Itot", vv), f("vcell", vv), f("ploss", vv)
        h = 12 + 3.2 * vv ** 0.8
        Tm += dt * (pl - h * mo["area"] * (Tm - 20.0)) / mo["Cth"]
        E += dt * Itot * f("Pel", vv) / max(Itot, 1e-6)
        Imax = max(Imax, I); Vmin = min(Vmin, vc); Tpeak = max(Tpeak, Tm)
        v = min(v + max(a, 0.0) * dt, vtop)
        tt += dt
    return dict(t99=t99 if t99 is not None else float("nan"), E_Wh=E / 3600, Tmotor=Tpeak, Ipeak=Imax, vcell_min=Vmin)


def hover(P, est, mass):
    """static full-power thrust to weight, and electrical power to hover"""
    op = operate(P, np.array([0.0]), np.array([math.pi / 2]))
    Tw = float(op["T"][0]) / (mass * G0)
    # hover power: find throttle with T = W
    lo, hi = 0.15, 1.0
    for _ in range(26):
        mid = 0.5 * (lo + hi)
        o = operate(P, np.array([0.0]), np.array([math.pi / 2]), throttle=mid)
        lo, hi = (mid, hi) if o["T"][0] < mass * G0 else (lo, mid)
    o = operate(P, np.array([0.0]), np.array([math.pi / 2]), throttle=hi)
    return dict(TW=Tw, P_hover=float(o["Pel"][0] * hi), I_hover=float(o["Itot"][0]))


def pylon_stress(P, est, mass, T_max, sigma=380e6):
    """cantilever pylon, hollow elliptical skin, root bending from the thrust at the pod. thrust is tilted beta from the chord
    line, 3 g dynamic factor on top. Returns peak skin stress (Pa) and first bending frequency (Hz)."""
    lf, lr = est["pyl_len"]
    l = max(lf, lr) * 1e-3
    c, t = est["c_pyl"] * 1e-3, est["t_pyl"] * 1e-3
    tw = G.SKIN_PYL * 1e-3
    a, b = 0.5 * c, 0.5 * t
    I_thin = math.pi * a * b * b * tw            # bending with load through the thickness (flap), thin ring approx
    I_chord = math.pi * b * a * a * tw
    beta = math.radians(P["beta"])
    Tm = T_max / 4.0 * 3.0                       # per motor at max thrust, 3 g dynamic factor
    mom_t = Tm * math.sin(beta) * l              # about chord line (thickness direction)
    mom_c = Tm * math.cos(beta) * l
    # + pod mass inertia at 5 g
    mo = motor(P)
    mom_t += mo["m"] * 5 * G0 * l
    s = mom_t * b / I_thin + mom_c * a / I_chord
    f1 = 0.56 * math.sqrt(55e9 * I_thin / ((mo["m"] + 0.01) * l ** 3)) / (2 * math.pi) * 1.0
    return s, f1


# ------------------------------------------------------------------------------------------------ one nominal evaluation
def evaluate(P, est=None, scale=None):
    est = est or G.estimate(P)
    s = dict(ksc=1.0, kct=1.0, kcp=1.0, Rb=1.0, kcl=1.0, m=1.0, sigma=380e6)
    if scale:
        s.update(scale)
    ms = masses(P, est)
    mass = ms["total"] * s["m"]
    vtop, V, t = top_speed(P, est, mass, ksc=s["ksc"], kct=s["kct"], kcp=s["kcp"], Rb_scale=s["Rb"], kcl=s["kcl"])
    r = dict(mass=mass, masses=ms, vtop=vtop, vtop_kmh=vtop * 3.6)
    if vtop <= 0:
        r.update(ok=False)
        return r
    prof = run_profile(P, est, mass, vtop, V, t)
    hv = hover(P, est, mass)
    iv = np.interp(vtop, V[t["ok"]], t["Mtip"][t["ok"]])
    ik = lambda k: float(np.interp(vtop, V[t["ok"]], t[k][t["ok"]]))
    Tmax = float(operate(P, np.array([0.0]), np.array([math.pi / 2]))["T"][0])
    sig, f1 = pylon_stress(P, est, mass, Tmax, s["sigma"])
    I_esc = float(np.max(t["I"][t["ok"]]))
    psi_top = math.radians(ik("alpha")) + math.radians(P["beta"])
    unl = operate(P, np.array([vtop]), np.array([psi_top]), ksc=s["ksc"], kct=s["kct"], kcp=s["kcp"], Rb_scale=s["Rb"], limit=False)
    Ilim = min(120.0 * P["cap"] / 1000, 4 * P.get("esc_a", 80.0))
    demand_ratio = float(max(unl["Itot"][0] / Ilim, unl["I"][0] / P.get("esc_a", 80.0)))
    ec = pack(P)
    r.update(ok=True, demand_ratio=demand_ratio, Mtip_top=iv, alpha_top=ik("alpha"), eta_p=ik("eta_p"), Pel_top=ik("Pel"), I_top=ik("I"), D_top=ik("D"),
             rpm_top=ik("rpm"), I_motor_peak=I_esc, Itot_peak=float(np.max(t["Itot"][t["ok"]])), C_peak=float(np.max(t["Itot"][t["ok"]])) / (P["cap"] / 1000),
             pylon_stress=sig, pylon_sf=s["sigma"] / sig, pylon_f1=f1, hover=hv, prof=prof,
             fit_ratio=est["V_int_cc"] / (ec["m"] / 2.0 * 1000 / 1000 * 1.0 * 1.0 + 1e-9) / 1000 if False else None)
    # pack volume ~ mass / 2.1 g/cc plus 70 percent margin for avionics and wiring -> need internal volume
    r["pack_cc"] = pack(P)["m"] * 1000 / 2.1 + 120.0
    r["fit_ratio"] = est["V_int_cc"] / r["pack_cc"]
    r["energy_ok"] = (prof["E_Wh"] + hv["P_hover"] * 30 / 3600) / (ec["Wh"] * 0.8)
    return r


# ------------------------------------------------------------------------------------------------ requirements and Monte Carlo
REQ = None
NV = 112


def checks(r, req):
    """margins from one evaluation (>= 1 passes)"""
    keys = ["R%d" % i for i in range(1, 11)]
    if not r.get("ok"):
        return {k: 0.0 for k in keys}
    m = {}
    m["R1"] = r["vtop_kmh"] / req["R1"]["limit"]
    m["R2"] = r["hover"]["TW"] / req["R2"]["limit"]
    m["R3"] = req["R3"]["limit"] / r["prof"]["Tmotor"]
    m["R4"] = 1.10 / max(r["demand_ratio"], 1e-9)
    m["R5"] = req["R5"]["limit"] / r["Mtip_top"]
    m["R6"] = r["pylon_sf"] / req["R6"]["limit"]
    m["R7"] = r["fit_ratio"] / req["R7"]["limit"]
    m["R8"] = req["R8"]["limit"] / r["mass"]
    m["R9"] = req["R9"]["limit"] / max(r["energy_ok"], 1e-9)
    m["R10"] = r["prof"]["vcell_min"] / req["R10"]["limit"]
    return m


def monte_carlo(P, req, n=200, seed=0):
    rng = np.random.default_rng(seed)
    est = G.estimate(P)
    res = []
    for i in range(n):
        sc = dict(ksc=rng.normal(1, 0.15), kct=rng.normal(1, 0.07), kcp=rng.normal(1, 0.07), Rb=rng.normal(1, 0.2),
                  kcl=rng.normal(1, 0.08), m=rng.normal(1, 0.04), sigma=max(rng.normal(380e6, 60e6), 100e6))
        sc["Rb"] = max(sc["Rb"], 0.5)
        r = evaluate(P, est, sc)
        res.append(checks(r, req))
    keys = list(res[0])
    out = {}
    for k in keys:
        v = np.array([x[k] for x in res])
        out[k] = dict(p_pass=float(np.mean(v >= 1.0)), margin_median=float(np.median(v)), margin_p1=float(np.percentile(v, 1)))
    return out
