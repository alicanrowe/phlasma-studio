"""Shared helpers for the four defense-relevant robot designs (examples/robots/). mm, degrees, Z up.
Bought parts are drawn at their real envelope and carry a BOM line marked verified=False until a person checks the maker's drawing."""
import numpy as np
from build123d import Box, Cylinder, Pos, Rot, Align, Location

C = (Align.CENTER, Align.CENTER, Align.CENTER)
MIN = (Align.CENTER, Align.CENTER, Align.MIN)


def box(x, y, z, cx=0.0, cy=0.0, cz=0.0):
    return Pos(cx, cy, cz) * Box(x, y, z, align=C)


def cylz(r, h, cx=0.0, cy=0.0, z0=0.0):
    """cylinder along +Z from z0 to z0+h"""
    return Pos(cx, cy, z0) * Cylinder(r, h, align=MIN)


def cylx(r, h, cx=0.0, cy=0.0, cz=0.0):
    """cylinder along X centred on (cx,cy,cz)"""
    return Pos(cx, cy, cz) * (Rot(0, 90, 0) * Cylinder(r, h, align=C))


def cyly(r, h, cx=0.0, cy=0.0, cz=0.0):
    return Pos(cx, cy, cz) * (Rot(90, 0, 0) * Cylinder(r, h, align=C))


def bore(shape, shapes):
    for s in shapes:
        shape = shape - s
    return shape


def bar_x(L, w, t, r_end=None):
    """link bar from x=0 to x=L (hinge centres), width w (Y), thickness t (Z), round ends"""
    b = box(L, w, t, L / 2, 0, 0)
    r = r_end or w / 2
    return b + cylz(r, t, 0, 0, -t / 2) + cylz(r, t, L, 0, -t / 2)


def bom(mpn, vendor, price, **kw):
    return {"mpn": mpn, "vendor": vendor, "price_usd": price, "verified": False, **kw}


DENS = {"aluminium": 2700.0, "steel": 7850.0, "printed": 1250.0, "composite": 1600.0, "rubber": 1100.0}


def part_mass(p):
    """kg: a bought part says its mass in the BOM; everything else is mesh volume x material density."""
    if p.bom.get("mass_kg") is not None:
        return float(p.bom["mass_kg"])
    return abs(float(p.mesh.volume)) * 1e-9 * DENS.get(p.material, 2700.0)


def mass_props(mech, q=None, names=None):
    """(total kg, centre of mass in world mm) at joint values q, optionally only for the parts in names."""
    W = mech.pose(q)
    tot, cm = 0.0, np.zeros(3)
    for n, p in mech.parts.items():
        if names is not None and n not in names:
            continue
        mkg = part_mass(p)
        c = (W[n] @ np.append(p.mesh.center_mass if p.bom.get("mass_kg") is None else p.mesh.bounds.mean(axis=0), 1.0))[:3]
        tot += mkg
        cm += mkg * c
    return tot, cm / max(tot, 1e-9)


def subtree(mech, root):
    """names of root and every part below it in the joint tree"""
    out, todo = {root}, [root]
    while todo:
        c = todo.pop()
        for j in mech.joints.values():
            if j.parent == c and j.child not in out:
                out.add(j.child)
                todo.append(j.child)
    return out
