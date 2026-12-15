"""Sweep each requirements-to-part generator across a grid of inputs and list every case that returns a part that fails its own record,
or crashes (a loud BadJob is the correct answer for an unreachable requirement and is counted, not listed).
Usage: PYTHONPATH=. python tools/sweep_generators.py [verb ...]   (verbs: screw_jack spring shaft_bearing pressure_vessel clamp stage honing_guide; clamp and stage take 30 s or more a case)"""
import itertools, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from phlasma.cad.generator_contract import GRIDS, SLOW, run_case

def main(verbs):
    bad = []
    for v in verbs:
        base, grid = GRIDS[v]
        if isinstance(base, str):
            base = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), base)))
        n = {"verified": 0, "refused": 0}
        for combo in itertools.product(*grid.values()):
            req = {**base, **dict(zip(grid, combo))}
            kind, detail = run_case(v, req)
            if kind in n:
                n[kind] += 1
            else:
                bad.append((v, req, kind, detail))
        print(f"{v}: {sum(n.values()) + sum(1 for b in bad if b[0] == v)} cases, {n['verified']} verified, {n['refused']} refused loudly, {sum(1 for b in bad if b[0] == v)} bad", flush=True)
    for b in bad:
        print(json.dumps(b))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or [g for g in GRIDS if g not in SLOW]))
