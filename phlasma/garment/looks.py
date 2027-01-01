"""How a kind of garment is drawn when a job does not say: finished edges and stitching, framing, lens and close-ups.
A job's own "sim" settings and command-line options win over these, key by key. Sizes in mm, see dress.dress and drape._closeup."""
_body = {"bead": 5, "height": 0.9, "bound": True, "rows": [6.5]}
_flap = {"bead": 4, "height": 0.9, "rows": [5.5, 9.5]}
_turn = {"bead": 4, "height": 0.7, "rows": [6]}

COAT = {
    "finish": {"stitch": "#24766b", "thread_r": 0.42, "edges": {
        "front_main": _body, "back": _body, "sleeve": _body, "sleeve_under": _body, "pocket": {"bead": 4.5, "height": 1.0, "rows": [6.5, 11]},
        "pocket_patch": _flap, "pocket_flap": _flap, "lapel": _turn, "collar_fall": _turn,
        "epaulette": {"bead": 4, "height": 0.8, "rows": [5.5]}, "pocket_welt": {"bead": 3, "height": 0.6, "rows": [4.5]}}},
    "fit": [0.145, 0.964], "lens": 135,
    "closeups": {
        "collar": {"pieces": ["collar_fall", "collar"], "pad": 0.08},
        "v": {"pieces": ["lapel"], "pad": 0.1},
        "shoulder": {"pieces": ["sleeve_L", "epaulette_L"], "part": [0, 0, 0.66, 0.36], "pad": 0.12},
        "d_panel": {"pieces": ["pocket"], "pad": 0.08},
        "hem": {"pieces": ["front_main", "back"], "part": [0, 0.74, 1, 1], "pad": 0.03}}}
LOOKS = {"coat": COAT, "jacket": COAT}


def look(job, opts):
    """defaults for this job: only leather, and close-ups only on a GPU (on a CPU they cost more than the drape) and of pieces it has"""
    L = dict(LOOKS.get(job.get("kind"), {}))
    if not L or (opts.get("material") or job.get("material") or "leather") != "leather":
        return {}
    have = {q["name"] for q in job["patterns"]} | {q.get("base") for q in job["patterns"]}
    L["closeups"] = {k: c for k, c in L["closeups"].items() if have & set(c["pieces"])} if opts.get("gpu") else {}
    for k, other in (("finish", job.get("finish")), ("fit", opts.get("frame"))):  # said in another way already
        if other:
            L.pop(k)
    return L
