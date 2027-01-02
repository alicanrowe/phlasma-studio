"""Does an installed PHLASMA open and make a part? Starts `phlasma app`, fetches the page and its files, makes one spring and one loaded bracket, closes it.

  python tools/app_smoke.py      from any folder, with the phlasma that is installed; uses PHLASMA_APP_HOME, never your own runs"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

os.environ.setdefault("PHLASMA_APP_HOME", tempfile.mkdtemp(prefix="phlasma_smoke_"))
NET = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy: it is this machine


def main():
    import phlasma
    from phlasma.app import instance
    print("phlasma", phlasma.__version__, "from", os.path.dirname(phlasma.__file__))
    p = subprocess.Popen([sys.executable, "-P", "-m", "phlasma", "app", "--no-open", "--port", "8790"])
    try:
        w = instance.wait(60, lambda: p.poll() is None)
        assert w, "the window did not start"
        at = instance.address(w).rstrip("/")

        def get(path, body=None):
            r = urllib.request.Request(at + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
            with NET.open(r, timeout=300) as f:
                return f.read()
        assert b"phlasma" in get("/").lower()
        for f in ("/vendor/three.module.js", "/vendor/three.LICENSE", "/fonts/DMSans-var-latin.woff2", "/fonts/DMSans.OFL.txt", "/icon/phlasma.png", "/favicon.ico"):
            assert len(get(f)) > 500, f
        job = {"force_n": 40, "deflection_mm": 15, "max_od_mm": 20}
        rid = json.loads(get("/api/runs", {"verb": "spring", "job": job}))["id"]
        t = time.time()
        assert b"event: done" in get(f"/api/runs/{rid}/events")
        v = json.loads(get(f"/api/runs/{rid}/view"))
        print(v["status"], v["headline"], f"{time.time() - t:.1f} s")
        assert v["status"] == "verified" and v["parts"] and v["checks"], v.get("failure") or v.get("view_error")
        assert get(f"/api/runs/{rid}/files/{v['parts'][0]['glb']}")[:4] == b"glTF"
        assert get(f"/api/runs/{rid}/export.zip")[:2] == b"PK"
        said = json.loads(get("/api/parse", {"text": "an L bracket for a wall, 60 mm deep, that carries 100 N, two M5 holes"}))
        assert said.get("verb") == "make", said
        rid, t = json.loads(get("/api/runs", {"verb": "make", "job": said["job"]}))["id"], time.time()
        assert b"event: done" in get(f"/api/runs/{rid}/events")
        v = json.loads(get(f"/api/runs/{rid}/view"))
        print(v["status"], v["headline"], f"{time.time() - t:.1f} s")
        assert v["status"] == "verified" and len(v["checks"]) > 10, v.get("failure") or v.get("view_error")          # a loaded part: meshed and solved on this machine
        print("unavailable:", json.loads(get("/api/app"))["unavailable"] or "nothing")
        assert instance.stop() and p.wait(20) == 0
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


if __name__ == "__main__":
    main()
