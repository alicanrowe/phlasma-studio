"""The package's documents from tools/docs/*.md. In a template:
  {{s: pattern}}    the screws of every joint whose part names match, counted in the model, with key, torque and threadlocker. Every screw of the model has to
                    be asked for exactly once in BUILD.md, so a screw that the CAD gains or loses cannot be missing from the guide
  {{cfg: section.key}}  a value of firmware/printer.cfg        {{cur: stepper}}  a motor current        {{name}}  a table or number made here"""
import json, re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY = {"socket head": {2: "1.5", 2.5: "2", 3: "2.5", 4: "3", 5: "4", 6: "5"}, "countersunk": {3: "2", 4: "2.5", 5: "3", 6: "4"}, "set screw": {3: "1.5", 4: "2", 5: "2.5"}, "low head": {4: "2.5"}, "hex head": {5: "8"}}
JAW = .5                                                            # N m: 625 N on each jaw screw. 0.8 would press about 93 MPa on the 1 mm of plastic behind the insert (CAD, clamp_proof.py)
METAL = {2: .15, 2.5: .35, 3: .8, 4: 1.8, 5: 3.5, 6: 6.0}         # N m, A2-70 screw in tapped 6061 or a nut: ASSUMED, about half of what the screw stands
PLASTIC = {2: .1, 2.5: .2, 3: .4, 4: .8, 5: 1.5, 6: 2.5}         # printed part in the joint, tapped print or heat-set insert: ASSUMED


def tidy(s):
    return re.sub(r"\s+", " ", s.replace("|", " "))


def joints(asm):
    """[{parts, size, head, n, torque, lock, key, nut}] of the model's screws"""
    from phlasma.cad import build_ready as B
    kind = {p.name: p.kind for p in asm.parts}
    g = Counter()
    table, _ = B.fastener_table(asm)
    nutted = {r["part"].id for r in table if r["nut"]}
    for r in table:
        p = r["part"]; m = re.search(r"\[(.*)\]", p.id); size = p.name.split(" #")[0]
        if not m or not re.match(r"M[\d.]+x", size): continue
        t = r["s"]["type"]; d, L = re.match(r"M([\d.]+)x([\d.]+)", size).groups()
        low = bool(re.fullmatch(r"guide wedge \d( \+ moving jaw \d)?", m[1])); link = "safety screw" in p.id
        head = "hex head" if link else "low head" if low else "set screw" if t == "grub" else "countersunk" if t == "csk" else "socket head"
        names = m[1].split(" + ")
        soft = any(kind.get(x) == "printed" or x.startswith("heat-set") or "chain|end piece" in x for x in names)
        g[(m[1], float(d), L, head, soft, p.id in nutted)] += 1
    out = []
    for (parts, d, L, head, soft, nut), n in sorted(g.items()):
        q = JAW if head == "low head" else (PLASTIC if soft else METAL).get(d)
        out.append(dict(parts=tidy(parts), d=d, size=f"M{d:g} x {L}", head=head, n=n, nut=nut, torque=q, key=KEY[head].get(d, "?"), lock="" if soft else "Loctite 243", used=0))
    return out


def phrase(rs):
    """'8 x M4 x 20 socket head with nut (3 mm key, 1.8 N m, Loctite 243)'"""
    c = {}
    for r in rs: c.setdefault((r["size"], r["head"], r["nut"], r["key"], r["torque"], r["lock"]), [0])[0] += r["n"]
    return " and ".join(f"**{n[0]} x {s} {h}**{' with nut' if nut else ''} ({k} mm {'spanner' if h == 'hex head' else 'key'}, {q:g} N m{', ' + l if l else ''})" for (s, h, nut, k, q, l), n in c.items())


def cfg(text, sec, key):
    m = re.search(rf"^\[{re.escape(sec)}\][^\n]*\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    v = m and re.search(rf"^{re.escape(key)}\s*:\s*([^#\n]+)", m[1], re.M)
    return v[1].strip() if v else None


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(x).replace("|", "/") for x in r) + " |" for r in rows])


def fill(name, values, js, conf, fails):
    def one(m):
        k = m[1].strip()
        if k.startswith("s:"):
            pat = k[2:].strip(); hit = [r for r in js if re.search(pat, r["parts"])]
            if not hit: fails.append(f"{name}: no screw in the model for '{pat}'"); return f"**[no screw in the model for: {pat}]**"
            for r in hit: r["used"] += 1
            return phrase(hit)
        if k.startswith("cfg:"):
            sec, key = k[4:].strip().rsplit(".", 1); v = cfg(conf, sec, key)
        elif k.startswith("cur:"):
            ax = k[4:].strip(); v = next((cfg(conf, f"{d} {ax}", "run_current") for d in ("tmc2209", "tmc5160") if cfg(conf, f"{d} {ax}", "run_current")), None)
        else: v = values.get(k)
        if v is None: fails.append(f"{name}: nothing to put in for {{{{{k}}}}}"); return f"[{k}?]"
        return str(v)
    return re.sub(r"\{\{(.+?)\}\}", one, (HERE / "docs" / name).read_text())


