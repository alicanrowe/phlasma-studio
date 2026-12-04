"""phlasma design verbs: work backwards from the goal. fn(job, out, log, **opts) -> {"outputs","checks","metrics"}."""
import json, os
import numpy as np

from phlasma.core.jobs import BadJob
from . import flatten as fl, seamfit as sf, structure as st, targets, runlog, viz


def _dataset(job, out):
    return job.get("dataset") or os.path.join(os.path.dirname(os.path.abspath(out)), "design_runs.jsonl")


def garment(job, out, log, **opts):
    """With target.auto_panels = [2, 4, 6, ...] the fewest panels that meet the stretch limit are chosen (every
    candidate is logged as a training row). Otherwise one design from target.cuts_deg.
    job: {"target": {"preset": "torso_tube", "cuts_deg": [...]} , "limits": {"seam_mm": 3, "strain": 0.03}}
    Flatten each panel of the target (LSCM, then ARAP), close the seams by Warp gradient, report strain and seam error."""
    tgt = job.get("target", {"preset": "torso_tube"})
    if tgt.get("auto_panels"):
        tried = []
        for n in tgt["auto_panels"]:
            t2 = dict(tgt, cuts_deg=[360.0 * i / n for i in range(n)]); t2.pop("auto_panels")
            r = garment(dict(job, target=t2), os.path.join(out, f"panels_{n}"), log, **opts)
            tried.append(dict(panels=n, **{k: r["metrics"][k] for k in ("strain_p95_after", "seam_err_mm_after")},
                              ok=all(c["pass"] for c in r["checks"].values())))
            if tried[-1]["ok"]:
                break
        best = tried[-1]
        return dict(metrics=dict(tried=tried, chosen_panels=best["panels"]),
                    checks={"found_a_design": {"pass": best["ok"], "panels": best["panels"]}}, outputs=dict(chosen=f"panels_{best['panels']}"))
    if tgt.get("preset") != "torso_tube":
        raise BadJob("only target.preset = torso_tube is built in; panels from a body mesh come from garment.body_mesh")
    cuts = tuple(np.radians(tgt.get("cuts_deg", [90, 270])))
    panels, seams = targets.torso_tube(cuts=cuts, **tgt.get("params", {}))
    lim = dict(seam_mm=3.0, strain=0.03); lim.update(job.get("limits", {}))
    for p in panels:
        p["uv"] = fl.arap(p["V"], p["F"], fl.lscm(p["V"], p["F"]), iters=opts.get("arap_iters", 30))
    L = sf.Layout(panels, seams)
    before_seam = L.seam_length_error(L.uv0)
    before = [fl.distortion(p["V"], p["F"], p["uv"]) for p in panels]
    res = L.optimise(w_seam=job.get("w_seam", 50.0), iters=job.get("iters", 400), device=opts.get("device"))
    uvs = L.per_panel(L.uv)
    after = [fl.distortion(p["V"], p["F"], u) for p, u in zip(panels, uvs)]
    sb = np.concatenate([d["strain"] for d in before]); sa = np.concatenate([d["strain"] for d in after])
    m = dict(panels=len(panels), seam_err_mm_before=float(before_seam.max()), seam_err_mm_after=float(L.seam_length_error(L.uv).max()),
             strain_p95_before=float(np.percentile(sb, 95)), strain_p95_after=float(np.percentile(sa, 95)),
             strain_max_after=float(sa.max()), flipped=int(sum(d["flipped"] for d in after)), **res)
    checks = {"seams_closed": {"pass": m["seam_err_mm_after"] < lim["seam_mm"], "max_mm": round(m["seam_err_mm_after"], 3)},
              "stretch": {"pass": m["strain_p95_after"] < lim["strain"], "p95_pct": round(100 * m["strain_p95_after"], 2),
                          "note": "if this fails the target cannot flatten within the limit: add a seam or dart"},
              "no_flipped_triangles": {"pass": m["flipped"] == 0}}
    os.makedirs(out, exist_ok=True)
    viz.panels_strain(os.path.join(out, "strain_before.png"), panels, [p["uv"] for p in panels])
    viz.panels_strain(os.path.join(out, "strain_after.png"), panels, uvs)
    np.savez_compressed(os.path.join(out, "pattern_uv.npz"), **{p["name"]: u for p, u in zip(panels, uvs)})
    runlog.record(_dataset(job, out), "garment_flatten", dict(target=tgt, limits=lim, w_seam=job.get("w_seam", 50.0)),
                  design=dict(panels=len(panels)), predicted={}, forward=m, passed=all(c["pass"] for c in checks.values()),
                  files=dict(run=out), note="forward = surrogate (strain/seam length), not a cloth drape; drape check still to run")
    log("garment_designed", **{k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()})
    return dict(metrics=m, checks=checks, outputs=dict(before="strain_before.png", after="strain_after.png", uv="pattern_uv.npz"))


