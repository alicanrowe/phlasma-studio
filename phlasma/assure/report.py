"""One self-contained HTML page (no network, no external files) and a Markdown twin for an evidence record. Colour lives in
CSS variables; the page holds the text, the data files hold only numbers."""
import html

LABEL = {"verified_simulated": "verified by simulation", "verified_imported": "verified, imported number", "failed": "FAILED", "unverified": "UNVERIFIED"}
CLS = {"verified_simulated": "ok", "verified_imported": "imp", "failed": "bad", "unverified": "gap"}
CSS = """:root{--bg:#000;--fg:#e8e8e8;--dim:#8a8a8a;--line:#262626;--ok:#6fcf97;--imp:#7aa8e6;--bad:#ff6b6b;--gap:#e6c15a}
*{box-sizing:border-box}body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0;padding:24px 16px}
main{max-width:960px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;color:var(--dim);text-transform:uppercase;letter-spacing:.08em}
.sub{color:var(--dim)}table{width:100%;border-collapse:collapse}td,th{border-top:1px solid var(--line);padding:8px 6px;text-align:left;vertical-align:top}
th{color:var(--dim);font-weight:500}.pill{display:inline-block;padding:1px 8px;border:1px solid currentColor;border-radius:99px;font-size:12px;white-space:nowrap}
.ok{color:var(--ok)}.imp{color:var(--imp)}.bad{color:var(--bad)}.gap{color:var(--gap)}code{font:12px ui-monospace,monospace;color:var(--dim);word-break:break-all}
.box{border:1px solid var(--line);padding:10px 12px;margin:8px 0}ul{margin:6px 0;padding-left:20px}"""


CSS2 = """.page{break-after:page;margin-bottom:48px}.ask{font-size:18px;border-left:2px solid var(--fg);padding:2px 0 2px 12px}
.hero{width:100%;display:block;margin:14px 0 0}p{margin:6px 0}.qs{display:grid;grid-template-columns:1fr 1fr;gap:10px 24px;margin:8px 0}
@media(max-width:640px){.qs{grid-template-columns:1fr}}.q{border-top:1px solid var(--line);padding-top:8px;break-inside:avoid}
.qt{display:flex;justify-content:space-between;gap:12px}.qt b{white-space:nowrap}
.bar{position:relative;height:6px;background:var(--line);margin:6px 0 2px}.bar i{position:absolute;left:0;top:0;bottom:0;background:currentColor}
.fig{position:relative;margin:14px 0 6px}.fig .hero{margin:0}.fig i,.n{font:600 11px/18px system-ui,sans-serif;font-style:normal;width:18px;height:18px;border-radius:50%;text-align:center;display:inline-block}
.fig i{position:absolute;transform:translate(-50%,-50%);background:#000;border:1px solid currentColor;box-shadow:0 0 0 2px #000}
.n{color:var(--dim);border:1px solid var(--line);margin-right:8px}.n.on{color:var(--fg);border-color:var(--fg)}
.bar b{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--fg)}.not div{margin:8px 0}tr{break-inside:avoid}"""


def _e(x):
    return html.escape(str(x))


def _num(x, d=3):
    return "" if x is None else (f"{x:.{d}g}" if isinstance(x, float) else str(x))


UNITS = {"x allowable": "times the strength it needs", "x need": "times the torque it needs", "T/W": "times its own weight", "MAC": "of the wing chord",
         "free fraction of travel": "of the travel is clear", "clashes": "collisions", "x published power": "times the power real fans publish",
         "kgf": "kg of thrust", "deg": "degrees", "min": "minutes", "pass": ""}


def _g(x):
    """a number the way a person writes it"""
    if x is None:
        return ""
    x = float(x)
    return f"{x:.0f}" if abs(x - round(x)) < 5e-4 and abs(x) < 1e6 else (f"{x:.1f}" if abs(x) >= 100 else f"{x:.3g}")


def _plain_result(res):
    """'24.4 kg, the limit is 25 kg' from a value, a limit and which side is safe"""
    u = UNITS.get(res.get("unit", ""), res.get("unit", ""))
    if res.get("unit") == "pass":
        return "passed" if res["value"] >= res["limit"] else "did not pass"
    if res.get("unit") == "free fraction of travel":
        return f"{100 * res['value']:.0f} % of the travel is clear; it needs {100 * res['limit']:.0f} %"
    side = "the most allowed is" if res["op"] == "<=" else "it needs at least"
    return f"{_g(res['value'])} {u}; {side} {_g(res['limit'])}{' ' + u if u and ' ' not in u else ''}".replace("  ", " ")


