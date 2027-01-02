# PHLASMA Studio

Design tool for robots and platforms. A JSON job goes in, a physics-judged design comes out, with one **sealed evidence record** that a reviewer can verify offline without trusting the author.

- **Agent-first.** No dialogs, no licence seat, deterministic, many runs at once. CLI, Python API and an MCP server (`phlasma mcp`).
- **Judged, not asserted.** Each requirement ends as simulated, imported (with its source), failed, or unverified. Gaps are listed, never hidden.
- **Status (17 Dec 2026): software runs and is tested. No design it produced has been built, printed, poured or cut.** Every record says so.

## Open the app

PHLASMA has a window: say what you need in plain words, turn the part around, change a dimension, see which checks pass, save the files to make it. It runs on your own machine and needs no account. On a Mac or Linux:

```
curl -fsSL https://raw.githubusercontent.com/alicanrowe/phlasma-studio/main/installer/install.sh | sh
~/.local/bin/phlasma app
```

The first line also puts PHLASMA with your other applications, so next time you can just click it. Agents that use PHLASMA share the same runs: what they make shows up in the window. More, including Windows and reading a tower from a laptop: [docs/APP.md](docs/APP.md).

Apache-2.0. Python 3.11+. One small Rust verifier. Pre-1.0 (v0.2.0).

## Architecture

```mermaid
flowchart LR
  J["Job (JSON)<br/>requirements, inputs, seed"] --> D["Deterministic judge<br/>CAD, mates, drives, tolerance, MuJoCo, FE"]
  D --> E["Evidence record<br/>verdict, margin, assumptions, open items, input hashes"]
  E --> S["phlasma assure seal<br/>SHA-256 digest, chain to previous revision, optional Ed25519"]
  S --> V["Verify offline<br/>phlasma assure verify, or phlasma-verify (Rust)"]
  V --> R["HTML + Markdown report"]
```

| Stage | Code | What it does |
|---|---|---|
| Job | `phlasma/core` | JSON-schema validated job in, run folder out (`run.json`, `log.jsonl`, outputs). Exit codes: 0 ok, 2 bad job, 3 check failed, 4 runtime error. |
| Judge | `phlasma/cad`, `robot`, `elec`, `optimize` | Constraint-driven parametric CAD (2D sketch solver, mates and joints, feature tree), tolerance stack-up (worst case, RSS, Monte Carlo), ISO 286 fits, drive and torque dynamics against vendor motor curves, GD&T drawings, STEP in and out with mate inference, MuJoCo robot sim, BOM. |
| Evidence and seal | `phlasma/assure` | Evidence record, seal, verify, report, SBOM, licence policy. |
| Verifier | `rust/phlasma-verify` | Static binary, no Python, same findings as the Python verifier (parity tested). |

Other modules: `garment` (XPBD cloth in NVIDIA Warp, used for IKIYA; `vest` and `skirt` draft, drape and cut from body measurements), `vfx`, `render`, `design`, `router` (prompt router). Suite contract: [ARCHITECTURE.md](ARCHITECTURE.md).

**The rule.** A language model may only read the input sentence. Every judgement is a named deterministic algorithm with a reference and a validation (a textbook case or published data). Where there is no validation the table says "none yet" and the record lists the question as open. See [docs/ALGORITHMS.md](docs/ALGORITHMS.md) and [docs/handoff/JUDGING.md](docs/handoff/JUDGING.md).

## Quickstart

Core install (evidence, seal, verify; fully offline after install):

```
python -m venv .venv && . .venv/bin/activate
pip install .
phlasma assure doctor            # what works on this machine; solvers self-check against textbook answers
phlasma assure demo --out demo   # evidence -> seal -> verify with re-run -> report -> tamper test
```

The demo design is a synthetic bracket with one deliberately unverified requirement, so its report shows a gap. The tamper step edits a sealed copy and shows verification rejecting it.

A real design (needs the `robot` extra: build123d, manifold3d, MuJoCo, numba; about a minute on a laptop-class CPU):

```
pip install ".[robot]"
phlasma verify examples/mech/stinger_r14/stinger_r14.verify.json --out out/stinger
```

This runs clash sweep, mates and statics, drive checks, tolerance, electrical checks, then seals and reports. Output: `out/stinger/seal/sealed_record.json`, `out/stinger/report/report.html`, `out/stinger/explain.md`.

Agent use: `phlasma mcp` serves each verb as an MCP tool. `phlasma list` shows modules and verbs.

## Validation

All numbers below were read from the repo unless marked.