def structure(job, out, log, **opts):
    """job: {"material": "6061-T6", "topology": {...kwargs of structure.topology...}, "tube": {...}, "twist": {...}}"""
    m, checks, outs = {}, {}, {}
    mat = job.get("material", "6061-T6")
    if "tube" in job:
        r = st.tube_for_bending(material=mat, **job["tube"]); m["tube"] = r
        checks["tube_found"] = {"pass": r is not None}
    if "twist" in job:
        r = st.twist_open_vs_closed(material=mat, **job["twist"]); m["twist"] = r
        lim = job.get("twist_limit_deg", 0.05)
        checks["open_section_twist"] = {"pass": r["open_deg"] <= lim, "open_deg": round(r["open_deg"], 4),
                                        "closed_deg": round(r["closed_deg"], 4), "limit_deg": lim,
                                        "note": "fails -> use the closed section (ratio %.0fx stiffer)" % r["ratio"]}
    if "topology" in job:
        r = st.topology(material=mat, log=lambda s: log("topology", msg=s), **job["topology"])
        os.makedirs(out, exist_ok=True)
        viz.topology_maps(os.path.join(out, "topology_density.png"), r, "density")
        viz.topology_maps(os.path.join(out, "stress_optimised.png"), r, "vm")
        viz.topology_maps(os.path.join(out, "stress_plate.png"), r, "vm_block")
        np.savez_compressed(os.path.join(out, "topology.npz"), density=r["density"], vm=r["vm"])
        m["topology"] = {k: v for k, v in r.items() if np.isscalar(v) or isinstance(v, tuple)}
        checks["stress_sf"] = {"pass": r["sf_p95"] >= job.get("sf", 2.0), "sf_p95": round(r["sf_p95"], 2)}
        outs.update(density="topology_density.png", stress_optimised="stress_optimised.png", stress_plate="stress_plate.png")
    runlog.record(_dataset(job, out), "structure", {k: v for k, v in job.items() if not k.startswith("_")},
                  design={}, forward=m, passed=all(c["pass"] for c in checks.values()) if checks else None, files=dict(run=out),
                  note="forward = FE/closed-form on the proposed design; physical test still decides")
    return dict(metrics=json.loads(json.dumps(m, default=float)), checks=checks, outputs=outs)


VERBS = {"garment": garment, "structure": structure}


