"""Requirements import, revision diff, signed-bundle check."""
import csv
import hashlib
import json
import os

NUM = ("value", "limit")


def requirements_from_csv(path):
    """CSV columns: id, text, source (optional), kind (none|imported, optional), value, limit, op (<= or >=), unit, from.
    A row with no kind is an honest 'none': the requirement is listed and shows as UNVERIFIED until a check is linked."""
    reqs, seen = [], set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("id") or not row.get("text"):
                raise ValueError(f"{path} line {i}: id and text are required")
            if row["id"] in seen:
                raise ValueError(f"{path} line {i}: duplicate id {row['id']}")
            seen.add(row["id"])
            kind = row.get("kind") or "none"
            if kind == "imported":
                miss = [k for k in ("value", "limit", "op", "from") if not row.get(k)]
                if miss or row["op"] not in ("<=", ">="):
                    raise ValueError(f"{path} line {i}: imported needs value, limit, op (<= or >=) and from")
                v = dict(kind="imported", value=float(row["value"]), limit=float(row["limit"]), op=row["op"], unit=row.get("unit", ""), **{"from": row["from"]})
            elif kind == "none":
                v = dict(kind="none", why=row.get("why") or "no check linked yet")
            else:
                raise ValueError(f"{path} line {i}: kind '{kind}' not supported in CSV (use none or imported; drive and plate checks go in the job file)")
            reqs.append(dict(id=row["id"], text=row["text"], source=row.get("source") or None, verify=v))
    return reqs


def diff(a, b):
    """what changed between two sealed records of the same design"""
    ra = {r["id"]: r for r in a["requirements"]}
    rb = {r["id"]: r for r in b["requirements"]}
    changes = []
    for i in sorted(set(ra) | set(rb)):
        x, y = ra.get(i), rb.get(i)
        if x is None:
            changes.append(dict(id=i, change="added", status=y["status"]))
        elif y is None:
            changes.append(dict(id=i, change="removed", was=x["status"]))
        else:
            row = {}
            if x["status"] != y["status"]:
                row["status"] = [x["status"], y["status"]]
            for k in ("p_pass", "margin_median", "margin_p1", "margin"):
                u, v = (x.get("safety") or {}).get(k), (y.get("safety") or {}).get(k)
                if u is not None and v is not None and abs(u - v) > 1e-9:
                    row[k] = [round(u, 4), round(v, 4)]
            if x["text"] != y["text"]:
                row["text"] = "reworded"
            if row:
                changes.append(dict(id=i, change="changed", **row))
    ia, ib = a["traceability"]["input_sha256"], b["traceability"]["input_sha256"]
    ca, cb = a["calibration"]["still_assumed"], b["calibration"]["still_assumed"]
    return dict(
        from_digest=a["seal"]["digest"], to_digest=b["seal"]["digest"],
        chained=b["seal"].get("prev_digest") == a["seal"]["digest"],
        status=[a["status"], b["status"]], counts=[a["counts"], b["counts"]], requirements=changes,
        inputs=dict(added=sorted(set(ib) - set(ia)), removed=sorted(set(ia) - set(ib)), changed=sorted(k for k in set(ia) & set(ib) if ia[k] != ib[k])),
        newly_measured=sorted(set(ca) - set(cb)), newly_assumed=sorted(set(cb) - set(ca)))


def diff_markdown(d):
    L = [f"# Revision diff", "", f"`{d['from_digest'][:12]}` -> `{d['to_digest'][:12]}`  (chained: {d['chained']})", f"Status {d['status'][0]} -> {d['status'][1]}", ""]
    L += [f"- {c['id']}: " + ", ".join(f"{k} {v}" for k, v in c.items() if k not in ("id",)) for c in d["requirements"]] or ["- no requirement changed"]
    for k in ("added", "removed", "changed"):
        if d["inputs"][k]:
            L.append(f"- inputs {k}: {', '.join(d['inputs'][k])}")
    if d["newly_measured"]:
        L.append(f"- now measured: {', '.join(d['newly_measured'])}")
    if d["newly_assumed"]:
        L.append(f"- now assumed: {', '.join(d['newly_assumed'])}")
    return "\n".join(L) + "\n"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def sign_manifest(bundle_dir, key_path):
    """writes MANIFEST.sig (Ed25519 over the SHA-256 of MANIFEST.json) and MANIFEST.pub (hex)"""
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(open(key_path, "rb").read(), password=None)
    d = bytes.fromhex(sha(os.path.join(bundle_dir, "MANIFEST.json")))
    open(os.path.join(bundle_dir, "MANIFEST.sig"), "w").write(key.sign(d).hex())
    open(os.path.join(bundle_dir, "MANIFEST.pub"), "w").write(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())


