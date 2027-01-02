"""phlasma assure <verb>: seal, verify, report, licenses, doctor, keygen, demo. Same job-in, run-folder-out contract as
every module. All of it runs offline."""
import importlib
import json
import os
import platform
import re
import shutil
import sys

from .. import __version__
from . import licenses as Lic, markings, report as Rep, seal as Sl, tools as Tl, verify as Ver

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


def _path(job, key):
    p = job[key]
    return p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)


def _write(out, name, obj):
    p = os.path.join(out, name)
    with open(p, "w") as f:
        json.dump(obj, f, indent=1, default=float)
    return p


def seal(job, out, log, **opts):
    """job: {"record": evidence_record.json, "prev": optional earlier sealed record, "signer": "name", "key": optional Ed25519 PEM}"""
    rec = Ver.load(_path(job, "record"))
    prev = Ver.load(_path(job, "prev")) if job.get("prev") else None
    pd = (prev or {}).get("seal", {}).get("digest")
    sealed = Sl.seal(rec, prev_digest=pd, signer=job.get("signer"), key_path=_path(job, "key") if job.get("key") else None)
    p = _write(out, "sealed_record.json", sealed)
    return {"outputs": {"sealed_record": p}, "metrics": {"digest": sealed["seal"]["digest"], "signed": bool(sealed["seal"]["signature"]), "prev": pd}}


def verify(job, out, log, **opts):
    """job: {"record": sealed_record.json, "base": dir the inputs are relative to, "prev": optional, "rerun": false, "public_key": optional hex}"""
    rec = Ver.load(_path(job, "record"))
    prev = Ver.load(_path(job, "prev")) if job.get("prev") else None
    base = _path(job, "base") if job.get("base") else os.path.dirname(_path(job, "record"))
    f = Ver.verify(rec, base, prev, job.get("public_key"), bool(job.get("rerun")))
    p = _write(out, "verification.json", f)
    return {"outputs": {"verification": p}, "checks": {"record_accepted": {"pass": Ver.accepted(f), "failed": [x["text"] for x in f if not x["ok"]]}}}


def report(job, out, log, **opts):
    """job: {"record": ..., "base": ..., "verify": true, "image": optional picture, "callouts": optional {requirement id: [u, v]} marks on it}: one HTML page (offline, black on screen, white in print) and a Markdown twin"""
    rec = Ver.load(_path(job, "record"))
    base = _path(job, "base") if job.get("base") else os.path.dirname(_path(job, "record"))
    f = Ver.verify(rec, base, require_sealed=False) if job.get("verify", True) else None
    h, m = os.path.join(out, "report.html"), os.path.join(out, "report.md")
    img = None
    if job.get("image") and os.path.exists(_path(job, "image")):          # a picture of the design for the summary page, embedded so the page stays one file
        import base64
        ip = _path(job, "image")
        img = "data:image/" + ("jpeg" if ip.lower().endswith((".jpg", ".jpeg")) else "png") + ";base64," + base64.b64encode(open(ip, "rb").read()).decode()
    run = os.path.dirname(os.path.dirname(os.path.abspath(base)))          # a generator keeps its record in <run>/verify/work
    with open(h, "w", encoding="utf-8") as fh:
        fh.write(Rep.to_html(rec, f, img, job.get("callouts"), run if os.path.exists(os.path.join(run, "verify", "seal", "sealed_record.json")) else None))
    with open(m, "w", encoding="utf-8") as fh:
        fh.write(Rep.to_markdown(rec, f))
    return {"outputs": {"html": h, "markdown": m}}


def _declared(extras):
    """(core requirement strings, {extra: [requirement strings]}) from the source checkout, else from the installed package"""
    pp = os.path.join(REPO, "pyproject.toml")
    if os.path.exists(pp):
        import tomllib
        with open(pp, "rb") as f:
            p = tomllib.load(f)["project"]
        return list(p["dependencies"]), p.get("optional-dependencies", {})
    import importlib.metadata as md
    core, ex = [], {}
    for r in md.requires("phlasma-studio") or []:
        m = re.search(r"extra == ['\"]([^'\"]+)['\"]", r)
        (ex.setdefault(m.group(1), []) if m else core).append(r.split(";")[0].strip())
    return core, ex


def _roots(extras):
    core, ex = _declared(extras)
    names = core + [d for e in extras for d in ex.get(e, [])]
    return [re.split(r"[ ;<>=!~\[(]", d.strip(), maxsplit=1)[0] for d in names]


