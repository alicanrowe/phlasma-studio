# PHLASMA for a platform maker

PHLASMA designs robots and platforms the way a defense hardware team has to defend them: every requirement is judged by a
validated physics simulation, and every design ships with one **sealed, offline-verifiable evidence record** saying what was
checked, with what, how far to trust it, and what is not verified yet. Hard rules are only fast warnings; test results
calibrate the simulator, they never become new rules (see `docs/handoff/JUDGING.md`).

**State, honestly.** The software runs and is tested. No design it produced has been built or bench tested, and the
simulator's calibration parameters are still assumptions until a real part is measured. Nothing here claims otherwise.

## Five minutes (offline, no network after install)
```
pip install .                      # or the offline bundle: docs/product/AIRGAP.md
phlasma assure doctor              # what works on this machine; the solver self-checks against textbook answers
phlasma assure demo --out demo     # evidence record -> seal -> verify (with re-run) -> HTML report -> tamper test
open demo/4_report/report.html     # sample: docs/product/sample_report.html
```
The demo design is a synthetic bracket with one deliberately unverified requirement, so the report shows a gap rather than a
clean sheet. Real design: Stinger r13, sealed and verified with a re-run of every verdict: `examples/mech/stinger_r13.sealed_record.json`, report
`examples/mech/stinger_r13.report.html` (5 simulated, 3 imported, 4 unverified; **not built, not bench tested**). It supersedes the
unsealed record of 3 Dec; the 21 input files are the exact ones that record hashed. Rebuild:
`phlasma cad evidence examples/mech/stinger_r13.evidence.json --out o` then `phlasma assure seal` and `verify` (base `examples/mech/stinger_r13`).

## The workflow a customer sees
| Step | Command | What it gives |
|---|---|---|
| 1. Requirements and checks | write a job (see `phlasma cad evidence`, `docs/product/EVIDENCE.md`) | each requirement linked to a simulation, an imported number, or an honest "none" |
| 2. Evidence record | `phlasma cad evidence job.json` | requirement -> check -> verdict with P(pass) and margins, mesh convergence, solver benchmarks, calibration gaps, input hashes, versions |
| 3. Seal | `phlasma assure seal` | SHA-256 digest, link to the previous revision, optional Ed25519 signature |
| 4. Verify (customer side, offline) | `phlasma assure verify` | digest, signature, chain, input hashes, internal consistency, data markings, optional re-run of every verdict |
| 5. Report | `phlasma assure report` | one self-contained HTML page and a Markdown twin |

## Other docs
[GAP_AUDIT.md](GAP_AUDIT.md) what a defense buyer needs and where we are · [AIRGAP.md](AIRGAP.md) on-prem / air-gapped install ·
[LICENSING.md](LICENSING.md) what can be sold · [COMPLIANCE.md](COMPLIANCE.md) export control and CMMC basics ·
[EVIDENCE.md](EVIDENCE.md) the record format · [SERVICE.md](SERVICE.md) the multi-user registry.

PHLASMA is independent software. It is not affiliated with, endorsed by, or built for any named company.
