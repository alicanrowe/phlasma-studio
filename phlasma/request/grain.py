"""Solid wood with its grain: one stiffness along it, a much lower one across, and a strength for each way it can break. Simulation only, nothing built.

The wood is taken as transversely isotropic about its grain: how the year rings lie in a board is not known, so every way across counts as the softest and weakest one (matdb.py says where the figures are from).

Strength: Tsai and Hill's criterion, the usual one for a fibrous material with one strong direction,
    (sL / X)^2 - sL sT / X^2 + (sT / Y)^2 + (t / S)^2 = k^2        k = 1 breaks
with sL the stress along the grain, sT the main stress across it, t the shear along it; X is the bending strength where sL pulls (the handbook: a low estimate of the tensile strength of clear wood) and the
crushing strength where it presses; Y the tension or the crushing stress across; S the shear strength along the grain. Both main stresses across are tried and the worse one counts. With a plain pull at an
angle to the grain it lies between Hankinson's formula with n = 1.5 and with n = 2, the range the handbook gives for tension (eq. 5-2; tests/request/test_grain.py).
The result is given as k Y, in MPa: the pull straight across the grain that would use up as much of the wood. So one number, `sy` of the record, is what every stress is held to."""
import numpy as np

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
SIX = ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2))          # the order fem.py keeps a stress in


def turn(axis):
    """rows: the grain and two directions across it"""
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    b = np.cross(a, np.eye(3)[int(np.argmin(np.abs(a)))])
    b /= np.linalg.norm(b)
    return np.array([a, b, np.cross(a, b)])


def stiffness(g, axis):
    """C[a, b, c, d] in MPa: stress_ab = C_abcd strain_cd, in the part's own axes"""
    EL, ET, G, nl, nt = g["EL"], g["ET"], g["GLT"], g["nuLT"], g["nuTT"]
    S = np.zeros((6, 6))
    S[0, 0], S[1, 1], S[2, 2] = 1 / EL, 1 / ET, 1 / ET
    S[0, 1] = S[1, 0] = S[0, 2] = S[2, 0] = -nl / EL
    S[1, 2] = S[2, 1] = -nt / ET
    S[3, 3] = S[5, 5] = 1 / G
    S[4, 4] = 2 * (1 + nt) / ET
    D = np.linalg.inv(S)
    C = np.zeros((3, 3, 3, 3))
    for i, (a, b) in enumerate(SIX):
        for j, (c, d) in enumerate(SIX):
            for p, q in {(a, b), (b, a)}:
                for r, s in {(c, d), (d, c)}:
                    C[p, q, r, s] = D[i, j]
    T = turn(axis)
    return np.einsum("pa,qb,rc,sd,pqrs->abcd", T, T, T, T, C, optimize=True)


def parts(six, axis):
    """(along, main pull across, main push across, shear along) of stresses (6, n)"""
    M = np.zeros((3, 3, np.shape(six)[1]))
    for k, (a, b) in enumerate(SIX):
        M[a, b] = M[b, a] = six[k]
    L = np.einsum("pa,qb,abn->pqn", (T := turn(axis)), T, M, optimize=True)
    mid, half = (L[1, 1] + L[2, 2]) / 2, np.hypot((L[1, 1] - L[2, 2]) / 2, L[1, 2])
    return L[0, 0], mid + half, mid - half, np.hypot(L[0, 1], L[0, 2])


def worth(six, g, axis):
    """the pull across the grain, in MPa, that uses up as much of the wood as each of these stresses (6, n) does"""
    l, p, q, t = parts(np.asarray(six, float), axis)
    X = np.where(l >= 0, g["tension"], g["crush"])
    out = np.zeros(len(l))
    for s in (p, q):
        Y = np.where(s >= 0, g["tension_across"], g["crush_across"])
        out = np.maximum(out, (l / X) ** 2 - l * s / X ** 2 + (s / Y) ** 2 + (t / g["shear"]) ** 2)
    return g["tension_across"] * np.sqrt(np.maximum(out, 0.0))


def at_angle(along, across, axis, way, n=2.0):
    """Hankinson's formula (FPL-GTR-282 eq. 5-2): a strength or stiffness in the direction `way`, from those along and across the grain"""
    c = abs(float(turn(axis)[0] @ (np.asarray(way, float) / np.linalg.norm(way))))
    s = max(0.0, 1 - c * c) ** 0.5
    return along * across / (along * s ** n + across * c ** n)


def mode(six, g, axis):
    """what breaks first under one stress (6,), in plain words"""
    l, p, q, t = (float(x[0]) for x in parts(np.asarray(six, float).reshape(6, 1), axis))
    say = {"it is pulled apart across the grain": max(p, 0) / g["tension_across"], "it is crushed across the grain": max(-q, 0) / g["crush_across"], "it shears along the grain": t / g["shear"],
           "it breaks along its length": max(l, 0) / g["tension"], "it is crushed along the grain": max(-l, 0) / g["crush"]}
    return max(say, key=say.get)
