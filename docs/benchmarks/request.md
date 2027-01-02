# Plain request to verified part (`phlasma cad make`): blind results, 1 and 2 Jan 2027

Simulation only, nothing built.

Limits for screw holes, the size of a set and the plan for set 9: [exam-rules.md](exam-rules.md). The sets before it used limits each writer chose; two of the parts called wrong (r15 in set 6, v01 in set 8) have ordinary holes
by the standard, and the scores stand as reported.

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
| Set 6 (120 requests), blind, **code before the practice round** | 6d247dd | outside, **first answer** | 61 of 90 (68 %, 95 % interval 58 to 76 %) | 30 of 30 | 1 of 62 |
| **Set 6, blind, code after it** | b31de2d | outside, **first answer** | **72 of 90** (80 %, 95 % interval 71 to 87 %) | 30 of 30 | **2 of 74** |
| Set 6, one retry on the 16 misses | b31de2d | outside, second answer from the tool's feedback | 77 of 90 (86 %, interval 77 to 91 %) | 30 of 30 | 2 of 79 |
| Set 6, first answers again, no longer blind, after the fixes below | the commit that adds this line | outside, first answer | 85 of 90 | 30 of 30 | 1 of 86 (r15) |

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

**Set 6 and the practice round before it.** Four sets had given 71 to 84 % with no trend, so mending each set's own misses did not carry over. This time 160 practice requests were written first and split in two. The misses of one half were read,
grouped by cause and mended; of the other half only the total was looked at until that was done, and it went from 39 to 46 of 64, so the mends carried over in part. Then a new agent wrote set 6, 120 requests, hashed before any run. The old and the new
code each got fresh readers with their own prompts. On the same 90 makeable requests the new code is right on 13 that the old one missed and misses 2 that the old one had (sign test, p = 0.007). The gain is shown against the old code on this set;
80 % by itself lies inside the spread of the older sets.

Two delivered parts were wrong. q12 asked for 6082 aluminium and came out in 6061: a rule added in the practice round let an aluminium number without a record stand for the whole family. That rule is gone, 6082, 6063 and printed ASA have records of their own, and a
grade that is not on record ("aluminium 2024", "S275 steel", "spring steel") is refused, never swapped. r15 asked for holes for 1/4 in bolts and got 6.858 mm where the exam allows up to 6.7; both codes did it, and ASME B18.2.8 runs from 6.53 mm (close) to 7.90 (loose),
so the exam may be too strict, but it counts as wrong. Before the new run one score line of r15 from the old run and one reader's remark on r21 had been seen; nothing was changed because of either.

Missed on the first answer (16): a slot's start measured to its middle (p01), holes in line in two cheeks taken for one (p02), a finger notch hiding the end of a pocket (p21), "#8" read as 8 mm (p22), a hex pocket whose flats the drawing does not size (p33), a through
hole 20 diameters long (p37), copies of a radial hole whose volumes differ by 0.3 to 2 % in the kernel (q13, r22), a rounded corner the reader added where no edge was (q24), "no holes" (q22), a rim of 0.8 mm read from facets as 0.72 (q22), a weight that hangs from a handle (r10), "60 in depth"
and "the last inch" (r13, p23), "give or take 50 g" (p19), the legs of a 135 degree strip (r16), and ASA (r21). All but p33 and r13 (the stress at its bend does not settle) are mended, so set 6 is used up. Each mend has a test with a wrong part beside the right one
(`tests/request/test_carry_over*.py`).

With the final code and the first answers the 160 practice requests give 116 of 128 parts right, 32 of 32 bad requests refused and no wrong parts. The code of the blind run gave 119, but three of those (c01, c10, d11) asked for 6082 and were made in 6061, which the practice exam let through;
their readers' prompt had no 6082, so they are now refused.

**Set 7 (2 Jan): is anything asked for quietly swapped or dropped?** Before it, a drop test: 70 ordinary wishes (finish, temper, grade, thread, tolerance, quantity, use) were added to old requests while both readings were kept as if they had missed them. 46 vanished without a word. The
readers' prompt itself told them to take a weaker listed grade when the named one was missing, and 316L was judged with the strength of 316 (205 MPa; its own minimum is 170). `words.py` now reads the request a third time, by rule and without a model, and holds the finished part against it: a part of another grade,
temper, filling or thread pitch is stopped, every other wish is listed with what became of it and written on the drawing, screw holes state their clearance class (ISO 273, ASME B18.2.8), and words nothing acts on are listed. In the same drop test none of the 70 vanish.

Set 7 has 120 new requests by three separate writers (90 parts, 15 impossible, 15 to refuse); 54 of the parts carry 107 such wishes. Hashed before any run. Each code got its own spec readers; the facts prompt had not changed, so both used the same facts readings.

| Code, first answers | Parts right | Bad requests turned down | Verified but wrong | Named material swapped | Wishes of finished parts on the drawing |
|---|---|---|---|---|---|
| main before this (ea4751c), blind | 62 of 90 | 30 of 30 | 1 of 63 | 3 (naval brass, oil filled nylon, sintered bronze) | 25 of 73 |
| **this round (a980553d), blind** | **59 of 90** (66 %, 95 % interval 55 to 75 %) | 30 of 30 | 0 of 59 | **0** | 43 of 63 |
| the same after one retry on 25 | 62 of 90 | 29 of 30 | 1 of 63 | 0 | |
| after mending, no longer blind | 64 of 90 | 30 of 30 | 0 of 64 | 0 | 62 of 70 |

