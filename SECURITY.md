# Security policy

PHLASMA Studio is pre-1.0 software and has had no external security review or penetration test.

**Report a vulnerability** privately through GitHub: this repository's Security tab, "Report a vulnerability". Please do not open a
public issue. Include the version (`phlasma --version`), what you did and what happened. A dedicated security contact address
for customers is not set up yet.

**What to expect (target, not a service level):** an acknowledgement within 3 business days and a fix or a written assessment
within 30 days. Fixes ship as a new version with the changed packages named in the release notes.

**Scope:** the `phlasma` package and tools in this repository, including the evidence registry (`phlasma assure serve`). Out of
scope: third-party packages (report upstream; the SBOM from `phlasma assure licenses` lists what is installed).

**Handling of customer data:** PHLASMA runs on the customer's systems and makes no network calls in the core path. Do not send
classified, CUI or export-controlled material to this repository, in a report or otherwise; describe the problem without it.
