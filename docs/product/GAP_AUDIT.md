# Gap audit: phlasma-studio vs what a defense buyer needs (4 Dec 2026)

Audit of commit `3e56f05` (main before this work). "Closed" means done and checked in this PR; nothing below says a design was built or tested.

| Need | Found | Closed now | Still open |
|---|---|---|---|
| **Installable packaging** | `pyproject` forced warp, bpy-adjacent and render deps on everyone, and **omitted** scikit-fem, pyamg, ezdxf, matplotlib, networkx that the judge needs, so a clean install failed. `phlasma.cad` imported build123d just to run the evidence verb. Version 0.1.0 | Core vs extras split (`cad`, `sign`, `garment`, `render`, `vfx`, `dev`), undeclared deps added, version 0.2.0, `phlasma --version`, `cad` imports degrade with a clear message, `phlasma assure doctor` | Windows and macOS installs untested; no signed installer or exe; no PyPI/private index |
| **On-prem / air-gapped deploy** | none | `tools/airgap_bundle.py` (wheelhouse, hash-locked requirements, manifest, install scripts); proven in an empty venv with `--no-index --require-hashes`; Dockerfile; no network calls in the core path (checked by grep) | Docker build untested here; GPU/CUDA bundle; reproducible builds; signed releases |
| **CLI / API / UI** | CLI, Python API and MCP server exist; no UI beyond images | `phlasma assure` verbs; self-contained HTML evidence report | No multi-user service, REST API or auth for an on-prem team; no interactive viewer |
| **Docs** | module READMEs, architecture, handoff notes; nothing for a buyer | `docs/product/` (this folder) | Tutorials per module; API reference; a worked real design end to end beyond the Stinger example |
| **Clean commercial licensing** | Apache-2.0 code, but the **judge's plate solver imported Triangle** (non-commercial), `bpy` is GPL, garment still uses Triangle | Triangle removed everywhere (`cad/mesh2d.py`, test guards it); licence audit + CycloneDX SBOM + policy file; extras marked blocked | Counsel review; imageio-ffmpeg build in `vfx`; **repo is public** so exclusivity is a business decision |
| **Export control and CMMC basics** | nothing | `COMPLIANCE.md`; data-class declaration and marking tripwire in every record | Export classification, SSDF attestation, disclosure policy, SPRS/SAM (alican) |
| **Traceable evidence record per design** | `cad/evidence.py` existed: requirement -> check -> verdict, benchmarks, calibration, hashes | Sealing with chain link and optional signature; offline verifier (digest, signature, hashes, consistency, markings, re-run); tamper test; job embedded for re-run; HTML/Markdown report | Import of customer requirement sets (CSV/ReqIF); revision diff view; calibration still assumed for 7 parameters until a real part is tested |
| **Demo path** | scattered example jobs | `phlasma assure demo` (evidence -> seal -> verify with re-run -> report -> tamper rejected), sample report in docs | A clean real-design demo: Stinger's DXF inputs are not in the repo, so its record cannot fully verify offline yet, and it has no `data_class`; recorded screencast |

## Verification of this work
- `tests/test_assure.py`: 19 tests (seal/tamper/chain/signature/markings/licence audit/mesher/demo). Judge, drive, elec, CAD, assemble and mech suites pass with the `cad` extra installed.
- Garment, vfx and path-tracer tests (`test_design`, `test_seam_collide`, `test_vfx`, `test_render_pt`) need extras not installed on the build host (warp, wgpu) and were not run. Six judge and buildable tests failed on a clean install because `networkx` was undeclared; it is declared now and they pass.
- Plate-solver swap: median margin on a test plate 77.0 vs 77.9 before; mesh convergence passes.
