# Licensing: what can be sold

Run `phlasma assure licenses --out dir` (extras: put `{"extras": ["cad"]}` in the job file) for the live audit and an SBOM.
Not legal advice: have counsel confirm before a sale. Hand-checked overrides live in `phlasma/assure/license_policy.json`.

**Our code:** Apache-2.0. **The repository is public**, so anyone may already use, modify and sell it under that licence.
What a buyer can still pay for is the maintained product, support, private calibration data, the evidence service, exclusivity
of anything developed from now on in a private repository, and the person. If exclusivity matters in a deal, that is a decision
for alican (private fork vs open core), not for the code.

| Part | Dependencies | Sellable? |
|---|---|---|
| Core: evidence, judge, assure, plate/drive checks | numpy, scipy, shapely, trimesh, rtree, networkx, scikit-fem, pyamg, ezdxf, matplotlib, jsonschema, pillow (BSD, MIT, PSF, HPND) | yes; 0 blocked in the audit |
| `cad` extra | build123d, manifold3d, numba (Apache-2.0, BSD); OpenCascade via cadquery-ocp is LGPL-2.1 + exception | yes if the OpenCascade libraries stay replaceable and notices ship |
| `sign` extra | cryptography (Apache-2.0 / BSD) | yes (see export notes in COMPLIANCE.md) |
| `garment` extra | warp-lang (Apache-2.0), scikit-image (BSD), imageio-ffmpeg (wrapper BSD-2; the ffmpeg binary it fetches may be GPL, review). Triangle is gone: `garment/mesher.py` (scipy + shapely) replaces it | yes, apart from the ffmpeg review |
| `render` extra | **bpy** (Blender as a module) is GPL-3.0 | no in a bundle; call a user-installed Blender over a process boundary after counsel signs off |
| `vfx` extra | wgpu, imageio-ffmpeg (ffmpeg build may be GPL) | review |

**Fixed on 4 Dec:** the plate solver in the judge (so every evidence record) imported Triangle. It now uses
`phlasma/cad/mesh2d.py` (scipy + shapely). Results on a test plate moved about 1 % (median margin 77.9 vs 77.0), mesh convergence
still passes, and a test fails if Triangle is imported on the judge path. **Garment fixed on 4 Dec:** `pattern.py` and `glove_scene.py` now mesh
with `phlasma/garment/mesher.py` (scipy + shapely; same panel area as Triangle's, similar triangle quality). Not yet compared on a full cloth solve: that run is
queued on the tower. See `docs/LICENSES_AUDIT.md` for the full dependency list, including Gmsh (GPL) in the robotics stress solver.

**Data:** MakeHuman assets are CC0 (code not used). Electronics reference data is facts only (see `docs/LICENSES.md`).
**Models and datasets:** train and calibrate only on public, unclassified data you have the right to use. Never leaked or
export-controlled military documents (for example the War Thunder forum leaks): using them is unlawful and would disqualify the product.