| Claim | Result | Where |
|---|---|---|
| Test suite | 342 test functions, including property and fuzz tests for the constraint, mate and drive code | `tests/` |
| CI on `main` | every test file, the four flagship designs, licence and security audit, reproducible wheel, offline container, Windows/macOS/Linux core | `.github/workflows/` |
| Solver self-checks | Cantilever stress and deflection, minimum-jerk torque and Monte Carlo probability must match textbook answers on every record | `phlasma/cad/benchmarks.py` |
| Stinger r15, `phlasma verify` | 30 requirements, 0 failed, 0 unverified, record status `verified`. All 30 are "verified imported": stage results produced in that run and imported into the record, not per-requirement simulations. Drive margins: pitch 1.67x, Z 1.53x, Y stroke 2.83x, X 4.76x, Geneva crank 45.9x; several guessed inputs take pitch or Z under 1.5x when they are pushed (`reports/tolerance_sweep.md`). | `examples/mech/stinger_r14/` |
| Stinger drive sensitivity | Monte Carlo on assumed inputs (48 samples, seed 14): with the 16-tooth Y pulley all drives pass in 77 % of samples. Y stroke was the fragile one (0.99x at doubled stone friction before the fix). | `reports/monte_carlo.md`, `reports/tolerance_sweep.md` |
| Stinger r13 sealed record (committed) | 5 simulated, 3 imported, 4 unverified; not built, not bench tested | `examples/mech/stinger_r13.sealed_record.json` |
| K mold rev e | Does not pass: two gates are open, shrink cracking (margin 0.92 of 1.25 in the neck, 0.42 at the floor posts) and the clamped stack (28 pieces over 10 MPa, worst 55; the earlier "10 pieces, 13.0" came from a model without a friction limit). Every other gate passes. The STL set is in a private repo, so this runs only with `PHLASMA_KMOLD`; without it the test says NOT RUN. Numbers and open gates: `tests/regression/k_mold.json`. | `examples/cad/k_mold/` |
| IKIYA | 3 recorded rows (seam gap 1.25 mm of 3, stretch 2.23 % of 3, penetration 0.083 % of 0.5), marked "recorded, not re-run" | `examples/cad/ikiya/` |
| STEP mate inference, public files | 0 false hinges on 10 public STEP files (1 training file, 9 held out; two of the nine are not clean held-out for the final rules, stated in the file). 3 of 3 pin hinges found on a held-out arm (E0-ARM) | `examples/cad/step_validation/VALIDATION.md` |
| STEP mate inference, failure | 0 of 6 servo-driven revolutes found on SO-ARM102 (no false ones either). Reported, not patched. | same file |
| Rust and Python verifiers agree | Parity tests on every sealed record in the repo, tampered copies, signed and chained records, 300 random canonical-JSON documents byte for byte | `tests/test_rust_verify_parity.py` |

## How evidence records are verified

A sealed record is a JSON file. Anyone with the record and its input files can check it:

```
echo '{"record": "out/stinger/seal/sealed_record.json", "base": "out/stinger/work"}' > verify.json
phlasma assure verify verify.json --out out/check          # findings in out/check/verification.json
```

Or without Python, using the static Rust binary:

```
cd rust/phlasma-verify && cargo build --release
./target/release/phlasma-verify verify ../../out/stinger/seal/sealed_record.json --base ../../out/stinger/work
```

Verification fails on: a bad digest or signature, a broken revision chain, an input file that changed or vanished, counts or status that do not follow from the rows, a simulated verdict with no probability, an imported number with no source, failed solver benchmarks, an undeclared data class, or any classification or export-control marking found. With `"rerun": true` (Python only) every verdict is recomputed; the Monte Carlo is seeded, so it must match to 1e-9. Record format: [docs/product/EVIDENCE.md](docs/product/EVIDENCE.md).

**What a seal proves:** the record was not altered and its numbers reproduce. **What it does not prove:** that the design works. A simulation is only as good as its calibration, and seven parameters (`drive.*`, `process.min_web_frac`, `struct.*`) are still assumptions until a real part is measured. Each record lists the ones it used.

## Examples

| Path | What |
|---|---|
| `examples/mech/stinger_r14` | Chisel-sharpening revolver robot: CAD, order and cut package, drive checks, balance, wiring, open items ([OPEN_ITEMS.md](examples/mech/stinger_r14/OPEN_ITEMS.md)) |
| `examples/cad/k_mold` | Concrete vessel mold check and pour plan |
| `examples/cad/step_validation` | STEP mate inference on public files, with failures |
| `examples/robot` | `phlasma robot make`: a plain-language problem to a judged gantry, rover or arm ([docs/robot/README.md](docs/robot/README.md)) |
| `examples/cad`, `examples/elec`, `examples/optimize` | Smaller single-verb examples |

## Honest limits

- **Nothing designed here has been built or bench tested.** Stinger, K and IKIYA are simulation and order packages.
- Simulator calibration is assumed, not measured. Stone friction (Stinger) is the largest open input; a bench test is written, not run ([BENCH_TESTS.md](examples/mech/stinger_r14/BENCH_TESTS.md)).
- Stinger parts prices and CNC quotes are estimates; several vendor sites could not be read by tools ([OPEN_ITEMS.md](examples/mech/stinger_r14/OPEN_ITEMS.md)).
- K: three 6 mm thin spots are documented, not forced. The mold generator lives in a private repo.
- Mate inference reads pin-in-hole hinges only. Servo-driven revolutes and sliders need `mate_overrides`. The true-hinge side is tested on synthetic assemblies and one held-out arm.
- Robot module: three families (gantry, rover, three-joint arm). Seed parts data is class-typical, not vendor-checked, except two actuators read from vendor pages.
- Requirements import is tested on hand-written and public ReqIF files, not on DOORS, Polarion or Jama exports.
- No external security review ([SECURITY.md](SECURITY.md)). Not affiliated with, endorsed by, or built for any named company.
- The `portable` CI job (cross-platform matrix) currently fails; the Linux CI job passes.

## Licence

Apache-2.0 ([LICENSE](LICENSE)). The core path has no non-commercial or copyleft dependency. Optional extras differ: `render` pulls `bpy` (GPL-3.0). See [docs/LICENSES.md](docs/LICENSES.md) and `phlasma assure licenses`.

## More

[docs/TUTORIAL.md](docs/TUTORIAL.md) · [docs/VERBS.md](docs/VERBS.md) · [docs/product/README.md](docs/product/README.md) (platform maker view) · [docs/product/AIRGAP.md](docs/product/AIRGAP.md) (offline install) · [docs/handoff/OPEN_PROBLEMS.md](docs/handoff/OPEN_PROBLEMS.md)
