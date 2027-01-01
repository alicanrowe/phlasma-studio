"""bom_v6.csv: every bought part, screw, nut, insert and consumable, and every made part, with supplier, price, price date and how sure the price is.
Three sources. tools/bom_parts.csv: bought parts, by hand, with live prices. The CAD's own bom_v4.csv: only its joint screw, nut and insert rows. The package's
cut, CNC and print files with their counts from the model and prices from tools/made_prices.csv. Counts are checked against the model; a screw size that
differs is corrected to the model and said so, anything else is a failure."""
import csv, json, math, re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEAD = ["group", "item", "qty", "supplier", "part", "unit_usd", "order_qty", "order_note", "total_usd", "basis", "confidence", "price_date", "stock", "link", "note"]
SURE = {"listed": "price read on the seller's page", "seen": "price seen in a search result or on an earlier day, not confirmed", "est.": "estimate, nobody has quoted it", "quote": "old quote, for an earlier shape: quote again"}
SCREW = {2: .12, 2.5: .12, 3: .12, 4: .15, 5: .22, 6: .35}
JOINT = ("Joint screws", "Joint nuts", "Joint inserts")


def pack(q):
    """a few spare, in tens"""
    return int(math.ceil((q + max(2, q * .05)) / 10) * 10)


def row(group, item, qty, supplier, part, unit, oq=None, on="", basis="est.", date="", stock="", link="", note=""):
    oq = qty if oq is None else oq
    return dict(group=group, item=item, qty=qty, supplier=supplier, part=part, unit_usd=unit, order_qty=oq, order_note=on, total_usd=round(float(unit) * oq, 2), basis=basis, confidence=SURE[basis], price_date=date, stock=stock, link=link, note=note)


def sizes(M, rows):
    c = Counter()
    for r in rows:
        for k, n in M._screw_rows(r["item"], r["qty"]): c[k] += n
    return c


# The manifest's own table of row names is older than three rows here. Each of them is tied to exactly its part; the counts are still compared by rule 15.
TIES = [(r"\(X shift\)$", r"^X stepper\|"), (r"^Z motor: NEMA 17", r"^Z stepper\|"), (r"^Vertical reed type.*float", r"^(water|sump) float switch\|"), (r"^M1\.2 horn screws", r"^M1\.2 horn screws")]


def tie(asm):
    """Point these rows at their own part in the model. A row or a part that is not there is left for rule 15 to report"""
    for r in asm.bom:
        m = next((b for a, b in TIES if re.search(a, r["item"])), None)
        if m: r.pop("not_modelled", None); r["match"] = m
    return asm


