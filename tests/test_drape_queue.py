"""tower/drape_queue.py against a throwaway git checkout and a stand-in phlasma (no cloth, no GPU)."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("drape_queue", os.path.join(HERE, "..", "tower", "drape_queue.py"))
dq = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dq)
ME = "me@example.com"

FAKE = '''import json, os, sys, time
a = sys.argv; job = json.load(open(a[3])); out = a[a.index("--out") + 1]
o = {k: json.loads(v) for k, v in (a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "--set")}
open(out + "/log.jsonl", "w").write(json.dumps({"ev": "sew", "argv": a[1:]}) + "\\n")
time.sleep(job.get("sleep", 0)); mode = job.get("mode", "ok")
if mode == "crash": print("boom: segfault"); os._exit(139)
if mode != "nostate": open(out + "/garment_state.npz", "wb").write(b"x")
run = {"checks": {"stretch": {"pass": mode != "check"}}, "metrics": {"seconds": {"simulate": 1.0}}, "opts": o}
json.dump(run, open(out + "/run.json", "w")); sys.exit({"check": 3, "unsaid": 5}.get(mode, 0))
'''


@pytest.fixture
def box(tmp_path, monkeypatch):
    repo, ph = tmp_path / "repo", tmp_path / "ph" / "phlasma"
    repo.mkdir()
    ph.mkdir(parents=True)
    (ph / "__init__.py").write_text("")
    (ph / "__main__.py").write_text(FAKE)
    monkeypatch.setattr(dq, "probe", lambda a, env: {"warp": "x", "cuda": False, "graph_capture": True, "phlasma_commit": None})
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    class Box:
        out = tmp_path / "out"

        def put(self, files, email=ME):
            for p, c in files.items():
                f = repo / p
                f.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(c, str) and c.startswith("->"):
                    f.symlink_to(c[2:])
                else:
                    f.write_text(c if isinstance(c, str) else json.dumps(c))
            g = ["git", "-C", str(repo), "-c", "user.name=x", "-c", f"user.email={email}", "-c", "commit.gpgsign=false"]
            subprocess.run([*g, "add", "-A"], check=True)
            subprocess.run([*g, "commit", "-qm", "x"], check=True)

        def run(self, *a):
            return dq.main(["--repo", str(repo), "--out-root", str(self.out), "--phlasma", str(tmp_path / "ph"),
                            "--python", sys.executable, "--device", "cpu", "--allowed-email", ME, *a])

        def summary(self, name="b"):
            return json.loads((self.out / name / "summary.json").read_text())
    return Box()


def job(**k):
    return {"patterns": [{"name": "p"}], **k}


def test_variants_run_side_by_side_and_report(box):
    box.put({"queue/drape/b/coat.json": job(sleep=2, sim={"density": 0.95, "thickness_mm": 1.3}), "queue/drape/b/batch.json": {
        "jobs": ["coat.json"], "set": {"h": 0.008, "iters": 32}, "parallel": 3,
        "variants": {"soft": {"bend_G": 0.001}, "stiff": ["bend_G=0.01"], "plain": {}}}})
    assert box.run("--batch", "b") == 0
    s = box.summary()
    assert {k: v["status"] for k, v in s["runs"].items()} == dict.fromkeys(["coat__soft", "coat__stiff", "coat__plain"], "ok")
    assert s["seconds"] < 6  # three 2 s runs in parallel
    assert s["runs"]["coat__stiff"]["iterations"] == (960 + 384) * 32 + 288 * 96
    ran = json.loads((box.out / "b" / "coat__stiff" / "run.json").read_text())["opts"]
    assert ran == {"h": 0.008, "iters": 32, "bend_G": 0.01, "render": False}
    assert (box.out / "b" / "coat__soft" / "garment_state.npz").exists()


def test_failures_are_reported_and_do_not_stop_the_rest(box):
    box.put({f"queue/drape/b/{m}.json": job(mode=m) for m in ("crash", "check", "nostate", "ok")})
    box.put({"queue/drape/b/slow.json": job(sleep=60), "queue/drape/b/batch.json": {
        "jobs": ["crash.json", "check.json", "slow.json", "nostate.json", "ok.json"]}})
    assert box.run("--batch", "b", "--run-timeout", "3") == 1
    r = box.summary()["runs"]
    assert {k: v["status"] for k, v in r.items()} == {"crash": "crashed", "check": "check_failed", "slow": "timeout",
                                                      "nostate": "error", "ok": "ok"}
    assert "boom" in r["crash"]["log_tail"]


def test_a_drape_that_was_not_fully_checked_is_not_a_crash(box):
    box.put({"queue/drape/x/c.json": job(mode="unsaid")})
    assert box.run("--name", "b", "--job", "queue/drape/x/c.json") == 5
    assert box.summary()["runs"]["c"]["status"] == "not_fully_checked"


def test_exit_code_for_failed_checks_only_and_job_flags(box):
    box.put({"queue/drape/x/check.json": job(mode="check")})
    assert box.run("--name", "b", "--job", "queue/drape/x/check.json", "--set", "h=0.01") == 3
    assert box.summary()["runs"]["check"]["options"] == {"h": 0.01}


@pytest.mark.parametrize("files,why", [
    ({"queue/drape/b/batch.json": {"jobs": ["../../../etc/x.json"]}}, "bad path"),
    ({"queue/drape/b/batch.json": {"jobs": ["queue/pending/x.json"]}}, "bad path"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"]}, "queue/drape/b/a.json": "->/etc/hostname"}, "not a plain file"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"]}}, "not committed"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "set": {"from_state": "x.npz"}}}, "allow list"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "set": ["h=$(id)"]}}, "set h"),
    ({"queue/drape/b/batch.json": '{"jobs": ["a.json"], "set": {"h": NaN}}'}, "NaN"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "set": {"iters": True}}}, "iters"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "set": {"h": 1e-5}}}, "h:"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "body": "/etc/x.npz"}}, "body"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"], "variants": {"../x": {}}}, "queue/drape/b/a.json": job()}, "variant name"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"]}, "queue/drape/b/a.json": job(sim={"checkpoint": "/x"})}, "allow list"),
    ({"queue/drape/b/batch.json": {"jobs": ["a.json"]}, "queue/drape/b/a.json": job(_dir="/x")}, "reserved"),
])
def test_refuses(box, capsys, files, why):
    box.put(files)
    assert box.run("--batch", "b") == 2
    assert why in capsys.readouterr().out
    assert not box.out.exists()


def test_refuses_files_touched_by_someone_else(box, capsys):
    box.put({"queue/drape/b/batch.json": {"jobs": ["a.json"]}})
    box.put({"queue/drape/b/a.json": job()}, email="other@example.com")
    assert box.run("--batch", "b") == 2
    assert "allowed address" in capsys.readouterr().out


def test_options_are_ones_drape_reads():
    src = open(os.path.join(HERE, "..", "phlasma", "garment", "drape.py")).read()
    assert not [k for k in dq.OPTIONS if f'"{k}"' not in src and f"{k}=" not in src]


def test_waits_for_gpu_memory(box, monkeypatch):
    box.put({"queue/drape/x/a.json": job()})
    monkeypatch.setattr(dq, "gpu_mb", lambda: (100, 24000))
    assert box.run("--name", "b", "--job", "queue/drape/x/a.json", "--device", "cuda", "--gpu-wait", "1") == 1
    s = box.summary()
    assert "100 MB" in s["error"] and s["runs"]["a"]["status"] == "not_run"
