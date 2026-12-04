"""Licence audit and SBOM from what is installed, offline. For each distribution in the dependency closure of the chosen
extras it reads the declared licence (License field, trove classifiers, SPDX expression), classifies it, applies the
hand-checked overrides in license_policy.json (for the cases where metadata is wrong or misleading), and says whether a
commercial product can ship it as is. 'review' = a person must decide (weak copyleft, binary blobs, unknown)."""
import json
import os
import re
import importlib.metadata as md

POLICY = os.path.join(os.path.dirname(__file__), "license_policy.json")
ALLOW = [r"\bMIT\b", r"BSD", r"Apache", r"\bISC\b", r"\bPSF\b|Python Software Foundation|Python-2", r"\bZlib\b", r"CC0", r"Unlicense", r"HPND|Historical Permission", r"MIT-CMU", r"Public Domain"]
REVIEW = [r"LGPL|Lesser General", r"MPL|Mozilla Public", r"EPL|Eclipse", r"\bUNKNOWN\b"]
BLOCK = [r"\bAGPL|Affero", r"(?<!L)GPL|General Public License(?!.*Lesser)", r"non-?commercial|NonCommercial|CC-BY-NC", r"Proprietary|Commercial License"]


def _name(n):
    return re.sub(r"[-_.]+", "-", n).lower()


def load_policy():
    with open(POLICY) as f:
        return json.load(f)


def declared(dist):
    m = dist.metadata
    parts = []
    for k in ("License-Expression", "License"):
        v = m.get(k)
        if v and len(v) < 300:
            parts.append(v)
    parts += [c.split("::")[-1].strip() for c in (m.get_all("Classifier") or []) if c.startswith("License ::")]
    return "; ".join(dict.fromkeys(parts)) or "UNKNOWN"


def classify(text):
    if any(re.search(p, text, re.I) for p in BLOCK):
        # "GPL" appearing together with an allow-listed licence in a dual/with-exception expression still needs a person
        return "review" if any(re.search(p, text, re.I) for p in ALLOW) else "block"
    if any(re.search(p, text, re.I) for p in REVIEW):
        return "review"
    if any(re.search(p, text, re.I) for p in ALLOW):
        return "ok"
    return "review"


def closure(roots):
    """names of the roots and everything they require (installed only; extras of dependencies are not followed)."""
    seen, todo = {}, [_name(r) for r in roots]
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        try:
            d = md.distribution(n)
        except md.PackageNotFoundError:
            seen[n] = None
            continue
        seen[n] = d
        for req in d.requires or []:
            if "extra ==" in req:
                continue
            todo.append(_name(re.split(r"[ ;<>=!~\[(]", req.strip(), maxsplit=1)[0]))
    return seen


def audit(roots):
    pol = load_policy()["packages"]
    rows = []
    for n, d in sorted(closure(roots).items()):
        if d is None:
            q = pol.get(n)
            rows.append(dict(name=n, version=None, declared="not installed", verdict=q["verdict"] if q else "unknown",
                             note=q["note"] if q else "not installed, so not audited"))
            continue
        dec = declared(d)
        v = classify(dec)
        note = ""
        if n in pol:
            v, note = pol[n]["verdict"], pol[n]["note"]
        rows.append(dict(name=d.metadata["Name"], version=d.version, declared=dec, verdict=v, note=note))
    return rows


def sbom(rows, root_name="phlasma-studio", root_version="0"):
    """CycloneDX 1.5 JSON (components only; hashes of wheels are in the air-gap bundle manifest)."""
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "metadata": {"component": {"type": "application", "name": root_name, "version": root_version}},
            "components": [{"type": "library", "name": r["name"], "version": r["version"], "purl": f"pkg:pypi/{_name(r['name'])}@{r['version']}",
                            "licenses": [{"license": {"name": r["declared"]}}],
                            "properties": [{"name": "phlasma:commercial-verdict", "value": r["verdict"]}] + ([{"name": "phlasma:note", "value": r["note"]}] if r["note"] else [])}
                           for r in rows if r["version"]]}
