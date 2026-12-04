#!/usr/bin/env python3
"""Reproducible-build check for PHLASMA's own wheel: copy the tracked files twice, give the copies different file times, build each with
the same SOURCE_DATE_EPOCH (the last commit time), and require byte-identical wheels. Exit 0 only if the SHA-256s match.
Third-party wheels are not rebuilt; the offline bundle pins them by hash instead."""
import hashlib, os, subprocess, sys, tarfile, tempfile, random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def epoch():
    return subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=ROOT, text=True).strip()


def build(tag, ep):
    d = tempfile.mkdtemp(prefix=f"phlasma_repro_{tag}_")
    src, out = os.path.join(d, "src"), os.path.join(d, "out")
    os.makedirs(src); os.makedirs(out)
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for f in filter(None, files):
        if not os.path.exists(os.path.join(ROOT, f)):
            continue
        dst = os.path.join(src, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(os.path.join(ROOT, f), "rb") as a, open(dst, "wb") as b:
            b.write(a.read())
        t = random.randint(1_600_000_000, 1_790_000_000)
        os.utime(dst, (t, t))
    env = dict(os.environ, SOURCE_DATE_EPOCH=ep)
    subprocess.check_call([sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", out, src], env=env)
    whl = [f for f in os.listdir(out) if f.endswith(".whl")][0]
    return whl, hashlib.sha256(open(os.path.join(out, whl), "rb").read()).hexdigest()


def main():
    ep = epoch()
    a, b = build("a", ep), build("b", ep)
    print(a[0], a[1]); print(b[0], b[1])
    if a != b:
        print("NOT reproducible"); sys.exit(1)
    print("reproducible: identical wheels with SOURCE_DATE_EPOCH", ep)


if __name__ == "__main__":
    main()