def coat(job, out, log, **opts):
    """Cut a coat from a body mesh, flatten every panel, close the seams by gradient, report seam error and stretch.
    job: {"body": "x.npz", "hem_z": 0.9, "ease": 0.03, "sleeve_len": 0.5, "limits": {...}}"""
    from . import bodypanels as bp
    V, F, J = bp.load(os.path.join(job.get("_dir", "."), job["body"]))
    kw = {k: job[k] for k in ("hem_z", "sleeve_len", "ease", "sleeve_ease", "arm_radius", "armhole_in", "smooth", "torso_cuts_x", "yoke_z", "sleeve_split") if k in job}
    Vs, lab = bp.coat_labels(V, F, J, **kw)
    lab = bp.largest_component(F, lab)
    panels, seam_edges = bp.split(Vs, F, lab)
    pidx = {p["name"]: i for i, p in enumerate(panels)}
    lim = dict(seam_mm=3.0, strain=0.03); lim.update(job.get("limits", {}))
    for p in panels:
        p["uv"] = fl.arap(p["V"] * 1000, p["F"], fl.lscm(p["V"] * 1000, p["F"]), iters=opts.get("arap_iters", 30))
        p["V"] = p["V"] * 1000.0
    seams, group = [], []
    for (a, b), edges in seam_edges.items():
        for u, v in edges:
            seams.append((pidx[a], [panels[pidx[a]]["loc"][u], panels[pidx[a]]["loc"][v]],
                          pidx[b], [panels[pidx[b]]["loc"][u], panels[pidx[b]]["loc"][v]]))
            group.append(f"{a}|{b}")
    L = sf.Layout(panels, seams)
    group = np.array(group)

    def seam_err(uv):
        a = np.linalg.norm(uv[L.S[:, 0]] - uv[L.S[:, 1]], axis=1); b = np.linalg.norm(uv[L.S[:, 2]] - uv[L.S[:, 3]], axis=1)
        return {g: float(abs(a[group == g].sum() - b[group == g].sum())) for g in sorted(set(group))}
    eb = seam_err(L.uv0)
    before = np.concatenate([fl.distortion(p["V"], p["F"], p["uv"])["strain"] for p in panels])
    res = L.optimise(w_seam=job.get("w_seam", 50.0), iters=job.get("iters", 500), device=opts.get("device"))
    ea = seam_err(L.uv)
    uvs = L.per_panel(L.uv)
    dist = [fl.distortion(p["V"], p["F"], u) for p, u in zip(panels, uvs)]
    after = np.concatenate([d["strain"] for d in dist])
    seam_len = {g: float(np.linalg.norm(L.V[L.S[group == g, 0]] - L.V[L.S[group == g, 1]], axis=1).sum()) for g in sorted(set(group))}
    m = dict(panels=len(panels), seam_err_mm_before=max(eb.values()), seam_err_mm_after=max(ea.values()),
             strain_p95_before=float(np.percentile(before, 95)), strain_p95_after=float(np.percentile(after, 95)),
             strain_max_after=float(after.max()), flipped=int(sum(d["flipped"] for d in dist)),
             seams={g: dict(length_mm=round(seam_len[g], 1), err_before_mm=round(eb[g], 2), err_after_mm=round(ea[g], 2)) for g in ea},
             per_panel={p["name"]: dict(strain_p95=round(d["strain_p95"], 4), strain_max=round(d["strain_max"], 4)) for p, d in zip(panels, dist)}, **res)
    checks = {"seams_closed": {"pass": m["seam_err_mm_after"] < lim["seam_mm"], "max_mm": round(m["seam_err_mm_after"], 2)},
              "stretch": {"pass": m["strain_p95_after"] < lim["strain"], "p95_pct": round(100 * m["strain_p95_after"], 2)},
              "no_flipped_triangles": {"pass": m["flipped"] == 0}}
    os.makedirs(out, exist_ok=True)
    viz.panels_strain(os.path.join(out, "strain_after.png"), panels, uvs, vmax=0.09)
    viz.panels_strain(os.path.join(out, "strain_before.png"), panels, [p["uv"] for p in panels], vmax=0.09)
    outlines = {}
    for p, u in zip(panels, uvs):
        loop = max(fl.boundary_loops(p["F"]), key=len)
        outlines[p["name"]] = dict(outline_mm=np.round(u[loop], 2).tolist(), vertex_ids=[int(p["vid"][i]) for i in loop],
                                   centroid_3d_mm=np.round(p["V"].mean(0), 1).tolist())
    with open(os.path.join(out, "coat_panels.json"), "w") as f:
        json.dump(dict(units="mm", note="flat outlines (counter-clockwise, outside of the shell up) with the body-mesh vertex id of every point; "
                       "seams are the mesh edges shared by two panels (see run.json seams).", panels=outlines), f)
    runlog.record(_dataset(job, out), "coat_flatten", dict(body=os.path.basename(job["body"]), **kw, limits=lim),
                  design=dict(panels=len(panels)), forward=m, passed=all(c["pass"] for c in checks.values()),
                  files=dict(run=out), note="surrogate (strain + seam length on flat mesh), not a drape")
    log("coat_designed", **{k: v for k, v in m.items() if not isinstance(v, dict)})
    return dict(metrics=m, checks=checks, outputs=dict(panels="coat_panels.json", before="strain_before.png", after="strain_after.png"))


VERBS["coat"] = coat
