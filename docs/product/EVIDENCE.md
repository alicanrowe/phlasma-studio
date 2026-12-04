# Evidence record

`phlasma cad evidence job.json --out dir` writes `evidence_record.json` (schema `phlasma.evidence/1`, additive fields only).

**Every requirement ends in exactly one status**
| Status | Meaning |
|---|---|
| `verified_simulated` | judged by our solvers: carries P(pass), median and 1st-percentile margin, assumptions, and for plates a mesh-convergence test (h and h/2 within 10 %) |
| `verified_imported` | a number from an earlier solver or a datasheet, with the file or source it came from; not re-run here |
| `failed` | a judged or imported number misses its limit |
| `unverified` | no check yet; listed so a gap cannot hide |

The design is `verified` only when nothing is failed or unverified; `failed` if anything fails; otherwise `not_fully_verified`.

**Also in the record:** solver benchmarks against textbook answers (cantilever stress and deflection, minimum-jerk torque,
Monte Carlo probability), the calibration snapshot with every parameter marked *assumption* or *measured*, rule warnings
with who overrode them and why, SHA-256 of every input file, library versions, code commit, the job itself (so verdicts can
be re-run), and `data_handling`: the declared data class, per-input provenance, and a scan of text inputs for
classification / CUI / export-control markings.

**Job keys added for the product:** `data_class` (e.g. `public-unclassified`, required for a record to verify),
`provenance` (`{file: {source, license}}`).

**Seal and verify.** `assure seal` adds `seal`: digest over record + metadata, `prev_digest` (the earlier revision's digest, so
revisions form a chain), `signer`, optional Ed25519 signature and public key (`assure keygen`, extra `[sign]`).
`assure verify` fails on: bad digest or signature, broken chain, an input file that changed or vanished, counts or status
that do not follow from the rows, a simulated verdict with no probability, an imported number with no source, failed solver
benchmarks, undeclared data class, any marking found, and (with `rerun: true`) any verdict that does not reproduce. The
Monte Carlo is seeded, so a re-run must match to 1e-9.

**What it does not prove.** A sealed record proves the record was not altered and the numbers reproduce. It does not prove the
design works: a simulation is only as good as its calibration, and nothing replaces a test of the built part. Seven
parameters are still assumptions today (`drive.*`, `process.min_web_frac`, `struct.*`); each record lists the ones it used.

**Requirements in, revisions compared.** `phlasma assure import_requirements` turns a customer's CSV (id, text, source; optional
kind, value, limit, op, unit, from) into an evidence job where every row without a check is honestly UNVERIFIED. `phlasma assure diff`
compares two sealed records of one design: statuses, P(pass) and margins, inputs, which parameters became measured, and whether the
second record is chained to the first. `import_requirements` also reads ReqIF (`--set reqif=file.reqif`): text from `ReqIF.Text` or ProR-style `Description` (with `Title` prefixed), id from `ReqIF.ForeignID` or `ID`, order from the specification hierarchy; files with a DOCTYPE or entities are refused. Tested on a hand-written file and by hand on six public Eclipse RMF/ProR sample files (61 requirements from the SRS sample; those EPL files are not committed). Not yet tested on DOORS, Polarion or Jama exports.
