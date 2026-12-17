"""Test problems with published optima for optimize2 (tests/test_optimize2.py, tools/bench_optimize2.py). Each problem is a module-level function (picklable for the process pool)
returning {"objectives", "constraints" (g <= 0 feasible)}, plus an entry in PROBLEMS: variables, number of objectives, published optimum and its source.
Every published value is re-checked by evaluating the published optimizer here (tests/test_optimize2.py::test_published_optima_reproduce)."""
import math

import numpy as np

CEC2006 = ("Liang, Runarsson, Mezura-Montes, Clerc, Suganthan, Coello, Deb: Problem definitions and evaluation criteria for the CEC 2006 special session on constrained "
           "real-parameter optimization, tech. report, 18 Sep 2006; definitions and best-known x* cross-checked against SACOBRA's Gproblems.R "
           "(https://rdrr.io/cran/SACOBRA/src/R/Gproblems.R, read 17 Dec 2026) and f* against arXiv:1903.04886 table (read 17 Dec 2026)")


def g06(p):
    x1, x2 = p["x1"], p["x2"]
    return {"objectives": [(x1 - 10) ** 3 + (x2 - 20) ** 3],
            "constraints": [-(x1 - 5) ** 2 - (x2 - 5) ** 2 + 100, (x1 - 6) ** 2 + (x2 - 5) ** 2 - 82.81]}


def g08(p):
    x1, x2 = p["x1"], p["x2"]
    return {"objectives": [-(math.sin(2 * math.pi * x1) ** 3) * math.sin(2 * math.pi * x2) / (x1 ** 3 * (x1 + x2))],
            "constraints": [x1 ** 2 - x2 + 1, 1 - x1 + (x2 - 4) ** 2]}


def g09(p):
    x = [p[f"x{i}"] for i in range(1, 8)]
    f = (x[0] - 10) ** 2 + 5 * (x[1] - 12) ** 2 + x[2] ** 4 + 3 * (x[3] - 11) ** 2 + 10 * x[4] ** 6 + 7 * x[5] ** 2 + x[6] ** 4 - 4 * x[5] * x[6] - 10 * x[5] - 8 * x[6]
    g = [-127 + 2 * x[0] ** 2 + 3 * x[1] ** 4 + x[2] + 4 * x[3] ** 2 + 5 * x[4],
         -282 + 7 * x[0] + 3 * x[1] + 10 * x[2] ** 2 + x[3] - x[4],
         -196 + 23 * x[0] + x[1] ** 2 + 6 * x[5] ** 2 - 8 * x[6],
         4 * x[0] ** 2 + x[1] ** 2 - 3 * x[0] * x[1] + 2 * x[2] ** 2 + 5 * x[5] - 11 * x[6]]
    return {"objectives": [f], "constraints": g}


def pressure_vessel(p):
    """mixed-integer: shell and head thickness are whole multiples of 0.0625 in (I, J), radius R and length L continuous. Constraints scaled to O(1)."""
    ts, th, R, L = 0.0625 * p["I"], 0.0625 * p["J"], p["R"], p["L"]
    f = 0.6224 * ts * R * L + 1.7781 * th * R ** 2 + 3.1661 * ts ** 2 * L + 19.84 * ts ** 2 * R
    g = [(-ts + 0.0193 * R) / 0.0193, (-th + 0.00954 * R) / 0.00954, (-math.pi * R ** 2 * L - 4 / 3 * math.pi * R ** 3 + 1296000) / 1296000, (L - 240) / 240]
    return {"objectives": [f], "constraints": g}


def welded_beam(p):
    """Coello's 7-constraint form, Pc = 4.013 E sqrt(t^2 b^6 / 36) / L^2 (1 - t / (2L) sqrt(E / 4G)): with this Pc the published x* holds Pc = P (active), as it should.
    arXiv:2404.04495 app. A uses sqrt(E G) in place of E (64746 (1 - 0.0282346 t) t b^3), under which the published x* is infeasible: a different problem, not used here."""
    h, l, t, b = p["h"], p["l"], p["t"], p["b"]
    P, L, E, G = 6000.0, 14.0, 30e6, 12e6
    M = P * (L + l / 2)
    R = math.sqrt(l * l / 4 + ((h + t) / 2) ** 2)
    J = 2 * (math.sqrt(2) * h * l * (l * l / 12 + ((h + t) / 2) ** 2))
    t1 = P / (math.sqrt(2) * h * l)
    t2 = M * R / J
    tau = math.sqrt(t1 * t1 + 2 * t1 * t2 * l / (2 * R) + t2 * t2)
    sig = 6 * P * L / (b * t * t)
    dl = 4 * P * L ** 3 / (E * t ** 3 * b)
    Pc = 4.013 * E * math.sqrt(t * t * b ** 6 / 36) / L ** 2 * (1 - t / (2 * L) * math.sqrt(E / (4 * G)))
    f = 1.10471 * h * h * l + 0.04811 * t * b * (14 + l)
    g = [(tau - 13600) / 13600, (sig - 30000) / 30000, h - b, (0.10471 * h * h + 0.04811 * t * b * (14 + l) - 5) / 5, (0.125 - h) / 0.125, (dl - 0.25) / 0.25, (P - Pc) / P]
    return {"objectives": [f], "constraints": g}


