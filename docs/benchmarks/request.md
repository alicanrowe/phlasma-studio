# Plain request to verified part (`phlasma cad make`): blind results, 1 Jan 2027

Simulation only, nothing built.

**Method.** Requests were written by an agent that never saw the code, and hashed before the runs (`tests/request/HELDOUT*_SHA256`). Each set has 60 requests: 45 that can be made, 8 impossible
or contradictory, 7 vague or not one rigid part. `tools/score_requests.py` re-opens the delivered STEP, measures what the sentence asked for and runs its own simple FEA on loaded parts; it does not
trust the tool's own rows. The same agent wrote the requests and the scorer. The outside readings (spec and facts, two separate readers) were written by Claude agents that saw only the prompts.

| Run | Commit | Reader | Parts right | Bad requests turned down | Verified but wrong |
|---|---|---|---|---|---|
| Set 1, blind | 65d1b89 | built-in parser | 0 of 45 | 15 of 15 | 0 of 0 |
| Set 1, no longer blind, before fixes | adf3dcc | outside, first answer | 28 of 45 | 15 of 15 | 0 of 28 |
| **Set 2, blind** | 9c8b05e | outside, **first answer** | **38 of 45** (84 %, 95 % interval 71 to 92 %) | 15 of 15 | 0 of 38 (interval 0 to 9 %) |
| Set 2, one retry on the 7 misses | 9c8b05e | outside, second answer from the tool's feedback | 43 of 45 | | 0 of 43 |
| **Set 3, blind** | dff59d3 | outside, **first answer** | **33 of 45** (73 %, 95 % interval 59 to 84 %) | 15 of 15 | 0 of 33 |
| Set 3, one retry on the 12 misses and 2 impossible requests | dff59d3 | outside, second answer from the tool's feedback | 37 of 45 | 15 of 15 | 0 of 37 |
| Set 3, same answers, no longer blind, after fixes to the fact checks | RERUN | outside, second answer | TOTAL of 45 | 15 of 15 | 0 of TOTAL |

Sets 2 and 3 together, blind, first answer: 71 of 90 (79 %, interval 69 to 86 %).

The adf3dcc row first scored 27 right and 1 wrong; the wrong one was a scorer fault (a 0.5 mm fillet shortened a measured length), fixed before set 2 was run.
For the retry, one agent wrote all seven second shape answers in one session, so those were not fully separate conversations.

**Still missed in set 2.** g15: the second answer left a load the judge could not compare. g41: a three-slide tray where the two readings disagree about a recess size.

**Missed in set 3 after the retry.** Of the 8, seven were at least partly our checks: no way to count a hole that a slot opens (k30) or a groove all round (k43), to find a hole with two flats (k13), to name a level load (k19) or one
square to a star held at its tips (k16), "may bend 4 mm" read as sheet bending (k15), and the sine of a slanted load called an invented number (k11). Six of these are fixed; "horizontal" and "up" are new words for the facts reader,
so k19 needs a new reading. k13 and k15 then fail for other reasons: strength not reached within the search, and hole positions that do not match the request. k41: a snap clip with a wall thinned to nothing, not looked into.

**Limits.** The built-in parser alone (no language model) handles only simple wording. `phlasma/router/part_reader.py`, which asks a model through the router, has been tested against a fake server only; the run with a local model is still to come. Bolted ends count
as clamped in the scorer. Not modelled: fatigue, impact, creep, buckling, preload. The winner is the lightest design found, not a proven minimum. Searches take about 30 s to 5 min, fully specified parts about 10 s.
