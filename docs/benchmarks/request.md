# Plain request to verified part (`phlasma cad make`): blind results, 1 and 2 Jan 2027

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
| Set 3, same answers, no longer blind, after fixes to the fact checks | 31481e5 | outside, second answer | 41 of 45 | 15 of 15 | 0 of 41 |
| **Set 4, blind** | 5e62528 | outside, **first answer** | **32 of 45** (71 %, 95 % interval 57 to 82 %) | 15 of 15 | 0 of 32 |
| Set 4, one retry on the 13 misses and 2 impossible requests | 5e62528 | outside, second answer from the tool's feedback | 36 of 45 (80 %, interval 66 to 89 %) | 15 of 15 | 0 of 36 |
| Set 4, first answers again, no longer blind, after fixes to the fact checks | the commit that adds this line | outside, first answer | 41 of 45 | 15 of 15 | 0 of 41 |
| **Set 5, blind** | c943a13 | outside, **first answer** | **35 of 45** (78 %, 95 % interval 64 to 88 %) | 15 of 15 | 0 of 35 |
| Set 5, one retry on the 10 misses and 2 impossible requests | c943a13 | outside, second answer from the tool's feedback | 39 of 45 (87 %, interval 74 to 94 %) | 15 of 15 | 0 of 39 |
| Set 5, first answers again, no longer blind, after the fixes below | the commit that adds this line | outside, first answer | 43 of 45 | 15 of 15 | 0 of 43 |

Sets 2 to 5 together, blind, first answer: 138 of 180 (77 %, interval 70 to 82 %). Each set was written by a new agent and run on newer code, so the sets are not equally hard.

**Set 4 shows no gain.** Before it, 5e62528 added round plates and a search that moves the sizes the reader guessed (never the ones the request states) when a guess is what fails. On the old requests that search repaired several
misses; in set 4 it rescued none. The first-answer rate is inside the spread of the earlier sets, so neither change can be said to have raised it.

The adf3dcc row first scored 27 right and 1 wrong; the wrong one was a scorer fault (a 0.5 mm fillet shortened a measured length), fixed before set 2 was run.
For the retry, one agent wrote all seven second shape answers in one session, so those were not fully separate conversations.

**Still missed in set 2.** g15: the second answer left a load the judge could not compare. g41: a three-slide tray where the two readings disagree about a recess size.

**Missed in set 3 after the retry.** Of the 8, seven were at least partly our checks: no way to count a hole that a slot opens (k30) or a groove all round (k43), to find a hole with two flats (k13), to name a level load (k19) or one
square to a star held at its tips (k16), "may bend 4 mm" read as sheet bending (k15), and the sine of a slanted load called an invented number (k11). Six of these are fixed; "horizontal" and "up" are new words for the facts reader,
so k19 needs a new reading. k13 and k15 then fail for other reasons: strength not reached within the search, and hole positions that do not match the request. k41: a snap clip with a wall thinned to nothing, not looked into.

**Missed in set 4, first answer (13).** The checks that hold the part against the readings refused it in ten: no distance found to a tapped or D-shaped hole (m04, m17), a flat-walled pocket with a smaller hole in its floor counted as having no
floor (m37), a count of eight holes demanded from each of two patterns of four (m23), the height of a bent lip measured on its flat (m33, and m15, where the FEA also did not converge), a load along the line of holes refused (m16), a height read as the overall
height (m09, which also had holes too near a bend), pounds and sixteenths of an inch called invented numbers (m12), and a slot without a size (m42). The other three: strength and sag (m21), edge distance (m05), mesh convergence (m06). Retry mended m05, m06, m12 and m42. m21 then
built, but its STL had open edges, so it was not delivered.

**Fixed afterwards**, so set 4 is used up: a distance to a tapped or D-shaped hole, the depth of a pocket with a pierced floor, two hole patterns of one size, the height of a folded lip, a load along a row of holes, pounds and inch
fractions in limits, slots without a size (now listed as not checked), a direct solve for thin sheet parts, and an STL made from the STEP when the fused solid does not close. Each new check has a test with the right part beside a wrong one
that must still fail. Left: m05, m06, m09 and m21. The older sets with the same code and their first answers: set 2 43 of 45, set 3 41 of 45, all 30 bad requests refused, no wrong parts.

**Set 5** ran on the code with set 4's fixes. 78 % against 71 % is within what chance gives on 45 parts, so it does not show that those fixes help on new requests: each set finds new wordings and shapes. Missed on the first answer: a hole that
runs into another counted as not blind (n40); the distance to a slot's floor measured to its middle (n13) and to a hex opening not found (n10, which also had a push of 100 lb taken for a hanging weight); the floor's push on a caster
refused because it points up (n01); "right angles" and "for 10 mm magnets" not accepted as 90 degrees and a 10 to 11 mm hole (n27, n36); square box tubes judged as if laser cut from flat sheet (n05, n09); an outside thread (n30); and
strength not reached with the arm width the reader guessed (n07). All but n07 are fixed. n30 still counts as missed above, because its reader was told that outside threads are not supported; with the new prompt a stud is a plain round that the
drawing says to thread. The older sets with the same code and first answers: set 2 43 of 45, set 3 41 of 45, set 4 42 of 45, all bad requests refused, no wrong parts. In set 3, k06 had been lost to a newer rule on main that starts a bracket with a taller wall leg; where the request limits the mass it now starts lower, and k06, rerun alone, passes again.

**Limits.** The built-in parser alone (no language model) handles only simple wording. `phlasma/router/part_reader.py`, which asks a model through the router, has been tested against a fake server only; the run with a local model is still to come. Bolted ends count
as clamped in the scorer. Not modelled: fatigue, impact, creep, buckling, preload. The winner is the lightest design found, not a proven minimum. Searches take about 30 s to 5 min, fully specified parts about 10 s.