def branin(p):
    x1, x2 = p["x1"], p["x2"]
    b, c, t = 5.1 / (4 * math.pi ** 2), 5 / math.pi, 1 / (8 * math.pi)
    return {"objectives": [(x2 - b * x1 * x1 + c * x1 - 6) ** 2 + 10 * (1 - t) * math.cos(x1) + 10]}


H6A = np.array([[10, 3, 17, 3.5, 1.7, 8], [0.05, 10, 17, 0.1, 8, 14], [3, 3.5, 1.7, 10, 17, 8], [17, 8, 0.05, 10, 0.1, 14]], float)
H6P = 1e-4 * np.array([[1312, 1696, 5569, 124, 8283, 5886], [2329, 4135, 8307, 3736, 1004, 9991], [2348, 1451, 3522, 2883, 3047, 6650], [4047, 8828, 8732, 5743, 1091, 381]], float)
H6AL = np.array([1.0, 1.2, 3.0, 3.2])


def hartmann6(p):
    x = np.array([p[f"x{i}"] for i in range(1, 7)])
    return {"objectives": [float(-np.sum(H6AL * np.exp(-np.sum(H6A * (x - H6P) ** 2, axis=1))))]}


def zdt1(p):
    x = np.array([p[f"x{i}"] for i in range(1, 31)])
    g = 1 + 9 * x[1:].mean()
    return {"objectives": [float(x[0]), float(g * (1 - math.sqrt(x[0] / g)))]}


def bnh(p):
    x1, x2 = p["x1"], p["x2"]
    return {"objectives": [4 * x1 * x1 + 4 * x2 * x2, (x1 - 5) ** 2 + (x2 - 5) ** 2],
            "constraints": [(x1 - 5) ** 2 + x2 * x2 - 25, 7.7 - (x1 - 8) ** 2 - (x2 + 3) ** 2]}


def bnh_true_front(n=20001):
    """the analytic BNH Pareto set (Binh and Korn 1997; Deb, Multi-objective optimization using EAs, 2001): x1 = x2 in [0, 3], then x2 = 3, x1 in [3, 5]"""
    a = np.linspace(0, 3, n)
    b = np.linspace(3, 5, n)
    X = np.r_[np.c_[a, a], np.c_[b, np.full(n, 3.0)]]
    F = np.c_[4 * X[:, 0] ** 2 + 4 * X[:, 1] ** 2, (X[:, 0] - 5) ** 2 + (X[:, 1] - 5) ** 2]
    ok = ((X[:, 0] - 5) ** 2 + X[:, 1] ** 2 <= 25) & ((X[:, 0] - 8) ** 2 + (X[:, 1] + 3) ** 2 >= 7.7)
    return F[ok]


def _box(names, lo, hi):
    return [{"name": n, "type": "float", "low": a, "high": b} for n, a, b in zip(names, lo, hi)]


