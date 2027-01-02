# Rules for writing a blind test set

Written 2 January 2027, before set 9 was made. `tools/exam_rules.py` holds the tables and checks a set against them without printing a request.

## Holes for screws and bolts

**What went wrong.** Twice a part was called wrong because of the limit one writer chose for a bolt hole. In set 8 the request said "holes for 10 mm bolts" and nothing tighter; the exam allowed 10.0 to
10.9 mm and the program drilled 11.0. In set 6 (r15) a "1/4 in bolt hole" was allowed 6.3 to 6.7 mm. Writers had been given one example (M6, 6.3 to 7.2 mm) and made up the rest, so the same M8 hole was allowed up to
9.5 mm in one set and 10.2 in another.

**What the standard says.** ISO 273:1979 (confirmed by ISO in 2024; table read in the identical IS 1821:1987) gives M10 a hole of 10.5 mm in the fine series, 11 in the medium and 12 in the coarse. So 11.0 is the ordinary
hole for an M10 bolt and the 10.9 limit was below it. For inch sizes the table is ASME B18.2.8-1999 (R2017), read in Machinery's Handbook 31, p. 1741: for 1/4 in close 0.266 to 0.272, normal 0.281 to 0.290, loose 0.297 to
0.311 in. So 6.7 mm in r15 shut out even most of the close class.

**The rule from set 9 on.**

1. A hole for a named screw or bolt passes from 0.07 mm over the screw's own size to the largest hole of the standard's loose (coarse) class. For M10 that is 10.07 to 12.43 mm. `python tools/exam_rules.py --table` lists all.
2. The range is tighter only when the request's own words ask for it: "close fit", "normal clearance", "loose". Then it is that class's range.
3. A hole whose size the request states is that size, not a clearance hole, also when a screw is named beside it.
4. Each such fact names its screw (`"for": "M10"`, and `"fit"` where rule 2 applies), and the set is checked by `tools/exam_rules.py` before it is hashed.

The lower limit is our choice, not the standard's: a tighter hole than the fine series is poor advice and still lets the bolt through.

**Scores already reported stay as they are.** Set 8 keeps its one wrong part (v01) and set 6 its r15, though both would pass under this rule.

## Every other limit

Each fact quotes the words of the request that fix it (`"words"`). A limit no words fix is not a fact.

## How large a set must be

Old and new code answer the same requests, so what counts is the requests only one of them gets right (sign test, two-sided, 5 %, 80 % chance of seeing the gain). In set 8 that was 18 of 90, a fifth. Parts needed:

| Real gain in first answers | a fifth of the requests differ (each code has its own readings) | a tenth differ (both codes get the same readings) |
|---|---|---|
| 4 points | 979 | 488 |
| 5 points | 626 | 312 |
| 6 points | 434 | 216 |
| 8 points | 243 | 120 |
| 10 points | 155 | 76 |

Set 8 measured a gain of 4 points with 90 parts, which could only have shown a gain of about 13. Set 9 has 360 parts that can be made.

## Plan for set 9, fixed before the set was written

- 408 requests: 360 that can be made, 24 impossible, 24 to turn down, by 12 writers who see neither the code nor each other.
- Main question: the new code against 344978c5 (the code before set 7's misses were worked on), each with its own fresh readings, first answers only. 360 parts show a gain of about 7 points.
- Second question: the new code against 9bfcb01d (the code measured blind on set 8), both on the same readings. 360 parts show a gain of about 5 points if a tenth differ.
- A second answer is allowed once, for the new code only, and is counted apart.
- The code is frozen before anyone who works on it reads the set.
