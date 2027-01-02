"""A multi-part design driven by named parameters: parts built from feature histories (features.py), joints whose origins are expressions of
the parameters and of the built parts' bounding boxes, solved by the mate model. Change a parameter and every part and every joint that
depends on it is rebuilt, so a dimension in one part moves the mate on the next.

job: {"params": {name: value},
      "parts": {name: {"features": <features job>, "material": "aluminium", "mesh": [0.02, 0.1]}},          mesh: flatness in mm and angle step in radians, for a part with many holes
      "joints": [{"name", "kind": "fixed"|"revolute"|"prismatic", "parent", "child", "origin": [x, y, z, (rx, ry, rz)], "axis": [..], "limits": [lo, hi]}],
      "at": {joint: value}, "measure": [{"name", "part", "point": [x, y, z] in the part's frame}]}
A number in "origin", "axis" or "point" may be a string expression of the parameters (+ - * / ** and parentheses) and of bounding-box names
`<part>.xmin|xmax|ymin|ymax|zmin|zmax|cx|cy|cz` (the part's own frame), e.g. "base.zmax - 2".
"""
import ast
import json
import math
import operator
import re

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


class DesignError(Exception):
    pass


# functions allowed in an expression; angles are in degrees
_FUNCS = {"sind": lambda x: math.sin(math.radians(x)), "cosd": lambda x: math.cos(math.radians(x)), "tand": lambda x: math.tan(math.radians(x)),
          "asind": lambda x: math.degrees(math.asin(x)), "atan2d": lambda y, x: math.degrees(math.atan2(y, x)), "sqrt": math.sqrt, "ceil": math.ceil, "abs": abs, "min": min, "max": max, "ceil": math.ceil}


