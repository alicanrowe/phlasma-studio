# Secure development: where we stand against NIST SSDF (SP 800-218)

A buyer's security team will map to this. Written as a self-assessment, not an attestation: nothing here has been audited.

| SSDF group | In place | Missing |
|---|---|---|
| **PO** Prepare the organization | Written data-handling position (`COMPLIANCE.md`); public-unclassified inputs only, with a marking tripwire in every record | Named security roles, training records, a formal policy owner |
| **PS** Protect the software | Every change goes through a pull request with CI; releases are offline bundles (own wheel reproducible, checked in CI) with SHA-256 per file and an optional Ed25519-signed manifest (`phlasma assure verify_bundle`); dependencies hash-locked | Signed git tags/commits, two-person review (single maintainer) |
| **PW** Produce well-secured software | Tests for every check (planted mistakes) and for the registry's auth, roles and path handling; solver self-benchmarks on every record; no network calls in the core path; licence audit blocks non-commercial and GPL dependencies; CI runs bandit (assure, core) and pip-audit on every change; the core lock audited clean on 4 Dec | Threat model document, static analysis beyond bandit on the assure and core packages, fuzzing of the record and DXF parsers, an independent pen test of the registry (a self-run scan exists: `SECURITY_SCAN.md`) |
| **RV** Respond to vulnerabilities | `SECURITY.md` with private reporting | A patch SLA with a named owner, CVE process |

SBOM: `phlasma assure licenses` writes CycloneDX 1.5. Not yet: VEX statements, SLSA provenance.