def make(cad, stage, asm, M, prints):
    fails, notes, rows = [], [], []
    drill = (stage / "DRILL_AND_TAP.md").read_text()
    names = " ".join(p.id for p in asm.parts)
    for r in csv.DictReader(open(HERE / "bom_parts.csv")):
        if r["item"].startswith("Screws for the NEMA 23") and re.search(r"M\d[^ ]* #\d+ \[[^\]]*NEMA 23", names):
            notes.append("BOM: the NEMA 23's screws are in the model now, the hand row was left out"); continue
        rows.append(row(r["group"], r["item"], int(r["qty"]), r["supplier"], r["part"], float(r["unit_usd"]), int(r["order_qty"]), r["order_note"], r["basis"], r["price_date"], r["stock"], r["link"], r["note"]))
    for r in csv.DictReader(open(cad / "bom_v4.csv")):
        if r["group"].startswith(JOINT):
            q = int(r["qty"]); m = float(re.match(r"M([\d.]+)", r["item"])[1]); ins = "insert" in r["item"]; nut = "nut" in r["item"]
            u = .18 if ins else .05 if nut else SCREW[m]
            rows.append(row("Joint hardware", r["item"].replace(" (see DRILL_AND_TAP.md)", "").replace(", brass, 4.0 printed hole", ", brass, 5.7 long, for a 4.0 printed hole (ruthex M3 x 5.7)").replace(", brass, 5.6 printed hole", ", brass, 8.1 long, for a 5.6 printed hole (ruthex M4 x 8.1)"),
                            q, "McMaster-Carr / any", "brass" if ins else "A2 stainless", u, pack(q), "in tens, with spares"))
    # screws: the model has the last word
    model = Counter(p.name.split(" #")[0] for p in asm.parts if p.kind == "fastener" and re.fullmatch(r"M[\d.]+(x\d+| nut)", p.name.split(" #")[0]))
    have = sizes(M, rows)
    for k in sorted(set(model) | set(have)):
        d = model[k] - have[k]
        if d > 0:
            m = re.match(r"M([\d.]+)(?:x(\d+))?", k)
            rows.append(row("Joint hardware", f"M{m[1]} x {m[2]} socket head (added from the model's count)" if m[2] else f"M{m[1]} hex nut (added from the model's count)", d, "McMaster-Carr / any", "A2 stainless", SCREW.get(float(m[1]), .2) if m[2] else .05, pack(d), "in tens, with spares", note="type of head: see DRILL_AND_TAP.md"))
            notes.append(f"BOM: {d} x {k} added, the model has {model[k]}")
        for r in rows if d < 0 else []:
            s = M._screw_rows(r["item"], r["qty"])
            if d < 0 and len(s) == 1 and s[0][0] == k and not re.search(r"washer|\+", r["item"]) and r["group"] != "Joint hardware":
                cut = min(-d, r["qty"]); r["qty"] -= cut; r["order_qty"] = r["qty"]; r["total_usd"] = round(r["unit_usd"] * r["qty"], 2); d += cut
                notes.append(f"BOM: {cut} x {k} taken off '{r['item'][:50]}', the model has {model[k]}")
        if d < 0: fails.append(f"BOM: {-d} more {k} than the model has")
    rows = [r for r in rows if r["qty"]]
    # made parts
    price = {r["file"]: r for r in csv.DictReader(open(HERE / "made_prices.csv"))}
    count = Counter(p.file for p in asm.parts if p.file and p.kind in ("made", "printed"))
    cl = {Path(r["file"]).name: r for r in json.load(open(cad / "cut" / "cut_list.json"))}
    for f in sorted((stage / "scs").glob("*.dxf")):
        stem = re.sub(r"_(304_)?\d\.\d+in$", "", f.stem); inch = re.search(r"_(\d\.\d+)in$", f.stem)[1]; q = count[f"scs/{f.name}"]
        c = cl.get(f.name)
        if c and c["qty"] != q: fails.append(f"scs/{f.name}: cut list says {c['qty']}, the model has {q}")
        if not q: fails.append(f"scs/{f.name}: no part in the model is made from it")
        p = price.get(stem)
        if p is None: fails.append(f"scs/{f.name}: no price in tools/made_prices.csv"); p = dict(unit_usd=0, basis="no price")
        mat = c["material"] if c else "304 stainless, four 90 degree bends" if stem == "stone_pan" else "5052-H32 aluminium, bent"
        rows.append(row("SendCutSend", f"{stem.replace('_', ' ')}, {mat} {inch} in" + (f" ({c['size_mm'][0]:.0f} x {c['size_mm'][1]:.0f} mm)" if c else ""), q, "SendCutSend", f"scs/{f.name}", float(p["unit_usd"]), basis="quote" if "quote of" in p["basis"] else "est.", date="2026-12-03" if "quote of" in p["basis"] else "", link="https://sendcutsend.com", note=p["basis"]))
    fin = [r for r in rows if r["group"] == "SendCutSend"]
    rows.append(row("SendCutSend", "Black anodise on the frame plates (optional; the base and uprights are over their 23 x 23 in limit)", 1, "SendCutSend", "finish", 120, note="optional. Anodise adds about 0.01 to 0.02 mm a side: mask or ream the bearing seats after", link="https://sendcutsend.com/services/anodizing/"))
    for f in sorted((stage / "cnc").glob("*.step")):
        q = count[f"cnc/{f.name}"]; p = price.get(f.stem)
        if q != 1: fails.append(f"cnc/{f.name}: the model has {q}, the request says 1")
        if p is None: fails.append(f"cnc/{f.name}: no price in tools/made_prices.csv"); p = dict(unit_usd=0, basis="no price")
        mat = next((r["material"] for r in json.load(open(cad / "parts_list.json")) if r["file"] == f"cnc/{f.name}"), "?")
        rows.append(row("CNC", f"{f.stem.replace('_', ' ')}, {mat}", q, "CNC shop (Xometry, PCBWay CNC)", f"cnc/{f.name}", float(p["unit_usd"]), note=p["basis"]))
    need = sum(r[1] * r[9] for r in prints)
    spool = math.ceil(need * 1.25 / 1000)
    rows.append(row("Printed", f"PETG or ASA filament, 1 kg ({sum(r[1] for r in prints)} prints weigh {need / 1000:.2f} kg; a quarter extra)", spool, "any", "ASA where water lands, PETG elsewhere", 22))
    for r in prints:
        n = count[f"print/{r[0]}"]
        if r[1] != n and not (r[0].startswith("projection_jig") and not n): fails.append(f"print/{r[0]}: list says {r[1]}, the model has {n}")
    # nothing of the lanes may get lost: every part number their change files name has to be in the BOM
    text = " ".join(r["item"] + " " + r["part"] for r in rows)
    for k in json.load(open(HERE / "bom_must.json")):
        if not re.search(k["find"], text, re.I): fails.append(f"BOM: {k['what']} is missing ({k['from']})")
    with open(stage / "bom_v6.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, HEAD, lineterminator="\n"); w.writeheader(); w.writerows(rows)
    by = defaultdict(float); ba = defaultdict(float)
    for r in rows:
        by[re.split(r" / | \(", r["supplier"])[0] if not r["supplier"].startswith("CNC") else "CNC shop"] += r["total_usd"]; ba[r["basis"]] += r["total_usd"]
    tot = dict(total_usd=round(sum(r["total_usd"] for r in rows), 2), rows=len(rows), without="shipping, tax, duty; printer, laser and hand tools you own; chisels", by_supplier={k: round(v, 2) for k, v in sorted(by.items(), key=lambda x: -x[1])},
               by_basis={k: round(v, 2) for k, v in ba.items()}, what_basis_means=SURE, out_of_stock=[r["item"] for r in rows if "OUT OF STOCK" in r["stock"]])
    (stage / "bom_v6_total.json").write_text(json.dumps(tot, indent=1) + "\n")
    return dict(rows=rows, total=tot, fails=fails, notes=notes)
