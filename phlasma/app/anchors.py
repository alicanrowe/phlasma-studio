"""Where each dimension sits on the part: label, value, the two world points it spans, and the input it edits.

A dim: {"id","label","value","unit","a":[x,y,z],"b":[x,y,z],"off":[x,y,z] (push the line this way, mm),"input": input key or null,"pin": job keys written to hold it}"""


def dim(id_, label, value, a, b, off, input_=None, unit="mm", kind="linear", **kw):
    return {"id": id_, "label": label, "value": round(float(value), 3), "unit": unit, "a": [float(x) for x in a], "b": [float(x) for x in b], "off": [float(x) for x in off], "input": input_, "kind": kind, **kw}


def res(label, value, unit=""):
    return {"label": label, "value": value if isinstance(value, str) else round(float(value), 3), "unit": unit}


def clamp(job, s, n, parts):
    a, t, O, T, H, W = (n[k] for k in ("a", "t", "O", "T", "H", "W"))
    d = [dim("opening", "Opening", O, (W, a, t), (W, a + O, t), (18, 0, 0), "opening_mm"), dim("throat", "Throat", T, (a, a + O / 2, t), (a + T, a + O / 2, t), (0, 0, 0), "throat_mm"),
         dim("arm", "Frame width", a, (0, H, t), (a, H, t), (0, 14, 0), None, pin="a_mm"), dim("thickness", "Plate", t, (0, 0, 0), (0, 0, t), (-14, 0, 0), None, pin="t_mm"), dim("screw", "Screw", n["d"], (a + T - n["d"] / 2, H + 20, t / 2), (a + T + n["d"] / 2, H + 20, t / 2), (0, 8, 0), None, kind="diameter")]
    return d, [res("Screw", s["screw"]["name"]), res("Frame mass", s["frame_mass_kg"] * 1000, "g"), res("Force from hand torque", s["screw"]["f_hand_n"], "N")]


def boxdims(parts):
    """overall size of everything drawn: the fallback when a verb has no anchors of its own"""
    import numpy as np
    P = []
    for p in parts:
        M = np.array(p["pose"]).reshape(4, 4)
        lo, hi = np.array(p["bbox"])
        c = np.array([[x, y, z, 1] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        P.append((c @ M.T)[:, :3])
    if not P:
        return []
    P = np.vstack(P)
    lo, hi = P.min(0), P.max(0)
    g = 0.12 * float(max(hi - lo))
    return [dim("x", "Width", hi[0] - lo[0], (lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (0, -g, 0)), dim("y", "Depth", hi[1] - lo[1], (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (g, 0, 0)), dim("z", "Height", hi[2] - lo[2], (lo[0], lo[1], lo[2]), (lo[0], lo[1], hi[2]), (-g, 0, 0))]


VERB = {"clamp": clamp}


def describe(verb, job, summary, names, parts):
    if verb in VERB:
        return VERB[verb](job, summary, names, parts)
    return boxdims(parts), []