def licenses(job, out, log, **opts):
    """job: {"extras": ["cad"]}: licence audit + CycloneDX SBOM of the core install plus those extras. Fails on any 'block'."""
    extras = job.get("extras", [])
    rows = Lic.audit(_roots(extras))
    sb = Lic.sbom(rows, "phlasma-studio", __version__)
    a, b = _write(out, "licenses.json", rows), _write(out, "sbom.cdx.json", sb)
    blocked = [r["name"] for r in rows if r["verdict"] == "block"]
    review = [r["name"] for r in rows if r["verdict"] in ("review", "unknown")]
    return {"outputs": {"licenses": a, "sbom": b}, "metrics": {"packages": len(rows), "review": review, "extras": extras},
            "checks": {"no_blocked_licence": {"pass": not blocked, "blocked": blocked}}}


GROUPS = {"core": ["numpy", "scipy", "shapely", "trimesh", "skfem", "pyamg", "ezdxf", "jsonschema", "PIL", "rtree", "networkx", "mapbox_earcut", "defusedxml"],
          "cad": ["build123d", "manifold3d", "numba", "fast_simplification"], "garment": ["warp", "triangle", "skimage"],
          "render": ["bpy"], "vfx": ["wgpu", "imageio_ffmpeg"], "sign": ["cryptography"]}


def doctor(job, out, log, **opts):
    """what is installed, which parts of the product work on this machine, and whether the machine is offline-clean"""
    res = {}
    for g, mods in GROUPS.items():
        res[g] = {}
        for m in mods:
            try:
                importlib.import_module(m)
                res[g][m] = True
            except Exception as e:  # noqa: BLE001
                res[g][m] = f"missing: {type(e).__name__}"
    core_ok = all(v is True for v in res["core"].values())
    try:
        os.makedirs(out, exist_ok=True)
        test = os.path.join(out, ".w")
        open(test, "w").write("x"); os.remove(test)
        writable = True
    except OSError:
        writable = False
    info = dict(phlasma=__version__, python=sys.version.split()[0], platform=platform.platform(), groups=res, writable_out=writable,
                judge_benchmarks=None)
    if core_ok:
        from ..cad import benchmarks
        b = benchmarks.run()
        info["judge_benchmarks"] = dict(passed=all(x["pass"] for x in b), cases=len(b))
    return {"outputs": {"doctor": _write(out, "doctor.json", info)},
            "checks": {"core_installed": {"pass": core_ok}, "solver_benchmarks": {"pass": bool(info["judge_benchmarks"] and info["judge_benchmarks"]["passed"])}, "out_writable": {"pass": writable}},
            "metrics": {"missing_optional": {g: [m for m, v in d.items() if v is not True] for g, d in res.items() if g != "core"}}}


def keygen(job, out, log, **opts):
    """job: {} -> signing key (PEM, keep private) + public key hex (give to whoever checks the seal). Needs `pip install phlasma-studio[sign]`."""
    pk = os.path.join(out, "seal_key.pem")
    pub = Sl.new_keypair(pk)
    os.chmod(pk, 0o600)
    return {"outputs": {"private_key": pk}, "metrics": {"public_key_hex": pub}}


def demo(job, out, log, **opts):
    """End to end on the bundled demo design (a synthetic bracket, never built): evidence record -> seal -> verify with
    re-run -> report -> a second revision chained to the first. Everything lands in the run folder."""
    from ..cad import verbs as cadv
    from ..core.jobs import run_verb
    src = os.path.join(HERE, "demo")
    if not os.path.isdir(src):
        raise FileNotFoundError("bundled demo files missing from this install")
    work = os.path.join(out, "design")
    shutil.copytree(src, work, dirs_exist_ok=True)
    steps = {}
    r1 = run_verb("cad", "evidence", cadv.VERBS["evidence"], os.path.join(work, "demo_bracket.evidence.job.json"), os.path.join(out, "1_evidence"), echo=False)
    rec = os.path.join(out, "1_evidence", "evidence_record.json")
    s1 = run_verb("assure", "seal", seal, {"record": rec, "signer": "demo", "_dir": out}, os.path.join(out, "2_seal"), echo=False)
    sealed = os.path.join(out, "2_seal", "sealed_record.json")
    v1 = run_verb("assure", "verify", verify, {"record": sealed, "base": work, "rerun": True, "_dir": out}, os.path.join(out, "3_verify"), echo=False)
    rp = run_verb("assure", "report", report, {"record": sealed, "base": work, "_dir": out}, os.path.join(out, "4_report"), echo=False)
    # a tampered copy must be rejected
    t = json.load(open(sealed)); t["requirements"][0]["status"] = "verified_simulated"; t["counts"]["unverified"] -= 1
    tp = _write(os.path.join(out), "tampered_record.json", t)
    v2 = run_verb("assure", "verify", verify, {"record": tp, "base": work, "_dir": out}, os.path.join(out, "5_verify_tampered"), echo=False)
    steps = dict(evidence=r1["status"], seal=s1["status"], verify=v1["status"], report=rp["status"], tampered_copy_rejected=v2["status"] == "check_failed")
    return {"outputs": {"report": os.path.join(out, "4_report", "report.html"), "sealed": sealed},
            "checks": {"pipeline": {"pass": steps["seal"] == "ok" and steps["report"] == "ok" and steps["verify"] == "ok"},
                       "tampering_detected": {"pass": steps["tampered_copy_rejected"]}},
            "metrics": {"steps": steps, "design_status": json.load(open(rec))["status"]}}


