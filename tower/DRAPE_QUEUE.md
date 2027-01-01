# Draping new patterns through the tower queue

`tower/drape_queue.py` drapes pattern jobs that were committed to branch `tower-queue` of render-farm. Once its runner is
registered, a new pattern needs no new script on the tower.

## Submit a batch
Commit to `tower-queue`, with the address the daemon accepts as author and committer:

`queue/drape/coat_v35/coat.json`: the pattern job.
`queue/drape/coat_v35/batch.json`:
```json
{"jobs": ["coat.json"],
 "body": "makehuman_male_180",
 "set": {"h": 0.008, "pose_s": 1.6, "sew_s": 4, "iters": 32, "dt": 0.00066, "bend_G": 0.00383},
 "variants": {"fused": {"bend_G_collar": 0.013}, "plain": {"bend_G_collar": 0.00383}},
 "parallel": 2}
```
`queue/pending/coat-v35-1.json`, in the same push or a later one:
```json
{"runner": "phlasma_drape", "args": {"batch": "coat_v35"}, "collect": ["phlasma_drape/coat_v35"], "collect_always": true}
```
- Every job is run with every variant. A variant's options win over `set`, which wins over the job's own `sim` block.
- `set` may also be a list: `["h=0.008", "iters=32"]`. Values are JSON. Names and ranges are in `OPTIONS` at the top of the script.
- `variants`, `set`, `parallel` and `body` are optional. Without `body` the parametric mannequin is used.
- Keep `collect_always`. The daemon collects nothing from a job with a non-zero exit code otherwise, and a failed check is one.
- Use a new batch name for each run: a batch's results replace earlier ones of the same name.

## What comes back
`results/<id>/phlasma_drape/<batch>/summary.json` is rewritten whenever a drape starts or ends. For each run it has the status, options, checks,
phlasma's timings, `ms_per_iteration` and GPU memory in use on the card. Beside it, one folder per run holds
`garment_state.npz`, `run.json`, `log.jsonl` and `drape.log`. The meshes stay on the tower in `~/work/tower-results/phlasma_drape_work/`.

| status | meaning |
|---|---|
| `ok`, `check_failed` | the drape ran; `check_failed` names the checks in `failed_checks` |
| `not_fully_checked` | the drape ran and nothing failed, but the job does not state everything that must be checked (see `must_state` in run.json); exit code 5 |
| `bad_job`, `error`, `crashed`, `timeout`, `stopped` | no usable result; `error` or `log_tail` says why |
| `not_run` | never started; see `error` at the top of the summary |

Exit code: 0 all passed, 3 all ran but some checks failed, 1 something did not run, 2 refused before starting anything.
The daemon records every code except 0 as `failed`, so read `rc`, or the summary.

## Install (tower owner, once)
1. Update the phlasma-studio checkout the drapes will use to a commit that has this file. Graph capture comes with it.
2. Copy the script, so that a push to either repo cannot change what the daemon runs:
   ```
   install -m 755 ~/work/ps-body/tower/drape_queue.py ~/.phlasma/tower-queue/runners/drape_queue.py
   ```
3. Add this entry to `~/.phlasma/tower-queue/allowlist.json`. The daemon rereads the file on every poll, no restart:
   ```json
   "phlasma_drape": {
     "argv": ["/usr/bin/python3", "-u", "~/.phlasma/tower-queue/runners/drape_queue.py",
              "--repo", "~/work/tower-queue-repo", "--batch={batch}",
              "--allowed-email", "357772129+alicanrowe@users.noreply.github.com",
              "--out-root", "~/work/tower-results/phlasma_drape",
              "--phlasma", "~/work/ps-body", "--python", "~/work/venv-coat/bin/python",
              "--body", "makehuman_male_180=~/work/ikiya-human/makehuman_male_180.npz",
              "--max-parallel", "3", "--need-mb", "3000", "--run-timeout", "3600"],
     "params": {"batch": {"type": "name"}},
     "cwd": "~/work", "timeout": 21600, "qrun": true}
   ```
4. Check the GPU path before trusting it:
   ```
   cd ~/work/ps-body && PYTHONPATH=$PWD ~/work/venv-coat/bin/python -m pytest -q -rs tests/test_cloth_graph.py
   ```
   `test_recorded_step_matches_on_cuda` must pass, not skip. It needs pytest and trimesh in that Python.

Then queue one job with the variants `{"graph_on": {"graph": true}, "graph_off": {"graph": false}}` and `"parallel": 1`, and compare
`ms_per_iteration`. Recording is off unless `"graph": true` is set, until that test has passed on the GPU.

## Guessed, check before installing
The entry follows `tower-results/tower_queue/` on branch `claude/project-thread-sigd1p` of render-farm (daemon and allow-list as of
14 Dec) and command lines in the queue's logs. The live allow-list has changed since and is not in any repo.
- `~/work/ps-body` is the phlasma checkout to use, and can be updated. The IKIYA scripts use it; whether it is a git checkout is not recorded.
- `~/work/venv-coat` has a Warp that can capture graphs. Its version is not recorded; this was written against 1.20.1.
- 3000 MB per drape and 3 at once. GPU memory per drape was never logged. `gpu_used_mb` in the first summary gives the real figure.
