# Dependency licence audit (see LICENSES.md for third-party data notes) (2 Dec 2026 / 3 Dec 2026)

Goal: PHLASMA must be clean to sell to defense and commercial buyers. Allowed: MIT, BSD, Apache-2.0, ISC, Zlib, CC0, OFL (fonts).
Flagged: GPL/AGPL, LGPL (static or bundled), MPL (file-level copyleft, needs review), non-commercial, research-only, use-restriction clauses.
Method: package names read from pyproject.toml and the imports in phlasma/, plus the tower and robotics stacks as reported by the team. Licences are from each project's published licence as known at the time of writing; versions were not re-verified against each wheel. Treat "Verify" rows as open. This is an engineering review, not legal advice.

## Core (pyproject dependencies)
| Package | Licence | Status |
|---|---|---|
| numpy, scipy, scikit-image, shapely | BSD-3-Clause | Clean (shapely wheels bundle GEOS, LGPL-2.1, dynamically linked: note for the legal review) |
| warp-lang | Apache-2.0 | Clean (the CUDA runtime it uses is NVIDIA's own EULA: redistributable, review the terms before shipping a bundle) |
| trimesh | MIT | Clean |
| rtree | MIT (libspatialindex MIT) | Clean |
| pillow | HPND (MIT-style) | Clean |
| jsonschema | MIT | Clean |
| imageio-ffmpeg | BSD-2 wrapper, but it bundles or downloads an ffmpeg binary that is LGPL/GPL depending on the build | FLAG. Used only for video output. Either call a system ffmpeg as a separate process, or ship nothing and let the buyer supply it |
| triangle (Shewchuk's Triangle) | Non-commercial: "may not be sold or included in commercial products without a licence" | REPLACED 3 Dec 2026 by phlasma/garment/mesher.py (numpy + scipy + shapely only) |

## Optional extras
| Package | Licence | Status |
|---|---|---|
| bpy (Blender as a Python module) | GPL-3.0 | FLAG. Importing bpy into a shipped product makes it GPL. Keep Blender strictly a separate process on the tower, or move final renders to standalone Cycles (Apache-2.0, already the plan) and drop bpy from the product |
| wgpu (wgpu-py) | BSD-2-Clause | Clean |
| build123d | Apache-2.0 | Clean itself, but it needs OCP / OpenCascade (OCCT): LGPL-2.1 with the OCCT exception. FLAG for review: dynamic linking is the usual line, but it is the largest copyleft-adjacent piece in the CAD module. Alternative: manifold3d (Apache-2.0) for booleans plus our own parametric solids for what the CAD loop needs |
| manifold3d | Apache-2.0 | Clean |
| ezdxf | MIT | Clean |
| numba | BSD-2-Clause | Clean (LLVM runtime Apache-2.0 with LLVM exceptions) |
| fast-simplification | MIT | Clean |
| optuna, cmaes | MIT | Clean |

## Robotics stress solver (robotics repo)
| Package | Licence | Status |
|---|---|---|
| Gmsh 4.15.2 | GPL-2.0-or-later | FLAG. Runs as a separate tool, which limits the exposure, but a defense buyer's review will stop on it. Permissive path: scikit-fem's own mesh generators plus a lattice tetrahedralization in the style of garment/mesher.py (SDF-clipped lattice, scipy Delaunay, sliver removal), or fTetWild if its MPL-2.0 is acceptable. Do not swap to TetGen (AGPL) or pygmsh (GPL wrapper) |
| scikit-fem | BSD-3-Clause | Clean |
| PyAMG | MIT | Clean |
| NumPy, SciPy | BSD | Clean |

## Rendering, models and data
| Item | Licence | Status |
|---|---|---|
| Cycles (standalone) | Apache-2.0 | Clean |
| Blender (the application, run as a separate process on the tower) | GPL-3.0 | Acceptable as an external tool whose output images and files are ours. Do not ship it |
| Qwen models on the tower | Apache-2.0 for most Qwen3-family weights, but some Qwen sizes ship under the Qwen licence with use conditions | VERIFY each model card (exact model and size) before it is named in a sale. Local models are tools, not shipped code |
| Newton (Apache-2.0 solvers, optional) | Apache-2.0 | Clean |
| Newsreader and other site fonts | SIL OFL | Clean |
| SMPL | Non-commercial | NOT USED |
| MakeHuman community base mesh and morph targets | CC0 1.0 (assets); the MakeHuman application is AGPL | Clean for the test body (garment/body_mesh.py), as data only. The app code is not used. Details in LICENSES.md |
| ollama | MIT | Clean (tool) |
| Hosted AI services (Claude, Codex) | Service terms, not licences | Out of scope here; review their terms for defense use separately |

## Action list, in order
1. Done: Triangle replaced (this PR).
2. Gmsh in the robotics stress solver: replace with the lattice mesher or fTetWild.
3. bpy: confirm it is not imported by the shipped package (it is an optional extra, imported only in the render path).
4. imageio-ffmpeg: decide how video encoding is delivered.
5. OCP/OpenCascade: decide with the buyer's counsel whether LGPL dynamic linking is acceptable or the CAD module needs the alternative.
6. Verify the Qwen model cards and the GEOS notice.
