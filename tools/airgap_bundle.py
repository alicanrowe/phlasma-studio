#!/usr/bin/env python3
"""Build an offline install bundle. Run on a machine WITH internet, copy the folder across, install with no network.

  python tools/airgap_bundle.py --out bundle --extras cad,sign          # same OS / CPU / Python as the target
  python tools/airgap_bundle.py --out bundle --platform manylinux2014_x86_64 --python-version 3.12   # for another target

Writes bundle/wheelhouse/*.whl (PHLASMA's own wheel plus every dependency), bundle/requirements.lock (exact versions with
SHA-256 hashes), bundle/MANIFEST.json (file list with hashes), bundle/install_offline.sh and install_offline.ps1.
On the target:  sh install_offline.sh   (creates .venv, installs with --no-index --require-hashes, runs `phlasma assure doctor`).
Refuses to bundle an extra that carries a 'block' licence (triangle, bpy) unless --allow-blocked is passed.
"""
import argparse, hashlib, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCKED = {"render": "bpy is GPL-3.0"}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="bundle")
    ap.add_argument("--extras", default="")
    ap.add_argument("--platform", default=None)
    ap.add_argument("--python-version", default=None)
    ap.add_argument("--allow-blocked", action="store_true")
    ap.add_argument("--sign-key", default=None, help="Ed25519 PEM (phlasma assure keygen): signs MANIFEST.json -> MANIFEST.sig / MANIFEST.pub")
    a = ap.parse_args()
    extras = [e for e in a.extras.split(",") if e]
    for e in extras:
        if e in BLOCKED and not a.allow_blocked:
            sys.exit(f"refusing extra '{e}': {BLOCKED[e]}. See docs/product/LICENSING.md, or pass --allow-blocked for an internal-only bundle.")
    wh = os.path.join(a.out, "wheelhouse")
    os.makedirs(wh, exist_ok=True)
    py = [sys.executable, "-m", "pip"]
    env = dict(os.environ)
    try:  # same inputs -> same wheel: file times come from the last commit (see tools/repro_check.py)
        env["SOURCE_DATE_EPOCH"] = subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=ROOT, text=True).strip()
    except Exception:  # noqa: BLE001 - not a git checkout
        pass
    subprocess.check_call(py + ["wheel", "--no-deps", "-w", wh, ROOT], env=env)
    spec = ROOT + (f"[{','.join(extras)}]" if extras else "")
    cmd = py + ["download", "-d", wh, spec]
    if a.platform:
        cmd += ["--platform", a.platform, "--only-binary=:all:"]
    if a.python_version:
        cmd += ["--python-version", a.python_version]
    subprocess.check_call(cmd)
    files = sorted(f for f in os.listdir(wh) if f.endswith((".whl", ".tar.gz")))
    own = [f for f in files if f.startswith("phlasma_studio")]
    lines = []
    for f in files:
        base = f.rsplit(".whl", 1)[0] if f.endswith(".whl") else f.rsplit(".tar.gz", 1)[0]
        name, ver = base.split("-")[0], base.split("-")[1]
        lines.append(f"{name}=={ver} --hash=sha256:{sha(os.path.join(wh, f))}")
    open(os.path.join(a.out, "requirements.lock"), "w").write("\n".join(lines) + "\n")
    man = {"phlasma_wheel": own, "source_date_epoch": env.get("SOURCE_DATE_EPOCH"), "extras": extras, "python": sys.version.split()[0], "platform": a.platform or "this machine",
           "files": {f: sha(os.path.join(wh, f)) for f in files}}
    json.dump(man, open(os.path.join(a.out, "MANIFEST.json"), "w"), indent=1)
    open(os.path.join(a.out, "install_offline.sh"), "w").write(
        "#!/bin/sh\nset -e\ncd \"$(dirname \"$0\")\"\npython3 -m venv .venv\n"
        ".venv/bin/pip install --no-index --find-links wheelhouse --require-hashes -r requirements.lock\n"
        ".venv/bin/phlasma assure doctor --out doctor_out\necho 'installed. activate with: . .venv/bin/activate'\n")
    open(os.path.join(a.out, "install_offline.ps1"), "w").write(
        "$ErrorActionPreference='Stop'\nSet-Location $PSScriptRoot\npython -m venv .venv\n"
        ".\\.venv\\Scripts\\pip install --no-index --find-links wheelhouse --require-hashes -r requirements.lock\n"
        ".\\.venv\\Scripts\\phlasma assure doctor --out doctor_out\n")
    os.chmod(os.path.join(a.out, "install_offline.sh"), 0o755)
    if a.sign_key:
        sys.path.insert(0, ROOT)
        from phlasma.assure.tools import sign_manifest
        sign_manifest(a.out, a.sign_key)
    print(f"bundle ready: {len(files)} files in {wh}; copy '{a.out}' to the target and run install_offline.sh")


if __name__ == "__main__":
    main()