def make(stage, asm, bom, drill, summary, prints, stock, pkg, notes):
    fails = []; conf = (pkg / "firmware" / "printer.cfg").read_text(); js = joints(asm); T = bom["total"]; R = bom["rows"]
    usd = lambda x: f"${x:,.2f}"
    jigs = sorted(f.name for f in (stage / "jigs").glob("*.svg"))
    sup = lambda g: [r for r in R if r["group"] == g]
    dr = [r for r in drill if r[5] == "drill"]
    def buy(rs): return table(["Item", "Need", "Order", "Unit", "Total", "Price is", "Part, link", "Note"], [[r["item"], r["qty"], f"{r['order_qty']}" + (f" ({r['order_note']})" if r["order_note"] else ""), usd(float(r["unit_usd"])), usd(r["total_usd"]), r["basis"] + (f" {r['price_date']}" if r["price_date"] else ""), f"[{r['part']}]({r['link']})" if r["link"] else r["part"], "; ".join(x for x in (r["stock"], r["note"]) if x)] for r in rs])
    by = defaultdict(list)
    for r in R:
        if r["group"] not in ("SendCutSend", "CNC", "Printed"): by[shop(r["supplier"])].append(r)
    order = sorted(by, key=lambda k: (k == "McMaster-Carr or any", -sum(r["total_usd"] for r in by[k])))
    parts = json.load(open(stage / "parts_list.json"))
    fin = {r["file"]: r for r in parts}
    V = dict(total=usd(T["total_usd"]), total_rows=T["rows"], supplier_table=table(["Supplier", "USD"], [[k, usd(v)] for k, v in T["by_supplier"].items()]), basis_table=table(["Price is", "USD", "Meaning"], [[k, usd(v), T["what_basis_means"][k]] for k, v in sorted(T["by_basis"].items())]),
             out_of_stock="\n".join(f"- {r['item']} ({r['supplier']}): {r['note']}" for r in R if "OUT OF STOCK" in r["stock"]),
             shops="\n\n".join(f"### {k}: {usd(sum(r['total_usd'] for r in by[k]))}\n\n" + buy(by[k]) for k in order),
             scs_total=usd(sum(r["total_usd"] for r in sup("SendCutSend"))), cnc_total=usd(sum(r["total_usd"] for r in sup("CNC"))),
             scs_table=table(["File", "Qty", "Material and size", "Unit", "Total", "Price is"], [[f"`{r['part']}`", r["qty"], r["item"], usd(r["unit_usd"]), usd(r["total_usd"]), r["note"]] for r in sup("SendCutSend")]),
             cnc_table=table(["File and drawing", "Qty", "Material", "Process", "Threads, fits and what to watch"], [[f"`{r['part']}`, `drawings/{Path(r['part']).stem}.pdf`", r["qty"], fin[r["part"]]["material"], fin[r["part"]]["process"], fin[r["part"]]["finish"]] for r in sup("CNC")]), cnc_n=len(sup("CNC")),
             scs_n=len(sup("SendCutSend")) - 1, scs_pieces=sum(r["qty"] for r in sup("SendCutSend")) - 1,
             print_table=table(["File", "Qty", "Material", "Face on the bed", "Supports", "Walls", "Grams each", "After printing"], [[r[0], r[1], r[2], r[4], r[5], r[6], r[9], r[10]] for r in prints]), print_files=len(prints), print_pieces=sum(r[1] for r in prints), print_kg=f"{sum(r[1] * r[9] for r in prints) / 1000:.2f}",
             stock_table=table(["Part", "Qty", "Cut from", "Length mm", "What to do"], [[s[0], s[1], s[2], s[3], s[4]] for s in stock]),
             drill_n=len(dr), drill_table=table(["Plate", "Holes by hand"], [[k, ", ".join(f"{n} x {d:g}" for d, n in sorted(Counter(r[3] for r in dr if r[0] == k).items()))] for k in sorted({r[0] for r in dr})]),
             ream_table="\n".join(f"- `{r[0]}`: laser cut {r[6]}, ream {r[3]:g} ({r[7]}). {r[8]}" for r in drill if r[5] == "ream"), jig_list=", ".join(f"`{j}`" for j in jigs), jig_n=len(jigs),
             y_travel=f"{cfg(conf, 'stepper_y', 'position_min')} to {cfg(conf, 'stepper_y', 'position_max')}", screws_n=sum(r["n"] for r in js), notes="\n".join(f"- {n}" for n in notes) or "- none",
             made_scs=", ".join(f"`scs/{n}`" for n, *_ in summary))
    V["bolt_table"] = table(["Joint", "Screws", "Key mm", "Torque N m", "Lock"], [[r["parts"], f"{r['n']} x {r['size']} {r['head']}{' + nut' if r['nut'] else ''}", r["key"], f"{r['torque']:g}", r["lock"] or "none"] for r in js])
    V["checks"] = "@@CHECKS@@"; V["banner"] = "@@BANNER@@"
    for n in ("BUILD.md", "ORDER.md", "OPEN_ITEMS.md", "MEASURE_ME.md", "CNC_RFQ.md", "PACKAGE_INDEX.md"):
        if n != "BUILD.md": js2 = [dict(r) for r in js]
        (stage / n).write_text(fill(n, V, js if n == "BUILD.md" else js2, conf, fails))
    fw = " ".join(f.read_text(errors="replace") for f in sorted((pkg / "firmware").iterdir()) if f.suffix in (".py", ".cfg", ".json"))
    fails += [f"BUILD.md: nothing in firmware/ reads `{w}`" for w in unread((stage / "BUILD.md").read_text(), fw) if not list(stage.glob(f"*/{w}*"))]
    for r in js:
        if r["used"] != 1: fails.append(f"BUILD.md: {r['n']} x {r['size']} of [{r['parts']}] {'is in no step' if not r['used'] else 'is in more than one step'}")
    return dict(fails=fails)