def _bar(res, ok):
    """how far inside the limit, as a strip with a mark at the limit. For 'at most' the strip is the share of the allowance
    used; for 'at least' the mark sits at the middle and the strip runs past it."""
    v, lim = float(res["value"]), float(res["limit"])
    if res["op"] == "<=":
        fill, mark = (min(v / lim, 1.15) / 1.15 if lim else (0.0 if v <= 0 else 1.0)), 1 / 1.15
    else:
        fill, mark = (min(v / lim, 2.0) / 2.0 if lim else 1.0), 0.5
    return (f"<div class='bar'><i class='{'ok' if ok else 'bad'}' style='width:{100 * fill:.1f}%'></i><b style='left:{100 * mark:.1f}%'></b></div>")


def _summary(rec, image, callouts=None):
    """the first page, for a reader who is not an engineer: what was asked, what came out, each question with yes or no and
    the real number, and what software alone cannot show"""
    d = rec.get("design", {})
    reqs = rec.get("requirements", [])
    judged = [r for r in reqs if r["status"] in ("verified_simulated", "verified_imported", "failed")]
    open_ = [r for r in reqs if r["status"] == "unverified"]
    bad = [r for r in judged if r["status"] == "failed"]
    cards, marks = [], []
    callouts = callouts or {}
    for k, r in enumerate(judged, 1):
        ok, res = r["status"] != "failed", r.get("result") or {}
        has = "value" in res and "limit" in res
        at = callouts.get(r["id"])
        if at and image:          # the same number sits on the picture where that part is
            marks.append(f"<i class='{'ok' if ok else 'bad'}' style='left:{100 * at[0]:.2f}%;top:{100 * at[1]:.2f}%'>{k}</i>")
        cards.append(f"<div class='q'><div class='qt'><span><em class='n{' on' if at and image else ''}'>{k}</em>{_e(r.get('plain') or r['text'])}</span><b class='{'ok' if ok else 'bad'}'>{'Yes' if ok else 'No'}</b></div>"
                     f"<div class='sub'>{_e(_plain_result(res)) if has else ('chance of passing ' + _g((r.get('safety') or {}).get('p_pass')))}</div>{_bar(res, ok) if has and res.get('unit') != 'pass' else ''}</div>")
    verdict = (f"It passes all {len(judged)} of the checks software can run." if not bad else
               f"It passes {len(judged) - len(bad)} of the {len(judged)} checks software can run and fails {len(bad)}.")
    return f"""<section class="page"><h1>{_e(d.get('name'))} {_e(d.get('revision'))}</h1>
{('<h2>What was asked for</h2><div class="ask">' + _e(d['sentence']) + '</div>') if d.get('sentence') else ''}
{('<div class="fig"><img class="hero" alt="" src="' + image + '">' + ''.join(marks) + '</div>') if image else ''}
{'<div class="sub">The numbers on the picture match the numbered checks below. Parts drawn in orange sit inside the body and are shown through it.</div>' if marks else ''}
<h2>In short</h2><p>PHLASMA turned that request into a complete 3D design and then checked it by calculation. {verdict}
{len(open_)} more question{'s' if len(open_) != 1 else ''} cannot be answered by software alone and {'are' if len(open_) != 1 else 'is'} listed below as open.
Nothing has been built, tested or ordered: every number here is calculated, not measured.</p>
<h2>The checks, in plain words</h2><div class="qs">{''.join(cards)}</div>
<div class="sub">How to read a strip: the white mark is the limit. Green that stops before a "most allowed" mark, or runs past an "at least" mark, is a pass.</div>
<h2>What this does not prove yet</h2><div class="box not">{''.join('<div><b>' + _e(r.get('plain') or r['text']) + '</b><br><span class="sub">' + _e((r.get('result') or {}).get('why', '')) + '</span></div>' for r in open_) or 'Nothing is listed as open.'}</div>
</section>"""


