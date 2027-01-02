"""The rule for screw and bolt holes in a blind test set, and the check that a set keeps it. Settled 2 January 2027, before set 9 was written; docs/benchmarks/exam-rules.md says why.

  python tools/exam_rules.py SET.json        lists every hole limit that breaks the rule, by id and name only (no request text is printed); exit code 1 when there is one
  python tools/exam_rules.py --table         the limits

A fact about a hole for a named screw carries  "for": "M10"  (or "1/4", "#8", "10 mm"), and "fit": "close" | "normal" | "loose" when the request's own words ask for one. Its range is then the
one of this table, neither tighter nor wider. Metric: ISO 273:1979, read in its identical Indian edition IS 1821:1987 (law.resource.org/pub/in/bis/S01/is.1821.1987.pdf). Inch, and the
tolerance on the widest hole: ASME B18.2.8-1999 (R2017), Tables 1a and 2a in Machinery's Handbook 31, pp. 1741 and 1742 (online.flippingbook.com/view/954046886/284)."""
import json, re, sys

# mm: fine, medium, coarse of ISO 273, each with its largest size in ASME B18.2.8 (H12, H13, H14)
METRIC = {1.6: ((1.7, 1.8), (1.8, 1.94), (2.0, 2.25)), 2: ((2.2, 2.3), (2.4, 2.54), (2.6, 2.85)), 2.5: ((2.7, 2.8), (2.9, 3.04), (3.1, 3.4)), 3: ((3.2, 3.32), (3.4, 3.58), (3.6, 3.9)),
          4: ((4.3, 4.42), (4.5, 4.68), (4.8, 5.1)), 5: ((5.3, 5.42), (5.5, 5.68), (5.8, 6.1)), 6: ((6.4, 6.55), (6.6, 6.82), (7.0, 7.36)), 8: ((8.4, 8.55), (9.0, 9.22), (10.0, 10.36)),
          10: ((10.5, 10.68), (11.0, 11.27), (12.0, 12.43)), 12: ((13.0, 13.18), (13.5, 13.77), (14.5, 14.93)), 14: ((15.0, 15.18), (15.5, 15.77), (16.5, 16.93)),
          16: ((17.0, 17.18), (17.5, 17.77), (18.5, 19.02)), 20: ((21.0, 21.21), (22.0, 22.33), (24.0, 24.52)), 24: ((25.0, 25.21), (26.0, 26.33), (28.0, 28.52))}
# inch: close, normal, loose
INCH = {"#2": (.086, (.094, .098), (.102, .108), (.116, .126)), "#4": (.112, (.120, .124), (.128, .135), (.144, .156)), "#5": (.125, (.141, .146), (.156, .163), (.172, .184)),
        "#6": (.138, (.154, .159), (.170, .177), (.185, .197)), "#8": (.164, (.180, .185), (.196, .203), (.213, .225)), "#10": (.190, (.206, .211), (.221, .228), (.238, .250)),
        "1/4": (.25, (.266, .272), (.281, .290), (.297, .311)), "5/16": (.3125, (.328, .334), (.344, .354), (.359, .373)), "3/8": (.375, (.391, .397), (.406, .416), (.422, .438)),
        "7/16": (.4375, (.453, .460), (.469, .479), (.484, .500)), "1/2": (.5, (.531, .538), (.562, .572), (.609, .625)), "5/8": (.625, (.656, .663), (.688, .698), (.734, .754)),
        "3/4": (.75, (.781, .789), (.812, .824), (.906, .926)), "7/8": (.875, (.906, .914), (.938, .950), (1.031, 1.051)), "1": (1.0, (1.031, 1.039), (1.094, 1.106), (1.156, 1.181))}
ROOM = 0.07         # mm over the screw's own size: the tightest hole that still counts as one the screw goes through. OUR CHOICE: the standard's tightest is a recommendation, and a smaller hole is not wrong while the screw passes
SLACK = 0.02        # mm of rounding allowed between a set's number and the table's
FIT = {"close": 0, "normal": 1, "loose": 2}


def limits(screw, fit=None):
    """(smallest, largest) hole in mm for a screw named in a request"""
    w = re.sub(r"\s|\"|inch|in$|mm$", "", str(screw).strip().lower()).replace("no.", "#")
    if w.startswith(("#",)) or "/" in w or w == "1":
        d, *rows = INCH[w]
        d, rows = d * 25.4, [(a * 25.4, b * 25.4) for a, b in rows]
    else:
        d = float(w.removeprefix("m"))
        rows = METRIC[int(d) if d == int(d) else d]
    lo = d + ROOM if fit in (None, "close") else rows[FIT[fit]][0]
    return round(lo, 2), round(rows[2 if fit is None else FIT[fit]][1], 2)


_SCREW = re.compile(r"\bm(?:1\.6|2\.5|2|3|4|5|6|8|10|12|14|16|20|24)\b(?! ?(?:x [\d.]+ )?(?:tap|thread))|(?:#\d+|\b\d/\d+|\b\d+ ?mm)(?: ?(?:in|inch|\"))? (?:[a-z]+ )?(?:bolts?|screws?|lags?|cap screws?|studs?)\b", re.I)


def broken(entry):
    """what in one entry breaks the rule, without its words"""
    out, held, ranges = [], 0, []
    for i, f in enumerate(entry.get("facts") or []):
        if "for" in f:
            held += 1
            try:
                want = limits(f["for"], f.get("fit"))
            except (KeyError, ValueError):
                out.append(f"fact {i}: no table for {f['for']!r}")
                continue
            got = f.get("d") if f["k"] in ("holes", "pattern") else None
            if not isinstance(got, list) or any(g is None or abs(g - w) > SLACK for g, w in zip(got, want)):
                out.append(f"fact {i} ({f['k']}): range for {f['for']} is {list(want)}, not {got}")
            else:
                ranges.append((want, f["for"], got))
    def inside(r, where):
        for want, name, got in ranges:
            if isinstance(r, list) and len(r) == 2 and None not in r and want[0] - 0.5 < r[0] and r[1] < want[1] + 0.5 and r[0] < want[1] and r != got:
                out.append(f"{where}: {r} names the holes for {name}, whose range is {got}")
    for i, f in enumerate(entry.get("facts") or []):
        if "for" not in f:
            for k in ("d", "holes", "a", "b"):
                if not (f["k"] == "holes" and k == "d"):
                    inside(f.get(k), f"fact {i} ({f['k']}.{k})")
    if not held and entry.get("expect") == "part" and _SCREW.search(entry.get("text") or "") and any(f["k"] == "holes" for f in entry.get("facts") or []):
        out.append("ASK: the request names a screw and no hole fact says \"for\"; add it, or add \"no_screw_hole\": \"why\" to the entry (a tapped hole, a stated hole size)") if not entry.get("no_screw_hole") else None
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--table"]:
        for s in [*(f"M{k:g}" for k in METRIC), *INCH]:
            print(f"{s:6}", *(f"{n}: {limits(s, f)[0]:g} to {limits(s, f)[1]:g}" for n, f in (("any fit", None), ("close", "close"), ("normal", "normal"), ("loose", "loose"))), sep="   ")
        return 0
    bad = {e["id"]: b for e in json.load(open(argv[0])) if (b := broken(e))}
    for k, v in bad.items():
        print(k, *v, sep="\n   ")
    print(f"{len(bad)} entries break the rule")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