def _eval(expr, names):
    def go(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise DesignError(f"unknown name {n.id!r} in {expr!r}")
            return float(names[n.id])
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            return float(_FUNCS[n.func.id](*[go(a) for a in n.args]))
        raise DesignError(f"not allowed in an expression: {ast.dump(n)[:60]} in {expr!r}")
    return go(ast.parse(str(expr).replace(".", "__dot__") if False else str(expr), mode="eval").body)


def _num(v, names):
    return float(v) if isinstance(v, (int, float)) else _eval(_dotted(v), names)


def _dotted(s):
    # part.zmax -> part__zmax so it parses as a single name
    out, i = "", 0
    s = str(s)
    while i < len(s):
        c = s[i]
        if c == "." and i > 0 and (s[i - 1].isalpha() or s[i - 1] == "_") and i + 1 < len(s) and s[i + 1].isalpha():
            out += "__"
        else:
            out += c
        i += 1
    return out


_LAST = {}          # part -> (what it was built from, the result, its mesh): a search that changes the frame 170 times keeps the one screw


def build_design(job, params=None):
    """-> (Mech, built) where built = {part: features result}. Raises DesignError if a part's history fails."""
    from . import features as FT
    from .mech import Mech, T, _tess
    P = {**job.get("params", {}), **(params or {})}
    for k, v in list(P.items()):          # a string parameter is an expression of the earlier ones (derived dimension) unless a number was passed in for it
        if isinstance(v, str) and not (params and k in params):
            P[k] = _num(v, {**P, "pi": 3.141592653589793})
    m = Mech(job.get("name", "design"))
    names = {**P, "pi": 3.141592653589793}
    built = {}
    for pn, spec in job["parts"].items():
        words = json.dumps(spec["features"], sort_keys=True, default=str)
        key = (words, str(spec.get("mesh")), tuple(sorted((k, repr(v)) for k, v in P.items() if re.search(rf"\b{re.escape(k)}\b", words))))          # every number this part can depend on
        if _LAST.get(pn, (None,))[0] != key:
            res = FT.build(spec["features"], {k: v for k, v in P.items()})
            if not res["ok"]:
                raise DesignError(f"part {pn}: {res['error']}")
            _LAST[pn] = (key, res, _tess(res["solid"], *spec.get("mesh", ())))
            while len(_LAST) > 32:
                _LAST.pop(next(iter(_LAST)))
        _, res, mesh = _LAST[pn]
        res, sh = {**res, "params": dict(P)}, res["solid"]
        built[pn] = res
        bb = sh.bounding_box()
        for k, v in (("xmin", bb.min.X), ("xmax", bb.max.X), ("ymin", bb.min.Y), ("ymax", bb.max.Y), ("zmin", bb.min.Z), ("zmax", bb.max.Z),
                     ("cx", (bb.min.X + bb.max.X) / 2), ("cy", (bb.min.Y + bb.max.Y) / 2), ("cz", (bb.min.Z + bb.max.Z) / 2)):
            names[f"{pn}__{k}"] = v
        m.add(pn, shape=sh, mesh=mesh.copy(), material=spec.get("material", "aluminium"))
    for j in job.get("joints", []):
        o = [_num(v, names) for v in j.get("origin", [0, 0, 0])]
        o += [0.0] * (6 - len(o))
        ax = tuple(_num(v, names) for v in j.get("axis", [0, 0, 1]))
        lim = tuple(_num(v, names) for v in j["limits"]) if j.get("limits") else None
        kind = j["kind"]
        if kind == "fixed":
            m.fixed(j["name"], j["parent"], j["child"], T(*o))
        elif kind == "revolute":
            m.revolute(j["name"], j["parent"], j["child"], T(*o), ax, lim)
        elif kind == "prismatic":
            m.prismatic(j["name"], j["parent"], j["child"], T(*o), ax, lim or (0.0, 1.0))
        else:
            raise DesignError(f"joint {j['name']}: kind {kind!r}")
    m._design_names = names
    return m, built


KEYS = {"name", "params", "parts", "joints", "at", "measure", "set", "tolerance", "allow", "note", "title"}


def clashes(job, params=None):
    """what stops the posed design from being real: a joint past its stops, or two parts in the same place. A press fit is declared with
    job["allow"]: [{"a", "b", "max_mm3"}]. Only the pose in job["at"] is looked at; `travel` moves the joints."""
    m, _ = build_design(job, params)
    for al in job.get("allow", []):
        m.allow(al["a"], al["b"], float(al["max_mm3"]), al.get("why", "declared"), 0.0)
    bad = m.past_stops(job.get("at"))
    if bad:
        return bad
    for a, b, vol, _gap in m.interference(job.get("at"), search=0.01):
        al = m.allowed.get(frozenset((a, b)))
        if vol > max(al["max_mm3"] if al else 0.0, m._tol(a, b)):
            bad.append(f"{a} and {b} are in the same place: {vol:.3g} mm3 of overlap")
    return bad


def travel(job, params=None):
    """(problems, [what was not looked at]): every joint with stated limits is moved through its whole range, one at a time from the pose in job["at"], and no two parts may meet on the way"""
    m, _ = build_design(job, params)
    for al in job.get("allow", []):
        m.allow(al["a"], al["b"], float(al["max_mm3"]), al.get("why", "declared"), 0.0)
    for n, v in job.get("at", {}).items():
        if n in m.joints:
            m.joints[n].home = float(v)
    stated = {j["name"] for j in job.get("joints", []) if j.get("limits") and j["kind"] != "fixed"}
    free = sorted(j["name"] for j in job.get("joints", []) if not j.get("limits") and j["kind"] != "fixed")
    bad, notes = [], [f"joint {n} has no limits, so its travel was not swept" for n in free]
    bad += [f"joint {n}: limits {m.joints[n].limits[0]:g} to {m.joints[n].limits[1]:g} are reversed" for n in sorted(stated) if m.joints[n].limits[0] > m.joints[n].limits[1]]
    if not stated or bad:
        return bad, notes
    sw = m.sweep(only=stated)
    for (a, b), r in sorted(sw["pairs"].items()):
        al = m.allowed.get(frozenset((a, b)))
        if r["max_vol"] > max(al["max_mm3"] if al else 0.0, m._tol(a, b)):
            at = {k: v for k, v in r["at_vol"].items() if k != "run"}
            bad.append(f"{a} and {b} run into each other within the limits of joint {r['at_vol']['run']}: {r['max_vol']:.3g} mm3 at {at}")
    both = m._combined() if len(stated) > 1 else None
    return bad, notes + ([str(sw["not_checked"])] if sw.get("not_checked") else []) + ([both["why"]] if both else [])


def measure(job, params=None):
    """solve the mates at job["at"] and return {measure name: world [x, y, z]} plus the parameter values used"""
    import numpy as np
    from . import mates as MT
    m, built = build_design(job, params)
    q = job.get("at", {})
    W = MT.solved_poses(m, q)
    if W is None:
        raise DesignError("the mate model cannot reach the pose in job['at']")
    out = {}
    names = m._design_names
    for ms in job.get("measure", []):
        p = np.array([_num(v, names) for v in ms["point"]] + [1.0])
        out[ms["name"]] = [float(v) for v in (W[ms["part"]] @ p)[:3]]
    return out
