"""Seal an evidence record: a SHA-256 digest over the record plus seal metadata, a link to the previous revision's digest
(so revisions form a chain), and an optional Ed25519 signature. Verification is offline."""
import hashlib
import json
import time

from .. import __version__


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=float, ensure_ascii=False).encode()


def digest_of(record, meta):
    body = {k: v for k, v in record.items() if k != "seal"}
    return hashlib.sha256(canonical({"record": body, "meta": meta})).hexdigest()


def seal(record, prev_digest=None, signer=None, key_path=None):
    """returns a copy of record with record['seal']. signer: free text (who is putting their name to it).
    key_path: PEM Ed25519 private key; needs the optional `cryptography` package."""
    rec = {k: v for k, v in record.items() if k != "seal"}
    meta = dict(prev_digest=prev_digest, sealed_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), signer=signer, tool=f"phlasma {__version__}")
    s = dict(algo="sha256", digest=digest_of(rec, meta), **meta, signature=None, public_key=None)
    if key_path:
        s.update(_sign(s["digest"], key_path))
    rec["seal"] = s
    return rec


def _sign(digest, key_path):
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(open(key_path, "rb").read(), password=None)
    sig = key.sign(bytes.fromhex(digest))
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return dict(signature=sig.hex(), public_key=pub.hex(), signature_algo="ed25519")


def check_seal(record, expected_public_key=None):
    """-> list of (ok, text). Does not look at files."""
    s = record.get("seal")
    if not s:
        return [(False, "record is not sealed")]
    meta = {k: s.get(k) for k in ("prev_digest", "sealed_at", "signer", "tool")}
    out = [(digest_of(record, meta) == s.get("digest"), "record digest matches its contents")]
    if s.get("signature"):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(s["public_key"])).verify(bytes.fromhex(s["signature"]), bytes.fromhex(s["digest"]))
            ok = True
        except Exception:  # noqa: BLE001 - any failure to verify is a failed verification
            ok = False
        out.append((ok, "Ed25519 signature is valid for this digest"))
        if expected_public_key:
            out.append((s.get("public_key") == expected_public_key, "signed by the expected key"))
    elif expected_public_key:
        out.append((False, "a signature was expected and the record has none"))
    return out


def new_keypair(private_path):
    """writes a PEM private key, returns the public key as hex (give this to the person who checks the seal)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    with open(private_path, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