def to_html(rec, findings=None, image=None, callouts=None):
    d = rec.get("design", {})
    s = rec.get("seal") or {}
    rows = []
    for r in rec.get("requirements", []):
        sf, res = r.get("safety") or {}, r.get("result") or {}
        label = "calculated in this run" if r["status"] == "verified_imported" and res.get("this_run") else LABEL[r["status"]]
        num = (f"{_g(res['value'])} {_e(res.get('unit', ''))} {'&le;' if res['op'] == '<=' else '&ge;'} {_g(res['limit'])}" if "value" in res and "limit" in res else "")
        rows.append(f"<tr><td>{_e(r['id'])}</td><td>{_e(r['text'])}<br><code>{_e(r.get('source') or '')}</code></td>"
                    f"<td><span class='pill {CLS[r['status']]}'>{label}</span></td>"
                    f"<td>{_e(r.get('method') or 'none')}{'<br><span class=sub>Assumes: ' + _e(res['assumes']) + '</span>' if res.get('assumes') else ''}</td>"
                    f"<td>{num}{'P(pass) ' + _num(sf.get('p_pass')) if sf.get('p_pass') is not None else ''}"
                    f"{'<br>margin ' + _num(sf.get('margin_median') or sf.get('margin')) if (sf.get('margin_median') or sf.get('margin')) else ''}"
                    f"{_e(res.get('why', '')) if r['status'] == 'unverified' else ''}</td></tr>")
    cal = rec.get("calibration", {})
    sb = rec.get("solver_benchmarks", {})
    dh = rec.get("data_handling", {})
    tr = rec.get("traceability", {})
    cnt = rec.get("counts", {})
    here = sum(1 for r in rec.get("requirements", []) if r["status"] == "verified_imported" and (r.get("result") or {}).get("this_run"))
    ver = ""
    if findings is not None:
        ver = "<h2>Verification (offline)</h2><div class='box'>" + "".join(
            f"<div class='{'ok' if f['ok'] else 'bad'}'>{'PASS' if f['ok'] else 'FAIL'} · {_e(f['text'])}</div>" for f in findings) + "</div>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Evidence record: {_e(d.get('name'))} {_e(d.get('revision'))}</title><style>{CSS}{CSS2}</style></head><body><main>
{_summary(rec, image, callouts)}
<h1>Appendix: the full evidence record</h1>
<div class="sub">Design status: <b class="{ 'ok' if rec.get('status') == 'verified' else ('bad' if rec.get('status') == 'failed' else 'gap') }">{_e(rec.get('status'))}</b>
 · {cnt.get('verified_simulated', 0)} simulated · {here} calculated in this run · {cnt.get('verified_imported', 0) - here} imported ·
 {cnt.get('failed', 0)} failed · {cnt.get('unverified', 0)} unverified · data class: {_e(dh.get('declared_class'))}</div>
<div class="sub">{_e(d.get('note') or '')}</div>{('<div class="sub">Supersedes: ' + _e(d['supersedes']) + '</div>') if d.get('supersedes') else ''}
<h2>Requirements</h2><table><tr><th>ID</th><th>Requirement and source</th><th>Status</th><th>How it was worked out</th><th>Result</th></tr>{''.join(rows)}</table>
<h2>How far to trust it</h2><ul>{''.join('<li>' + _e(x) + '</li>' for x in rec.get('limits_of_this_record', []))}
<li>Parameters still assumed, not measured: {_e(', '.join(cal.get('still_assumed', [])) or 'none')}</li>
<li>Solver benchmarks against textbook answers: {'all passed' if sb.get('pass_') else 'NOT all passed'} ({len(sb.get('cases', []))} cases)</li></ul>
<h2>Traceability</h2><div class="box">code <code>{_e(tr.get('code_commit'))}</code> · libraries <code>{_e(tr.get('libraries'))}</code><br>
inputs: {''.join('<br><code>' + _e(k) + ' ' + _e(v) + '</code>' for k, v in (tr.get('input_sha256') or {}).items()) or ' none listed'}<br>
seal: <code>{_e(s.get('digest') or 'not sealed')}</code>{'<br>previous revision: <code>' + _e(s.get('prev_digest')) + '</code>' if s.get('prev_digest') else ''}
{'<br>signed by key <code>' + _e(s.get('public_key')) + '</code>' if s.get('signature') else ''}</div>
<h2>Rule warnings</h2>{''.join('<div class="box">' + _e(w['text']) + ('<br><span class="sub">override: ' + _e(w['override']) + '</span>' if w.get('override') else '') + '</div>' for w in rec.get('rule_warnings', [])) or '<div class="sub">none</div>'}
{ver}
<h2>Not claimed</h2><div class="sub">A simulation is only as good as its calibration, and a record is not a test of the built part. This page makes no claim that the design has been built or bench tested unless a requirement says so.</div>
</main></body></html>"""


def to_markdown(rec, findings=None):
    d = rec.get("design", {})
    L = [f"# Evidence record: {d.get('name')} {d.get('revision')}", "", *([f"Supersedes: {d['supersedes']}", ""] if d.get("supersedes") else []), f"Design status: **{rec.get('status')}**  (counts {rec.get('counts')})", ""]
    L += ["| ID | Requirement | Status | Method | Result |", "|---|---|---|---|---|"]
    for r in rec.get("requirements", []):
        sf, a = r.get("safety") or {}, (r.get("result") or {}).get("assumes")
        L.append(f"| {r['id']} | {r['text']} | {LABEL[r['status']]} | {r.get('method') or 'none'}{'. Assumes: ' + str(a) if a else ''} | {('P(pass) ' + _num(sf.get('p_pass'))) if sf.get('p_pass') is not None else ''} |")
    L += ["", "Still assumed (not measured): " + (", ".join(rec.get("calibration", {}).get("still_assumed", [])) or "none"), ""]
    if findings is not None:
        L += ["## Verification", ""] + [f"- {'PASS' if f['ok'] else 'FAIL'}: {f['text']}" for f in findings]
    s = rec.get("seal") or {}
    L += ["", f"Seal: `{s.get('digest', 'not sealed')}`"]
    return "\n".join(L) + "\n"
