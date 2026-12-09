#!/usr/bin/env python3
"""Cross-platform check of the offline bundle: build it, install it into an empty venv with --no-index --require-hashes,
then run doctor, demo and the licence audit with that venv's Python. Exit code 0 only if all of it works.
  python tools/test_bundle.py [--work DIR]"""
import argparse, json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd, **kw):
    print("+", " ".join(map(str, cmd)), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=None)
    a = ap.parse_args()
    work = a.work or tempfile.mkdtemp(prefix="phlasma_bundle_")
    bundle, venv = os.path.join(work, "bundle"), os.path.join(work, "venv")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    run([sys.executable, os.path.join(ROOT, "tools", "airgap_bundle.py"), "--out", bundle])
    run([sys.executable, "-m", "venv", venv])
    py = os.path.join(venv, "Scripts" if os.name == "nt" else "bin", "python")
    run([py, "-m", "pip", "install", "--no-index", "--find-links", os.path.join(bundle, "wheelhouse"), "--require-hashes", "-r", os.path.join(bundle, "requirements.lock")])
    neutral = os.path.join(work, "run")  # not the repo, so the installed package is what gets tested
    os.makedirs(neutral)
    for verb in ("doctor", "demo", "licenses"):
        r = run([py, "-m", "phlasma", "assure", verb, "--out", os.path.join(neutral, verb), "--json"], cwd=neutral, stdout=subprocess.PIPE, text=True)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        print(verb, res["status"])
        if res["status"] != "ok":
            print(json.dumps(res, indent=1)[:2000])
            sys.exit(1)
    print("bundle install OK on", sys.platform)


if __name__ == "__main__":
    main()
