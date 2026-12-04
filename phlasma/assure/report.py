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


def _e(x):
    return html.escape(str(x))


def _num(x, d=3):
    return "" if x is None else (f"{x:.{d}g}" if isinstance(x, float) else str(x))


def to_html(rec, findings=None):
    d = rec.get("design", {})
    s = rec.get("seal") or {}
    rows = []
    for r in rec.get("requirements", []):
        sf = r.get("safety") or {}
        rows.append(f"<tr><td>{_e(r['id'])}</td><td>{_e(r['text'])}<br><code>{_e(r.get('source') or '')}</code></td>"
                    f"<td><span class='pill {CLS[r['status']]}'>{LABEL[r['status']]}</span></td>"
                    f"<td>{_e(r.get('method') or 'none')}</td>"
                    f"<td>{'P(pass) ' + _num(sf.get('p_pass')) if sf.get('p_pass') is not None else ''}"
                    f"{'<br>median margin ' + _num(sf.get('margin_median') or sf.get('margin')) if (sf.get('margin_median') or sf.get('margin')) else ''}"
                    f"{'<br>' + _e((r.get('result') or {}).get('why', '')) if r['status'] == 'unverified' else ''}</td></tr>")
    cal = rec.get("calibration", {})
    sb = rec.get("solver_benchmarks", {})
    dh = rec.get("data_handling", {})
    tr = rec.get("traceability", {})
    ver = ""
    if findings is not None:
        ver = "<h2>Verification (offline)</h2><div class='box'>" + "".join(
            f"<div class='{'ok' if f['ok'] else 'bad'}'>{'PASS' if f['ok'] else 'FAIL'} · {_e(f['text'])}</div>" for f in findings) + "</div>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Evidence record: {_e(d.get('name'))} {_e(d.get('revision'))}</title><style>{CSS}</style></head><body><main>
<h1>Evidence record: {_e(d.get('name'))} {_e(d.get('revision'))}</h1>
<div class="sub">Design status: <b class="{ 'ok' if rec.get('status') == 'verified' else ('bad' if rec.get('status') == 'failed' else 'gap') }">{_e(rec.get('status'))}</b>
 · {rec.get('counts', {}).get('verified_simulated', 0)} simulated · {rec.get('counts', {}).get('verified_imported', 0)} imported ·
 {rec.get('counts', {}).get('failed', 0)} failed · {rec.get('counts', {}).get('unverified', 0)} unverified · data class: {_e(dh.get('declared_class'))}</div>
<div class="sub">{_e(d.get('note') or '')}</div>{('<div class="sub">Supersedes: ' + _e(d['supersedes']) + '</div>') if d.get('supersedes') else ''}
<h2>Requirements</h2><table><tr><th>ID</th><th>Requirement and source</th><th>Status</th><th>Method</th><th>Result</th></tr>{''.join(rows)}</table>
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
        sf = r.get("safety") or {}
        L.append(f"| {r['id']} | {r['text']} | {LABEL[r['status']]} | {r.get('method') or 'none'} | {('P(pass) ' + _num(sf.get('p_pass'))) if sf.get('p_pass') is not None else ''} |")
    L += ["", "Still assumed (not measured): " + (", ".join(rec.get("calibration", {}).get("still_assumed", [])) or "none"), ""]
    if findings is not None:
        L += ["## Verification", ""] + [f"- {'PASS' if f['ok'] else 'FAIL'}: {f['text']}" for f in findings]
    s = rec.get("seal") or {}
    L += ["", f"Seal: `{s.get('digest', 'not sealed')}`"]
    return "\n".join(L) + "\n"