def import_requirements(job, out, log, **opts):
    """job: {"csv": requirements.csv | "reqif": requirements.reqif, "design": {"name","revision","date","note"}, "data_class": "public-unclassified"}
    -> evidence job JSON (every row UNVERIFIED unless a CSV row carries an imported number); link drive / plate checks by editing the job afterwards"""
    job = {**job, **opts}
    reqs = Tl.requirements_from_reqif(_path(job, "reqif")) if job.get("reqif") else Tl.requirements_from_csv(_path(job, "csv"))
    ej = {"design": job["design"], "data_class": job.get("data_class", "undeclared"), "requirements": reqs, "inputs": []}
    return {"outputs": {"evidence_job": _write(out, "evidence.job.json", ej)}, "metrics": {"requirements": len(reqs), "unverified": sum(r["verify"]["kind"] == "none" for r in reqs)}}


def diff(job, out, log, **opts):
    """job: {"a": earlier sealed record, "b": later sealed record}: what changed (statuses, margins, inputs, calibration). Fails if b is not chained to a."""
    job = {**job, **opts}
    a, b = Ver.load(_path(job, "a")), Ver.load(_path(job, "b"))
    d = Tl.diff(a, b)
    open(os.path.join(out, "diff.md"), "w").write(Tl.diff_markdown(d))
    return {"outputs": {"diff": _write(out, "diff.json", d), "markdown": os.path.join(out, "diff.md")}, "checks": {"chained": {"pass": d["chained"]}},
            "metrics": {"changed": len(d["requirements"]), "status": d["status"]}}


def verify_bundle(job, out, log, **opts):
    """job: {"dir": offline bundle folder, "public_key": optional hex}: wheel hashes against the manifest and the manifest signature"""
    job = {**job, **opts}
    r = Tl.verify_bundle(job["dir"], job.get("public_key"))
    return {"outputs": {"bundle_check": _write(out, "bundle_check.json", [dict(ok=o, text=t) for o, t in r])}, "checks": {"bundle_ok": {"pass": all(o for o, _ in r), "failed": [t for o, t in r if not o]}}}


def user_add(job, out, log, **opts):
    """job: {"dir": registry folder, "name": "ana", "role": "viewer|engineer|admin"} -> token (shown once, only its hash is stored)"""
    from .service import Store
    job = {**job, **opts}
    tok = Store(job["dir"]).add_user(job["name"], job.get("role", "viewer"), int(job.get("days", 90)))
    return {"outputs": {}, "metrics": {"name": job["name"], "role": job.get("role", "viewer"), "token": tok}}


def user_revoke(job, out, log, **opts):
    """job: {"dir": registry folder, "name": "ana"}: removes the user; their token stops working at once"""
    from .service import Store
    job = {**job, **opts}
    Store(job["dir"]).revoke_user(job["name"])
    return {"outputs": {}, "metrics": {"revoked": job["name"]}}


def serve(job, out, log, **opts):
    """job: {"dir": registry folder, "host": "127.0.0.1", "port": 8443, "cert": pem, "key": pem}. Blocks until stopped."""
    from .service import make_server
    job = {**job, **opts}
    srv, _ = make_server(job["dir"], job.get("host", "127.0.0.1"), int(job.get("port", 8443)), job.get("cert"), job.get("key"), job.get("auth_hook"), job.get("proxy_secret"))
    log("serving", host=job.get("host", "127.0.0.1"), port=srv.server_address[1], tls=bool(job.get("cert")))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return {"outputs": {}, "metrics": {}}


VERBS = {"user_revoke": user_revoke, "import_requirements": import_requirements, "diff": diff, "verify_bundle": verify_bundle, "user_add": user_add, "serve": serve, "seal": seal, "verify": verify, "report": report, "licenses": licenses, "doctor": doctor, "keygen": keygen, "demo": demo}
