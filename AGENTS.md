# Rules for Codex (and any other coding agent) in this repo

- Work on a branch named `codex/<task-id>`. Never push to main. One task = one PR, small.
- Tasks live in `docs/handoff/CODEX_TASKS.md`. Do only the task you were given.
- Python: CI runs 3.11 and 3.13. Run `python3.11 -m py_compile phlasma/cad/*.py tests/*.py tools/*.py` before pushing (no nested same-type quotes in f-strings).
- Tests: `python -m pytest tests/<file> -q`. If you add a verb, regenerate docs: `PYTHONPATH=. python -m phlasma.cad.verbdocs > docs/VERBS.md`. A new generator that writes a "verified" summary must be added to `generator_contract.GRIDS`.
- Do not change baselines (`tests/regression/baselines.json`), thresholds or safety factors to make a test pass. If a number looks wrong, report it in the PR body.
- Every number from a book, standard or catalogue carries its source (title, table, page or URL) in a comment and in the test. If you cannot find the source, say so and leave the case out; never fill from memory.
- Judging is deterministic code. Do not call an LLM from library code.
- Label results "simulation only, nothing built". Do not copy unlicensed public CAD into the repo.
- Commit as the repo owner's identity already configured; no co-author or tool trailers.
