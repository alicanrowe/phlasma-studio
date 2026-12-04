# PHLASMA handoff pack

For whoever improves PHLASMA next: a local model on the DGX Spark, another agent, or a person. Nothing here assumes a
particular model. Everything is plain files and shell commands.

Read in this order:

| File | What it answers |
|---|---|
| [../../ARCHITECTURE.md](../../ARCHITECTURE.md) | The agent contract every module follows (job in, run folder out) |
| [PIPELINES.md](PIPELINES.md) | How to run each pipeline: CAD, buildable checks, stress solver, heat maps, garment, glove, VFX, batch |
| [DATA_FORMATS.md](DATA_FORMATS.md) | `run.json`, job files, `catches.json`, `credits.json`, heat-map data |
| [JUDGING.md](JUDGING.md) | How a result is judged: checks, limits, before/after heat maps, catches |
| [OPEN_PROBLEMS.md](OPEN_PROBLEMS.md) | What is broken or unverified today |
| [BACKLOG.md](BACKLOG.md) | Prioritized improvements, robotics first |
| [dataset/](dataset/README.md) | Fine-tuning-ready examples built from past catches and lessons |

## What PHLASMA is
An agent-first design suite (`phlasma` command): garment draping, CAD with manufacturability checks, and VFX nodes.
Its job is to catch what is wrong with a design before it is built, and to show the fix as a before/after picture.
Robotics and mechanism design (the Stinger sharpening machine first) is the main selling point; garment work is second.
Positioning: a serious robotics and defense design tool.

## Where things live
| Repo | Visibility | Holds |
|---|---|---|
| `alicanrowe/phlasma-studio` | public, Apache-2.0 | the `phlasma` package, tests, this pack |
| `alicanrowe/phlasma` | public | phlasma.com: `catches.json`, `credits.json`, heat-map pages |
| branch `cad-heatmaps` (phlasma-studio) | public | heat-map export scripts, not yet merged |
| PR 25 / PR 26 (phlasma-studio) | open | optimizer; permissive mesher and licence audit |
| the tower | private | Stinger design version folders (`r9`, `r11`, ...), solver scripts, run output |

## Rules that outrank any plan
1. **Real world first.** A result is only as good as its check. Say calculated, simulated or measured. Never say
   something was built or tested unless it was. (The Stinger has not been built; nothing is ordered.)
2. **Never loosen a limit to make a check pass.** A looser limit needs a recorded reason and alican's yes.
3. **Every real-world failure becomes an automatic check** and a line in `phlasma/cad/LESSONS.md` and `catches.json`.
4. **Only permissive licences** (Apache-2.0, MIT, BSD). Cite every open-source tool in `credits.json`.
5. **Nothing deleted without a backup and alican's yes.** Do not touch other people's branches.
6. **Public repos are not a transport.** phlasma-studio is public: no unreleased patterns, jackets, private designs or
   keys. Move private files over a private path or stop and report.
7. **Black backgrounds, textless art, text in HTML.** No cartoon or line-drawing art. The exploded cup-and-mold line
   drawing is banned everywhere.
8. **Git identity:** commits authored and committed as `Alican Rowe <357772129+alicanrowe@users.noreply.github.com>`,
   with no co-author, session or "generated with" lines.
9. Never render on the Mac. Tower first; requested jobs go before background improvement work.

## First hour for a new model
1. `pip install -e .[cad]` then `python -m pytest tests -q`. Note what fails before you change anything.
2. Read `phlasma/cad/LESSONS.md` and `catches.json`: that is what the checks are for.
3. Pick the top unblocked item in [BACKLOG.md](BACKLOG.md). One change, one check that would have caught it, one PR.
