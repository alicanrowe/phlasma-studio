# Self-run security scan

Run 17 Dec 2026 01:44 UTC by `tools/security_scan.py`. Not a penetration test and not an independent review.

## Static analysis (bandit, all of `phlasma/`)

High 0, medium 0, low 0.


## Dependencies (pip-audit, installed environment)

0 packages audited; vulnerable: pip-audit failed  ['/usr/local/bin/python3: No module named pip_audit\n']

## Registry and seal tests

Covers: token auth, roles, expiry, rotation, revocation, lockout after repeated failures, SSO hook and proxy-secret trust (a broken hook denies), malformed and random request bodies (never a 500, nothing stored), path traversal.

```
1 error in 0.19s
```

## Not covered

Independent review, a penetration test, fuzzing of the DXF / STEP / ReqIF parsers, TLS configuration review, denial-of-service testing beyond the per-address and per-user limits.
