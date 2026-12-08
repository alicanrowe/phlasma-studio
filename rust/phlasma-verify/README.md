# phlasma-verify

A small, offline checker for sealed PHLASMA evidence records. It gives the same findings, in the same words and order, as
`phlasma assure verify` (phlasma/assure/verify.py), as one static, memory-safe binary with no Python and no network.
A reviewer who does not want to run our Python can still check a record.

```
cargo build --release --target x86_64-unknown-linux-musl      # static, about 0.7 MB
phlasma-verify verify record.json [--base DIR | --no-base] [--prev earlier.json] [--public-key HEX] [--allow-unsealed] [--json]
phlasma-verify canon record.json                               # the canonical JSON the seal digest is computed over
```
Exit code 0 accepted, 1 rejected, 2 unreadable input. `--base` is the folder the record's input files live in (default: the record's own folder);
`--no-base` skips re-hashing the inputs, as `base=None` does in Python.

What it checks (all of `verify.py` except re-running the job): seal digest, Ed25519 signature and expected key, link to the previous
revision, known statuses, counts and overall status follow from the rows, simulated verdicts carry a probability, imported numbers
name a source, solver benchmarks passed, input files re-hash, data class declared, no markings found.

Not done here, on purpose: `rerun` (re-running the embedded job needs the Python solvers; use `phlasma assure verify --rerun`).
Records holding NaN or Infinity are refused, not guessed at.

## Parity
`tests/test_rust_verify_parity.py` compares it with the Python verifier on every sealed record in the repo, on tampered copies,
on signed and chained records, and the canonical-JSON writer on 300 random documents byte for byte. Python 3 and Rust may disagree
in one corner: the Ed25519 check is standard (RFC 8032) verification in both, not "strict".

## Supply chain
Dependencies: serde_json, sha2, ed25519-dalek, hex (MIT or Apache-2.0 or BSD-3-Clause, all permissive). `Cargo.lock` is committed, `sbom.json` is
the CycloneDX SBOM (`cargo cyclonedx --format json --override-filename sbom`), `deny.toml` is enforced in CI (`cargo deny check`).
