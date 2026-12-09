#!/usr/bin/env python3
"""Self-run security scan; writes docs/product/SECURITY_SCAN.md. Static analysis (bandit, whole package), dependency audit (pip-audit),
and the registry's auth / garbage-input tests. This is NOT a penetration test or an independent review.
  pip install bandit pip-audit && python tools/security_scan.py"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def main():
    out = ["# Self-run security scan", "", f"Run {time.strftime('%d %b %Y %H:%M %Z')} by `tools/security_scan.py`. Not a penetration test and not an independent review.", ""]
    b = run([sys.executable, "-m", "bandit", "-q", "-r", "phlasma", "-f", "json"])
    data = json.loads(b.stdout or "{}")
    res = data.get("results", [])
    sev = {k: sum(r["issue_severity"] == k for r in res) for k in ("HIGH", "MEDIUM", "LOW")}
    out += ["## Static analysis (bandit, all of `phlasma/`)", "", f"High {sev['HIGH']}, medium {sev['MEDIUM']}, low {sev['LOW']}.", ""]
    for r in [r for r in res if r["issue_severity"] in ("HIGH", "MEDIUM")]:
        out.append(f"- {r['issue_severity']} {r['test_id']} {r['issue_text']} (`{r['filename']}:{r['line_number']}`)")
    if any(r["test_id"] == "B301" for r in res):
        out += ["", "Accepted for now: `phlasma/render/__init__.py` loads `items.pkl`, which the garment module writes. Never render a pickle from an untrusted source; replacing it with a data-only format is open work."]
    a = run([sys.executable, "-m", "pip_audit", "--skip-editable", "-f", "json"])
    try:
        deps = json.loads(a.stdout).get("dependencies", [])
        vul = [(d["name"], d["version"], [v["id"] for v in d["vulns"]]) for d in deps if d.get("vulns")]
    except Exception:  # noqa: BLE001
        deps, vul = [], [("pip-audit failed", "", [a.stderr[-200:]])]
    out += ["", "## Dependencies (pip-audit, installed environment)", "", f"{len(deps)} packages audited; " + ("no known vulnerabilities." if not vul else "vulnerable: " + "; ".join(f"{n} {v} {ids}" for n, v, ids in vul))]
    t = run([sys.executable, "-m", "pytest", "tests/test_assure.py", "-q", "-p", "no:cacheprovider", "-k", "registry or markings or seal or signature"])
    out += ["", "## Registry and seal tests", "", "Covers: token auth, roles, expiry, rotation, revocation, lockout after repeated failures, SSO hook and proxy-secret trust (a broken hook denies), malformed and random request bodies (never a 500, nothing stored), path traversal.", "", "```", t.stdout.strip().splitlines()[-1] if t.stdout.strip() else t.stderr[-200:], "```", "",
            "## Not covered", "", "Independent review, a penetration test, fuzzing of the DXF / STEP / ReqIF parsers, TLS configuration review, denial-of-service testing beyond the per-address and per-user limits."]
    with open(os.path.join(ROOT, "docs", "product", "SECURITY_SCAN.md"), "w") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out[:12]))
    sys.exit(1 if sev["HIGH"] or vul or t.returncode else 0)


if __name__ == "__main__":
    main()
