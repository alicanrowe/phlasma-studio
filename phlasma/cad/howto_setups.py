"""What a machinist has to know before the first cut of a program verb `howto` made: the stock, where the zero is, which side is up, how it can be held, and the cutters in order. Read from the plan
cam3d_auto wrote and the part's own mesh, never worked out a second time. Also: the round holes no milling cutter gets down, taken out of the part before it is planned, to be drilled.
How to hold it is advice (ours): nothing holds the part in the simulation. Simulation only, nothing built."""
import math

GRIP = 3.0          # mm: the least a vise can hold on to (ours)
WORK = {"rough": "clears the bulk", "finish": "finishes", "drill": "makes the holes", "slot": "cuts slots", "contour": "follows the outline", "pencil": "cleans the corners", "rest": "clears what is left"}


def _mm(v):
    return f"{float(v):.2f}".rstrip("0").rstrip(".")


def stock_for(got, solid, flat):
    """the stock the shopping list and the drawing give (workshop.stock), as cam3d_auto takes it: room at the sides, above and below, mm. A block is taken to the whole mm the list rounds up to"""
    from . import deliver as DL
    if got["shape"] in ("plate", "sheet") and flat == "z":
        t = float(solid.bounding_box().size.Z)
        sold = DL._sold(t, got.get("_material"))
        return {"margin_mm": DL.SPARE, "top_mm": round(max(0.0, sold - t), 4), "bottom_mm": 0.0}
    each = DL.FACING / 2
    return {"margin_mm": each, "top_mm": each, "bottom_mm": each}


def plug(solid, which):
    """(the solid with these holes filled, the ones that were). A hole is filled only when that gives back exactly its own metal, so a hole with a sloped mouth stays,
    and only when a drill can come in to make it"""
    from build123d import Cylinder, Plane, Vector
    from .blank import open_to_drill
    done, part = [], solid
    for h in which:
        if h.get("sunk") or len(h["steps"]) > 1 or not open_to_drill(h, part):
            continue
        add = Plane(origin=Vector(*map(float, h["at"])), z_dir=Vector(*map(float, h["axis"]))) * Cylinder(h["d"] / 2, h["len"])
        now = solid + add
        if len(now.solids()) == 1 and abs(now.volume - solid.volume - add.volume) < 1e-3 * add.volume and (now.bounding_box().size - solid.bounding_box().size).length < 1e-3:
            solid = now.solids()[0]
            done.append(h)
    return solid, done


def drill_lines(which):
    """a step for every size of hole that is drilled by hand"""
    n = {}
    for h in which:
        n.setdefault((round(h["d"], 2), h["through"], round(h["len"], 1)), []).append(h)
    return [f"Drill {len(g)} hole{'s' * (len(g) > 1)} {_mm(d)} mm across, {'right through' if through else f'{_mm(deep)} mm deep'}. The program leaves {'them' if len(g) > 1 else 'it'} out." for (d, through, deep), g in sorted(n.items())]


def describe(plan, stl, names):
    """[{"name", "stock", "zero", "up", "hold", "cutters": [sentence], "move": 4 x 4 from the STEP's frame to the machine's, "block": [x0, y0, z0, x1, y1, z1] in the machine's frame}] of every setup, in order.
    `names`: {tool id: name}"""
    import numpy as np
    import trimesh
    from scipy.spatial.transform import Rotation
    from .cam3d_setups import corners, orient
    V = trimesh.load(stl).vertices
    P = np.eye(3)
    for a, deg in plan.get("rotate") or []:
        P = Rotation.from_euler(a, deg, degrees=True).as_matrix() @ P
    W = V @ P.T
    lo, hi, s = W.min(0), W.max(0), plan["stock"]
    m = s["margin_mm"]
    block = corners((lo[0] - m, lo[1] - m, lo[2] - s["bottom_mm"], hi[0] + m, hi[1] + m, hi[2] + s["top_mm"]))
    out, was = [], None
    for i, q in enumerate(plan["setups"]):
        R = orient(q["up"], float(q.get("spin_deg", 0.0))).R
        p, b = W @ R.T, block @ R.T
        a0, a1, b0, b1 = p.min(0), p.max(0), b.min(0), b.max(0)
        zero = np.array([(a0[0] + a1[0]) / 2, (a0[1] + a1[1]) / 2, a1[2]])
        b0, b1 = b0 - zero, b1 - zero
        size, high = b1 - b0, float(a1[2] - a0[2])
        opposite = was is not None and float(R[2] @ was[2]) < -0.999
        name = "Top side" if i == 0 else "Underside" if opposite and i == 1 else "End" if i == 2 else f"Side {i + 1}"
        mid = [(b0[k] + b1[k]) / 2 for k in (0, 1)]
        where = "the middle of the stock" if max(map(abs, mid)) < 0.06 else f"{_mm(-b0[0])} mm from the left edge of the stock and {_mm(-b0[1])} mm from its front edge"
        top = float(b1[2])
        z = "on its top face" if top < 0.02 else f"{_mm(top)} mm below its top face"
        floor = min([float(q.get("floor_mm", -high)), *([-high] if any(o["op"] == "drill" for o in q["ops"]) and high < 2 else [])])
        grip = floor - float(b0[2])
        across = f"{_mm(size[0])} mm left to right, {_mm(size[1])} mm front to back"
        if was is None:
            up = f"Lay the stock down with {across} and {_mm(size[2])} mm high."
        elif opposite:
            up = f"Turn it over, {'front to back' if R[0] @ was[0] > 0.999 else 'end over end' if R[1] @ was[1] > 0.999 else 'and turn it as in the picture'}, so the underside is up. It now lies {across}."
        else:
            up = f"Stand it up as in the picture. It now lies {across}, {_mm(size[2])} mm high."
        if grip >= GRIP:
            hold = (f"Hold it in a vise by its lowest {_mm(math.floor(grip * 2) / 2)} mm or less. The cutters stop there." if i == 0 else f"Hold it by the sides that are finished, in soft jaws, below the top {_mm(max(0.5, -floor))} mm. The cutters stop there.")
        else:
            deep = f"The cutters go down to {_mm(grip)} mm above the bottom of the stock" if grip > 0.05 else "The cutters go right through"
            hold = f"{deep} and clear the stock all round the part, so no clamp can stay on it. Stick it down with double-sided tape or hold it on a vacuum plate" + (", over a flat board you can cut into." if grip <= 0.05 or any(o["op"] == "drill" for o in q["ops"]) else ".")
        order = {}
        for o in q["ops"]:
            order.setdefault(o["tool"], []).append(WORK.get(o["op"], "cuts"))
        out.append({"name": name, "stock": f"{_mm(size[0])} x {_mm(size[1])} x {_mm(size[2])} mm", "zero": f"{where[:1].upper() + where[1:]}, {z}.", "up": up, "hold": hold,
                    "cutters": [f"{names[t]}, {' and '.join(dict.fromkeys(w))}" for t, w in order.items()],
                    "move": [[round(float(x), 9) for x in (*row, -zero[k])] for k, row in enumerate(R @ P)] + [[0.0, 0.0, 0.0, 1.0]], "block": [round(float(x), 4) for x in (*b0, *b1)]})
        was = R
    return out
