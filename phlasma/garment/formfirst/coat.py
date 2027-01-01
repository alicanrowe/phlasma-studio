"""Panel / Coat: the data every form-first module passes around."""
import json
from dataclasses import dataclass, field
import numpy as np


@dataclass
class Panel:
    """One leather piece. V (n, 3) mm in the coat frame, F (m, 3) with outward normals (right side of the leather out).
    edges: name -> ordered vertex ids along that boundary stretch. uv: flat pattern (n, 2) mm once flattened.
    A crease (lapel roll, collar fold) is inside one Panel: the mesh just turns over, so it flattens as one piece."""
    name: str
    V: np.ndarray
    F: np.ndarray
    edges: dict = field(default_factory=dict)
    uv: np.ndarray = None
    kind: str = "shell"            # shell | trim (sewn on top of a shell panel)
    meta: dict = field(default_factory=dict)

    def edge_length(self, e):
        P = self.V[self.edges[e]]
        return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())


@dataclass
class Coat:
    """panels by name; seams = [(panel_a, edge_a, panel_b, edge_b, kind)]: vertex i of edge a is sewn to vertex i of edge b.
    lines = [{name, kind: stitch|zip|snap|edge, P: (n, 3)}] surface polylines for drawing."""
    panels: dict = field(default_factory=dict)
    seams: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def add(self, p):
        assert p.name not in self.panels, p.name
        self.panels[p.name] = p
        return p

    def sew(self, a, ea, b, eb, kind="plain"):
        na, nb = len(self.panels[a].edges[ea]), len(self.panels[b].edges[eb])
        if na != nb:
            raise ValueError(f"seam {a}.{ea} ({na}) / {b}.{eb} ({nb}): vertex counts differ")
        self.seams.append((a, ea, b, eb, kind))

    def seam_report(self):
        out = []
        for a, ea, b, eb, k in self.seams:
            A, B = self.panels[a], self.panels[b]
            g = np.linalg.norm(A.V[A.edges[ea]] - B.V[B.edges[eb]], axis=1)
            out.append(dict(seam=f"{a}.{ea}|{b}.{eb}", len_a=A.edge_length(ea), len_b=B.edge_length(eb), gap_max=float(g.max())))
        return out

    def save(self, path):
        d = {"_index": np.array(json.dumps(dict(
            panels=[dict(name=p.name, kind=p.kind, edges=list(p.edges), uv=p.uv is not None, meta=p.meta) for p in self.panels.values()],
            seams=self.seams, lines=[dict(name=l["name"], kind=l["kind"]) for l in self.lines], meta=self.meta)))}
        for p in self.panels.values():
            d[f"{p.name}/V"], d[f"{p.name}/F"] = p.V, p.F
            for e, ids in p.edges.items():
                d[f"{p.name}/e/{e}"] = np.asarray(ids)
            if p.uv is not None:
                d[f"{p.name}/uv"] = p.uv
        for i, l in enumerate(self.lines):
            d[f"line/{i}"] = np.asarray(l["P"])
        np.savez_compressed(path, **d)

    @staticmethod
    def load(path):
        z = np.load(path, allow_pickle=False)
        ix = json.loads(str(z["_index"]))
        c = Coat(seams=[tuple(s) for s in ix["seams"]], meta=ix["meta"])
        for q in ix["panels"]:
            n = q["name"]
            c.add(Panel(n, z[f"{n}/V"], z[f"{n}/F"], {e: z[f"{n}/e/{e}"] for e in q["edges"]},
                        z[f"{n}/uv"] if q["uv"] else None, q["kind"], q["meta"]))
        c.lines = [dict(l, P=z[f"line/{i}"]) for i, l in enumerate(ix["lines"])]
        return c