def shop(s):
    s = s.replace(", or cut from 1 m of rod", "").replace(", or cut from the same rod", "")
    first = re.split(r" / | \(", s)[0]
    return {"McMaster-Carr": "McMaster-Carr or any", "any": "McMaster-Carr or any", "hardware store": "Hardware store"}.get(first, first)


BANNER = {True: "Checked in CAD on {day}, not built. Nothing ordered. Get live quotes and alican's yes before ordering.", False: "DO NOT ORDER. A check of this package fails: see `OPEN_ITEMS.md`."}


def unread(text, firmware):
    """words of the guide that are written like a firmware name (`name_with_underscore`, `--option`, `COMMAND_NAME`) and that no firmware file knows: an instruction nothing reads"""
    out = []
    for block in re.findall(r"`([^`\n]+)`", text):
        for w in re.findall(r"(?<![\w./-])(?:--[a-z][a-z-]+|[a-z0-9]+(?:_[a-z0-9]+)+|[A-Z]{2,}(?:_[A-Z]+)+)(?![\w/]|\.\w)", block):
            if w not in firmware and w not in KNOWN and w not in out: out.append(w)
    return out


# Klipper's own commands, and names of prints, jaws and packages
KNOWN = {"FIRMWARE_RESTART", "LOAD_CELL_CALIBRATE", "LOAD_CELL_DIAGNOSTIC", "SAVE_CONFIG", "SAVE_VARIABLE", "QUERY_ENDSTOPS", "rpi_ws281x"}


def finish(stage, ready, fails, notes, rep, day):
    for n in ("BUILD.md", "ORDER.md", "OPEN_ITEMS.md", "CNC_RFQ.md", "PACKAGE_INDEX.md"):
        f = stage / n; f.write_text(f.read_text().replace("@@BANNER@@", BANNER[not fails and all(r["ok"] for r in ready.values())].format(day=day)))
    ok = [i for i, r in ready.items() if r["ok"]]; no = [i for i, r in ready.items() if not r["ok"]]
    t = [f"PHLASMA build_ready on this package: **{len(ok)} of {len(ready)} rules pass**." + ("" if no else " That says the files, the model and the lists agree. It does not say that the machine works.")]
    if no: t.append(table(["Rule that fails", "Findings", "First finding"], [[f"{i}. {ready[i]['title']}", ready[i]["n"], first(rep["rules"].get(i) or rep["rules"][str(i)])] for i in no]))
    if fails: t.append("The package's own checks that fail:\n\n" + "\n".join(f"- {x}" for x in fails))
    else: t.append("The package's own checks (file against model, SendCutSend limits, counts, guide against screws) all pass.")
    f = stage / "OPEN_ITEMS.md"; f.write_text(f.read_text().replace("@@CHECKS@@", "\n\n".join(t)))


def first(r):
    f = (r.get("findings") or [{}])[0]
    return (str(f.get("part", "")) + ": " + str(f.get("msg", f.get("message", ""))))[:200]
