"""Exports: KiCad netlist (.net, S-expression, opens in KiCad / feeds SKiDL), wiring list CSV, markdown report."""
import csv, os


def kicad_net(d, path):
    q = lambda s: '"' + str(s).replace('"', "'") + '"'
    L = ["(export (version E)", f"  (design (source {q(d.name)}) (tool \"phlasma.elec\"))", "  (components"]
    for p in d.parts.values():
        L.append(f"    (comp (ref {q(p.ref)}) (value {q(p.params.get('model') or p.type)}) (libsource (lib \"phlasma\") (part {q(p.type)})))")
    L.append("  )")
    L.append("  (nets")
    for i, (name, pins) in enumerate(sorted(d.nets.items()), 1):
        L.append(f"    (net (code {i}) (name {q(name)})")
        for ref, pin in pins:
            L.append(f"      (node (ref {q(ref)}) (pin {q(pin)}))")
        L.append("    )")
    L.append("  )\n)")
    open(path, "w").write("\n".join(L) + "\n")
    return path


def wiring_csv(d, ctx, path):
    from .power import net_currents
    cur = ctx["currents"]
    rows = []
    for c in d.cables:
        L, src, miss = ctx["lengths"][c["id"]]
        I = max((cur.get(n, (0, 0))[1] for n in c.get("nets", [])), default=0.0)
        ends = {}
        for n in c.get("nets", []):
            for ref, pin in d.nets.get(n, []):
                ends.setdefault(ref, []).append(pin)
        rows.append({"cable": c["id"], "type": c.get("type", ""), "awg": c.get("awg", ""), "conductors": len(c.get("nets", [])),
                     "length_m": L, "length_source": src, "chain": bool(c.get("chain")), "shielded": bool(c.get("shielded") or c.get("type") == "shielded"),
                     "peak_a": round(I, 2), "nets": " ".join(c.get("nets", [])), "ends": "; ".join(f"{r}:{','.join(p)}" for r, p in ends.items()),
                     "connectors": c.get("connectors", "")})
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["cable"])
        w.writeheader()
        w.writerows(rows)
    return rows


def report_md(d, res, ctx, path):
    L = [f"# {d.name}: electronics report", ""]
    b = ctx["budget"].get("psu")
    if b:
        L += [f"Supply {b['ref']}: typical {b['typ_a']} A ({b['typ_pct']}%), sum of peaks {b['peak_sum_a']} A ({b['peak_pct']}%) of {b['max_a']} A.", ""]
    for name, r in res.items():
        L.append(f"## {name}: {'PASS' if r['pass'] else 'FAIL'}")
        L.append(f"_{r['lesson']}_")
        for f in r["findings"]:
            L.append(f"- **{f['level']}** {f['where']}: {f['msg']}")
        L.append("")
    open(path, "w").write("\n".join(L))
    return path


def report_html(d, res, ctx, path, before=None):
    """one black page: check status, supply bars and bus margins. Art is CSS only; every label is HTML text driven by the tokens below."""
    import html
    b = ctx["budget"].get("psu", {})
    e = html.escape
    pw = ""
    if b:
        for lab, v in (("typical", b["typ_a"]), ("sum of peaks", b["peak_sum_a"])):
            pct = min(100, 100 * v / b["max_a"])
            pw += f'<div class="row"><span>{lab}</span><div class="bar"><i style="width:{pct:.0f}%"></i><u style="left:{100 * b["margin_rule"]:.0f}%"></u></div><b>{v} A of {b["max_a"]} A</b></div>'
    chips = ""
    for name, r in res.items():
        lv = "fail" if not r["pass"] else "warn" if any(f["level"] == "warn" for f in r["findings"]) else "ok"
        chips += f'<details class="chip {lv}"><summary>{e(name)}</summary><p class="lesson">{e(r["lesson"])}</p>'
        chips += "".join(f'<p class="f {f["level"]}"><em>{e(str(f["where"]))}</em> {e(f["msg"])}</p>' for f in r["findings"]) + "</details>"
    prior = ""
    if before:
        prior = '<section><h2>Before</h2>' + "".join(f"<p class='f warn'>{e(x)}</p>" for x in before) + "</section>"
    page = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{e(d.name)} electronics</title>
<style>:root{{--bg:#000;--fg:#e8e8e8;--dim:#8a8a8a;--ok:#1D847E;--warn:#d9a441;--fail:#d8574b;--line:#222}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 "Space Grotesk",system-ui,sans-serif;margin:0;padding:24px 16px 64px;max-width:900px;margin-inline:auto}}
h1{{font-weight:500;font-size:22px}}h2{{font-weight:500;font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}}
.row{{display:grid;grid-template-columns:110px 1fr 130px;gap:12px;align-items:center;margin:8px 0}}
.bar{{position:relative;height:10px;background:var(--line)}}.bar i{{position:absolute;inset:0 auto 0 0;background:var(--ok)}}.bar u{{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--fg)}}
details{{border-left:3px solid var(--ok);padding:4px 12px;margin:8px 0;background:#0b0b0b}}details.warn{{border-color:var(--warn)}}details.fail{{border-color:var(--fail)}}
summary{{cursor:pointer}}.lesson{{color:var(--dim);font-size:13px}}.f{{margin:4px 0;font-size:14px}}.f em{{font-style:normal;color:var(--dim);margin-right:6px}}.f.fail{{color:var(--fail)}}.f.warn{{color:var(--warn)}}
@media(max-width:560px){{.row{{grid-template-columns:1fr}}}}</style>
<h1>{e(d.name)}: electronics checks</h1>{prior}
<section><h2>24 V supply (white mark = typical limit)</h2>{pw}</section>
<section><h2>Checks</h2>{chips}</section>"""
    open(path, "w").write(page)
    return path