The score of parts did not go up, and it should not have: the scorer's facts name only the material's family, so it counts the three swapped parts as right. 11 requests name a material with no record here (O1, S2, spring and tool steel, copper, glass filled nylon and ASA, and the three above) and are refused, which the scorer
counts as missed. Of the other 79 the blind run made 59 (75 %). With good readers the old code did mention all its wishes somewhere in the report, mostly among the reader's assumptions; the new one left one unsaid ("it must go in by hand but not rattle", which the reader had put in its notes). So on real readings
the gain is the swaps, the drawing and the wrong part, not the silence of the drop test.

What went wrong: two parts were refused by the new thread check though their insert was described right (s16, u22). The retry let two wrong results through. t27, "four M8 clearance holes, 90 high x 60 wide": the exam means the spacing, both readings took the plate (the old code delivered the same); it can be read both ways, so the part now
carries a warning that says which was taken. t39, a gear with a "keyed bore" of no stated size, came out with a guessed 20 mm; a bore, pin or shaft hole without a size is now asked for. Everyday wordings the rules did not know ("opposite hand", "under 60 euro", "stamp a G") were added. Still missed: a gap between two pegs (s03), three holes along
each of two edges (s10), a vee's mouth (t06), windows given by angle (t09), walls of an open cup (t13), the angle between two arms (u20), the depth of round seats (u27).

The older requests with this code and their first answers: set 6, 84 of 90 (q03 is lost because its reader gave 316 for 316L); practice, 117 of 128 (c08 is lost to main's stricter look at deep inside corners, c17 and d37 are won); all 62 bad requests refused; one wrong part, r15, as before.

**Set 8 (2 Jan): more materials, and what the checks could not measure.** Of the 90 parts of set 7, 11 were refused for want of material data and 9 were right parts that the fact check could not measure. So 163 sourced records were added (39 before; `matdb_more.py`, each with its data sheet, 145 read and the rest from
search extracts), and the checks were mended against known right and wrong parts of set 7, with the readers' facts: right ones turned down fell from 12 to 1 of 90, wrong ones caught went from 75 to 76 of 90. New facts: `centred`, and half round grooves. Three new writers then wrote 120 requests (90 parts, 15 impossible, 15 to refuse), hashed
before the code was changed (`tests/request/HELDOUT8_SHA256`). Each code got its own fresh readers, 18 agents each.

| Code | Parts right | Bad requests turned down | Verified but wrong | Refused for want of material data |
|---|---|---|---|---|
| before (344978c5), first answers, blind | 60 of 90 | 30 of 30 | 0 of 60 | 10 |
| **this round (9bfcb01d), first answers, blind** | **64 of 90** (71 %, 95 % interval 61 to 80 %) | 30 of 30 | 1 of 65 | 1 |
| second answers on 30 that failed, 24 of them parts: alone | 12 of 24 | 6 of 6 | 0 of 12 | 1 |
| first and second together | **76 of 90** | 30 of 30 | 1 of 77 | 1 |
| after mending, first answers, no longer blind | 84 of 90 | 30 of 30 | 1 | 0 |

The new code is right on 11 parts the old one missed and misses 7 the old one had (sign test, p = 0.48), so this set does not show that the first-try score went up. The material data did what it was for; three of the seven losses came from it: "ABS" was taken for the printed record only, and a spec with ABS sheet was refused (x03, x06,
x22). No named material was swapped and no wish left unsaid, with either code.

The wrong part is v01, "holes for 10 mm bolts": 11.0 mm, ISO 273 medium; the exam allows 10 to 10.9. Like r15 in set 6 it may be the exam that is too strict, but it counts as wrong. The old code's reader happened to choose the close size, 10.5 mm.

Missed on the first answer (25): right parts the check could not measure (v16 a groove that splits a round's length, v18 a ball, v22 "10-32" read as one inch, v26 the lowest line of a cope, w03 two bores joined by a slit, w04 a taper told from the face, w12 holes along half a circle, x15 and v17 51CrV4 and 409 without a record,
w11 "wire EDM is fine" taken as a demand); walls the person gave called too thin (w22, x23); readings refused over a form (v03 and v08 lag screws, v06 a weight square to a bore, w27 "one percent", x01 initials); ABS (three); and the rest in the reading or the design (v11, w18, w19, x21, x30). All but the last group are mended. One mend went too
far and was taken out again: it let a "12 mm rope hole" be 12.5 mm (x30). Held against set 8's own 90 right and 90 wrong parts the check turned down 10 right ones before these mends.

Set 7 with this code and its first answers: 85 of 90, set 6 with the blind code 86 of 90 (its second answers), the one wrong part r15 as before. Both sets guided mends, so neither is a result.

**Limits.** The built-in parser alone (no language model) handles only simple wording. `phlasma/router/part_reader.py`, which asks a model through the router, has been tested against a fake server only; the run with a local model is still to come. Bolted ends count
as clamped in the scorer. Buckling is checked since 2 Jan, linear only (row `buckling (case)`, at least 2 or the safety factor asked for). Not modelled: fatigue, impact, creep, preload. The winner is the lightest design found, not a proven minimum. Searches take about 30 s to 5 min, fully specified parts about 10 s.