PROBLEMS = {
    "g06": {"fn": g06, "vars": _box(["x1", "x2"], [13, 0], [100, 100]), "f_star": -6961.81387558015, "x_star": {"x1": 14.095, "x2": 0.8429607892154795},
            "source": CEC2006},
    "g08": {"fn": g08, "vars": _box(["x1", "x2"], [0, 0], [10, 10]), "f_star": -0.0958250414180359, "x_star": {"x1": 1.2279713, "x2": 4.2453733}, "source": CEC2006},
    "g09": {"fn": g09, "vars": _box([f"x{i}" for i in range(1, 8)], [-10] * 7, [10] * 7), "f_star": 680.630057374402,
            "x_star": dict(zip([f"x{i}" for i in range(1, 8)], [2.33049949323300210, 1.95137239646596039, -0.47754041766198602, 4.36572612852776931, -0.62448707583702823,
                                                                  1.03813092302119347, 1.59422663221959926])), "source": CEC2006},
    "pressure_vessel": {"fn": pressure_vessel, "vars": [{"name": "I", "type": "int", "low": 1, "high": 99}, {"name": "J", "type": "int", "low": 1, "high": 99},
                                                        {"name": "R", "type": "float", "low": 10, "high": 200}, {"name": "L", "type": "float", "low": 10, "high": 200}],
                        "f_star": 6059.714335048436, "x_star": {"I": 13, "J": 7, "R": 42.09844559585492, "L": 176.6365958424394},
                        "source": "Yang, Huyck, Karamanoglu, Khan: True global optimality of the pressure vessel design problem, IJBIC 5(6) 2013, arXiv:1403.7793 (30 Mar 2014), proof of f* = 6059.714335048436"},
    "welded_beam": {"fn": welded_beam, "vars": _box(["h", "l", "t", "b"], [0.1, 0.1, 0.1, 0.1], [2, 10, 10, 2]), "f_star": 1.724852,
                    "x_star": {"h": 0.205730, "l": 3.470489, "t": 9.036624, "b": 0.205730},
                    "source": "Coello 2000 formulation; best known 1.724852 as reported by Cagnina, Esquivel and Coello, Informatica 32(3) 2008 (cited via arXiv:1804.05429, Apr 2018); the published x* is feasible to 1e-4 here (Pc active)"},
    "branin": {"fn": branin, "vars": _box(["x1", "x2"], [-5, 0], [10, 15]), "f_star": 0.397887, "x_star": {"x1": math.pi, "x2": 2.275},
               "source": "Surjanovic and Bingham, Virtual Library of Simulation Experiments (sfu.ca/~ssurjano/branin.html); constants and f* as in BoTorch test_functions/synthetic.py (commit d9b087f, read 17 Dec 2026)"},
    "hartmann6": {"fn": hartmann6, "vars": _box([f"x{i}" for i in range(1, 7)], [0] * 6, [1] * 6), "f_star": -3.32237,
                  "x_star": dict(zip([f"x{i}" for i in range(1, 7)], [0.20169, 0.150011, 0.476874, 0.275332, 0.311652, 0.6573])),
                  "source": "Surjanovic and Bingham VLSE (sfu.ca/~ssurjano/hart6.html); A, P, alpha and f* as in BoTorch test_functions/synthetic.py (commit d9b087f, read 17 Dec 2026)"},
    "zdt1": {"fn": zdt1, "vars": _box([f"x{i}" for i in range(1, 31)], [0] * 30, [1] * 30), "n_obj": 2, "ref": [11.0, 11.0], "hv_star": 120 + 2 / 3,
             "source": "Zitzler, Deb, Thiele, Evol. Comput. 8(2) 2000; reference point (11, 11) and true hypervolume 120 + 2/3 as in BoTorch test_functions/multi_objective.py (commit d9b087f)"},
    "bnh": {"fn": bnh, "vars": _box(["x1", "x2"], [0, 0], [5, 3]), "n_obj": 2, "ref": [140.0, 50.0],
            "source": "Binh and Korn 1997, as in BoTorch multi_objective.BNH (commit d9b087f); true hypervolume computed here from the analytic Pareto set (Deb 2001)"},
}


class SpringJudge:
    """the spring generator's own checks (phlasma/cad/spring.py) as an optimize2 problem: wire diameter categorical over spring.WIRES, spring index C = 4 + 0.5 i (i = 0..16, the
    generator's grid) as an integer, wire volume minimised. Constraints are the generator's rows as margins: OD and ID limits, the rate at both ends of the modulus band, the
    solid-height shear factor and absolute stability (surge and fatigue when the requirements ask for them)."""

    def __init__(self, req):
        self.req = dict(req)

    def variables(self):
        from . import spring as SP
        return [{"name": "wire_mm", "type": "cat", "choices": list(SP.WIRES)}, {"name": "index_step", "type": "int", "low": 0, "high": 16}]

    def __call__(self, p):
        from . import spring as SP
        req = self.req
        F, y, od = float(req["force_n"]), float(req["deflection_mm"]), float(req["max_od_mm"])
        min_id = float(req.get("min_id_mm", 0))
        clash, nf, tol = float(req.get("clash", 0.15)), float(req.get("solid_factor", 1.2)), float(req.get("rate_tolerance", 0.10))
        g_lo, g_hi = (float(req["g_gpa"]),) * 2 if "g_gpa" in req else SP.G_BAND
        G = 0.5 * (g_lo + g_hi) * 1000.0
        alpha = SP.ALPHA[req.get("end_support", "flat_flat")]
        d, C = float(p["wire_mm"]), 4 + 0.5 * int(p["index_step"])
        c = SP.design(F, y, d, C, G, clash)
        hi, lo = g_hi / (G / 1000.0), g_lo / (G / 1000.0)
        g = {"outside diameter": (c["D"] + d - od) / od, "inside diameter": (min_id - (c["D"] - d)) / max(min_id, 1.0),
             "rate, soft end": ((1 - tol) - lo * c["k"] * y / F) / (1 - tol), "rate, stiff end": (hi * c["k"] * y / F - (1 + tol)) / (1 + tol),
             "shear at solid": (nf - 0.45 * SP.sut(d) / (hi * c["tau_solid"])) / nf, "stability": (c["L0"] - 2.63 * c["D"] / alpha) / (2.63 * c["D"] / alpha)}
        forcing = float(req.get("forcing_hz", 0.0))
        if forcing > 0:
            need = float(req.get("surge_factor", 15.0)) * forcing
            g["surge"] = (need - SP.surge_hz(c, lo)) / need
        if float(req.get("cycles", 0)) >= 1e7:
            g["fatigue"] = (1.5 - SP.fatigue_n(c, F, float(req.get("min_force_n", 0.0)), hi)) / 1.5
        return {"objectives": [c["volume"]], "constraints": g}
