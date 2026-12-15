# On-prem and air-gapped install

The core product (evidence, judge, assure, CAD plate and drive checks) makes **no network calls** and needs no licence server,
cloud account or telemetry. Install it from a folder.

**On a connected build machine** (same OS, CPU and Python minor version as the target, or pass `--platform`/`--python-version`):
```
python tools/airgap_bundle.py --out bundle --extras cad,sign
```
`bundle/` holds `wheelhouse/` (our wheel plus every dependency), `requirements.lock` (exact versions with SHA-256 hashes),
`MANIFEST.json`, `install_offline.sh` and `.ps1`. The tool refuses extras that carry a blocked licence (`render`).

**Carry it across** (approved media, per your transfer rules). **On the target:** `sh install_offline.sh`. It makes a venv,
installs with `--no-index --require-hashes` (a swapped file fails), then runs `phlasma assure doctor`.

**Checked 4 Dec 2026:** the core bundle (26 files, ~90 MB, Linux x86-64, Python 3.13) installed into an empty venv with
`--no-index --require-hashes`; `doctor`, `demo` and `licenses` all passed there. CI (`.github/workflows/portable.yml`, `tools/test_bundle.py`) repeats the build, offline install, doctor, demo and licence audit on Linux,
Windows and macOS with Python 3.11 and 3.13; all six passed on 4 Dec. The Dockerfile builds from the bundle in CI and runs doctor and demo with `--network none` (passed 4 Dec). Not yet checked: the `cad` extra on a bare machine, GPU extras.

**Docker:** `Dockerfile` builds from the same lock; build it on a connected host, `docker save` the image, `docker load` inside.
Runs as a non-root user, no network needed, outputs go to a mounted `/work`.

**Supply chain:** `phlasma assure licenses` writes `sbom.cdx.json` (CycloneDX 1.5) and a licence verdict per package;
`MANIFEST.json` carries file hashes. `--sign-key key.pem` signs the manifest (Ed25519); the target checks it with `phlasma assure verify_bundle --set dir=bundle --set public_key=<hex>` before installing. Our own wheel builds reproducibly: `tools/repro_check.py` (run in CI) builds it twice from copies with different file times and requires identical SHA-256s; the manifest records the `SOURCE_DATE_EPOCH` used. Third-party wheels are pinned by hash, not rebuilt. Vulnerability scanning: `pip-audit` runs in CI.