def verify_bundle(bundle_dir, expected_public_key=None):
    """-> [(ok, text)]: every wheel hashes as the manifest says, nothing extra, and (if signed) the signature is valid and from the expected key"""
    out = []
    man = json.load(open(os.path.join(bundle_dir, "MANIFEST.json")))
    wh = os.path.join(bundle_dir, "wheelhouse")
    have = set(os.listdir(wh))
    bad = [f for f, h in man["files"].items() if f not in have or sha(os.path.join(wh, f)) != h]
    out.append((not bad, f"all {len(man['files'])} files hash as the manifest says" + (f" (bad: {bad[:3]})" if bad else "")))
    extra = sorted(have - set(man["files"]))
    out.append((not extra, "no files in the wheelhouse that the manifest does not list" + (f" (extra: {extra[:3]})" if extra else "")))
    sp, pp = os.path.join(bundle_dir, "MANIFEST.sig"), os.path.join(bundle_dir, "MANIFEST.pub")
    if os.path.exists(sp):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            pub = open(pp).read().strip()
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(bytes.fromhex(open(sp).read().strip()), bytes.fromhex(sha(os.path.join(bundle_dir, "MANIFEST.json"))))
            ok = True
        except Exception:  # noqa: BLE001
            ok, pub = False, None
        out.append((ok, "manifest signature is valid"))
        if expected_public_key:
            out.append((pub == expected_public_key, "signed by the expected key"))
    elif expected_public_key:
        out.append((False, "a signature was expected and the bundle has none"))
    return out


MAX_REQIF = 20 * 1024 * 1024


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def requirements_from_reqif(path):
    """Read requirements from an OMG ReqIF file (the exchange format of DOORS, Polarion, Jama, Codebeamer...). Text comes from ReqIF.Text / Description / Text (prefixed by Title/Name when both exist), the id from ReqIF.ForeignID / ID / Identifier (else the object IDENTIFIER); objects with neither a body nor an ID attribute are treated as headings and skipped when the file has requirements, the source from the
    file name and IDENTIFIER. Order follows the SPECIFICATIONS hierarchy when there is one. Every requirement comes in as UNVERIFIED.
    Refuses files with a DOCTYPE or entities (entity-expansion attacks), and files over 20 MB."""
    from defusedxml import ElementTree as ET
    raw = open(path, "rb").read(MAX_REQIF + 1)
    if len(raw) > MAX_REQIF:
        raise ValueError("ReqIF file is over 20 MB")
    head = raw.lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ValueError("ReqIF file contains a DOCTYPE or entity declaration; refused")
    root = ET.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    defs = {}
    for el in root.iter():
        if _local(el.tag).startswith("ATTRIBUTE-DEFINITION-"):
            defs[el.get("IDENTIFIER")] = el.get("LONG-NAME") or el.get("IDENTIFIER")
    objs = {}
    for so in root.iter():
        if _local(so.tag) != "SPEC-OBJECT":
            continue
        vals = []
        for v in so.iter():
            if _local(v.tag).startswith("ATTRIBUTE-VALUE-") and _local(v.tag) in ("ATTRIBUTE-VALUE-STRING", "ATTRIBUTE-VALUE-XHTML"):
                ref = next((r.text for r in v.iter() if _local(r.tag).startswith("ATTRIBUTE-DEFINITION-") and _local(r.tag).endswith("-REF")), None)
                if _local(v.tag) == "ATTRIBUTE-VALUE-STRING":
                    text = v.get("THE-VALUE") or ""
                else:
                    text = " ".join(" ".join("".join(t.itertext()) for t in v.iter() if _local(t.tag) == "THE-VALUE").split())
                vals.append((defs.get(ref, ref), text.strip()))
        by = {}
        for name, text in vals:
            by.setdefault(name, text)
        low = {str(k).lower(): v for k, v in by.items()}
        pick = lambda names: next((low[n] for n in names if low.get(n)), "")
        body = pick(("reqif.text", "description", "text", "object text", "requirement", "requirement text", "reqif.description"))
        title = pick(("title", "name", "reqif.chaptername", "object heading", "heading", "summary"))
        text = (f"{title}: {body}" if title and body and title not in body else body)
        explicit = pick(("reqif.foreignid", "id", "identifier", "key", "object identifier", "reqif.chapternumber"))
        objs[so.get("IDENTIFIER")] = (explicit or so.get("IDENTIFIER"), text or title, bool(body or explicit))
    order = [r.text for r in root.iter() if _local(r.tag) == "SPEC-OBJECT-REF" and r.text in objs]
    seen, ids = set(), []
    for i in order + list(objs):
        if i not in seen:
            seen.add(i); ids.append(i)
    reqs, used = [], set()
    has_body = any(o[2] for o in objs.values())      # headings (no body, no ID) are structure, not requirements, when the file has requirements
    for i in ids:
        rid, text, body = objs[i]
        if not text or (has_body and not body):
            continue
        rid = str(rid)
        if rid in used:
            rid = f"{rid}#{i}"
        used.add(rid)
        reqs.append(dict(id=rid, text=text, source=f"{os.path.basename(path)} {i}", verify=dict(kind="none", why="imported from ReqIF; no check linked yet")))
    if not reqs:
        raise ValueError("no requirements with text found in the ReqIF file")
    return reqs
