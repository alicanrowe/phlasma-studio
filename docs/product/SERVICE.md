# On-prem evidence registry (v0)

A small HTTP service, standard library only, no outbound calls, for a team to share sealed evidence records.

```
phlasma assure user_add --set dir=/srv/phlasma --set name=ana --set role=engineer   # prints the token once; only its SHA-256 is stored
phlasma assure serve    --set dir=/srv/phlasma --set host=0.0.0.0 --set port=8443 --set cert=c.pem --set key=k.pem
```
Roles: `viewer` (read), `engineer` (read, submit), `admin` (also the audit log). Use TLS beyond localhost; it binds 127.0.0.1 by default.

| Request | Does |
|---|---|
| `GET /healthz` | liveness, no token |
| `POST /v1/records` | submit a sealed record; accepted only if the seal and the offline checks pass (422 with the failed findings otherwise); same digest twice is a no-op |
| `GET /v1/records` | list: design, revision, status, counts, signer, chain link, who submitted |
| `GET /v1/records/<digest>`, `/verify`, `/report` | the record, a fresh offline verification (including the chain link), the HTML report |
| `GET /v1/designs/<name>` | the design's revisions in chain order |
| `GET /v1/audit` | every request: user, role, method, path, status, address |

Tokens are compared in constant time. The server does not hold input files, so it does **not** re-hash them and says so in every
verification; the customer re-checks inputs with the files (`phlasma assure verify`).

**Checked 4 Dec:** `tests/test_assure.py::test_registry_service` (auth, roles, dedup, tamper, unsealed, chain, audit, path
traversal) and a manual run over TLS with a self-signed certificate. **Not done:** SSO / LDAP, per-design permissions, token
expiry and rotation, rate limiting, a security review or pen test. Treat it as v0 until those are done.
