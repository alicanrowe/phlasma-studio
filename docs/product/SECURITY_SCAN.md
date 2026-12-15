# Self-run security scan

Run 04 Dec 2026 02:16 UTC by `tools/security_scan.py`. Not a penetration test and not an independent review.

## Static analysis (bandit, all of `phlasma/`)

High 0, medium 1, low 43.

- MEDIUM B301 Pickle and modules that wrap it can be unsafe when used to deserialize untrusted data, possible security issue. (`phlasma/render/__init__.py:116`)

Accepted for now: `phlasma/render/__init__.py` loads `items.pkl`, which the garment module writes. Never render a pickle from an untrusted source; replacing it with a data-only format is open work.

## Dependencies (pip-audit, installed environment)

182 packages audited; vulnerable: httplib2 0.20.4 ['PYSEC-2026-3444', 'PYSEC-2026-3444']; oauthlib 3.2.2 ['PYSEC-2026-4114', 'PYSEC-2026-4114']; opentelemetry-api 1.45.0 ['CVE-2026-114603', 'CVE-2026-126360']; pip 24.0 ['PYSEC-2026-1795', 'PYSEC-2026-1796', 'PYSEC-2026-2875', 'PYSEC-2026-2876', 'PYSEC-2026-196', 'PYSEC-2026-1795', 'PYSEC-2026-1796', 'PYSEC-2026-196', 'PYSEC-2026-2875', 'PYSEC-2026-2876', 'PYSEC-2026-3721', 'PYSEC-2026-3721']; pypdf 6.17.0 ['PYSEC-2026-4153', 'PYSEC-2026-4154', 'PYSEC-2026-4160', 'PYSEC-2026-4159', 'PYSEC-2026-4156', 'PYSEC-2026-4155', 'PYSEC-2026-4157', 'CVE-2026-113792', 'CVE-2026-113795', 'CVE-2026-113793', 'CVE-2026-113794', 'CVE-2026-113786', 'CVE-2026-113791', 'CVE-2026-113790', 'CVE-2026-113789', 'CVE-2026-115572', 'CVE-2026-115585', 'CVE-2026-115580', 'CVE-2026-119208', 'CVE-2026-119206', 'CVE-2026-119209', 'CVE-2026-119207', 'CVE-2026-119203', 'CVE-2026-119205', 'CVE-2026-119204']; setuptools 68.1.2 ['PYSEC-2025-49', 'PYSEC-2025-49', 'PYSEC-2026-1918', 'PYSEC-2026-1918', 'PYSEC-2026-3447', 'PYSEC-2026-3447', 'GHSA-xmj3-9gf7-h52w']; soupsieve 2.9.2 ['CVE-2026-126192', 'CVE-2026-126190', 'CVE-2026-126193', 'CVE-2026-126191']; wheel 0.42.0 ['CVE-2026-24049']

## Registry and seal tests

Covers: token auth, roles, expiry, rotation, revocation, lockout after repeated failures, SSO hook and proxy-secret trust (a broken hook denies), malformed and random request bodies (never a 500, nothing stored), path traversal.

```
13 passed, 11 deselected in 3.61s
```

## Not covered

Independent review, a penetration test, fuzzing of the DXF / STEP / ReqIF parsers, TLS configuration review, denial-of-service testing beyond the per-address and per-user limits.
