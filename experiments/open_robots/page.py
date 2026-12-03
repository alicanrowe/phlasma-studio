"""index.html from summary.json: black page, textless figures, all text here, colours from tokens."""
import html, json, os
HERE = os.path.dirname(os.path.abspath(__file__)); S = json.load(open(os.path.join(HERE, "summary.json")))
def chip(ok, t): return f'<span class="chip {"ok" if ok else "bad"}">{html.escape(t)}</span>'
cards = []
for k, r in S["robots"].items():
    cs = "".join(f'<tr><td>{html.escape(c["id"])}</td><td>{c["payload_kg"]:g} kg</td><td>{c["expect"]}</td><td>{c["before"]}</td><td>{c["after"]}</td><td>{chip(c["ok_after"], "right" if c["ok_after"] else "miss")}{"" if c["kind"]=="ground_truth" else " <em>prediction</em>"}</td></tr>' for c in r["cases"])
    rated = f'{r["rated_payload_kg"]:g} kg' if r["rated_payload_kg"] else "none published"
    cards.append(f'''<section class="card"><img src="figures/{k}.png" alt="{html.escape(r["name"])}: arm at worst posture and payload against reach heat map">
<div class="body"><h2>{html.escape(r["name"])}</h2><p class="by">{html.escape(r["maker"])} · {html.escape(r["license"])}</p>
<p>{chip(r["verdict_at_rating"]=="pass", "at rating: " + r["verdict_at_rating"])} <span class="muted">{html.escape(r["joint"])} · rated {rated} · P(pass) {r["p_at_rating"]:.3f} · median margin {r["margin_median"]}×</span></p>
<p class="muted">Simulator's own limit at full reach: {r["implied_max_payload_kg"]:g} kg (before calibration {r["implied_max_uncalibrated_kg"]:g} kg). Documented weak spot: {html.escape(r["weak_spot"])}.</p>
<table><tr><th>case</th><th>payload</th><th>expected</th><th>before</th><th>after</th><th></th></tr>{cs}</table></div></section>''')
doc = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Five open robots</title>
<style>:root{{--bg:#000;--ink:#e6e8ec;--muted:#8a8f98;--line:#23262b;--ok:#2aa68f;--bad:#c0432d;--font:ui-sans-serif,system-ui,sans-serif}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 var(--font)}}main{{max-width:1180px;margin:0 auto;padding:32px 16px 64px}}
h1{{font-size:28px;margin:0 0 4px}}h2{{font-size:20px;margin:0}}.lede{{color:var(--muted);max-width:70ch}}.card{{border-top:1px solid var(--line);margin-top:32px;padding-top:24px}}
.card img{{width:100%;height:auto;display:block;background:#000}}.by,.muted{{color:var(--muted)}}.by{{margin:2px 0 8px;font-size:14px}}
.chip{{display:inline-block;padding:2px 10px;border-radius:99px;font-size:13px;border:1px solid}}.chip.ok{{color:var(--ok);border-color:var(--ok)}}.chip.bad{{color:var(--bad);border-color:var(--bad)}}
table{{width:100%;border-collapse:collapse;font-size:14px;margin-top:8px}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}}th{{color:var(--muted);font-weight:500}}
.scroll{{overflow-x:auto}}.legend{{display:flex;gap:16px;flex-wrap:wrap;color:var(--muted);font-size:14px;margin:12px 0}}.sw{{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}}</style></head><body><main>
<h1>Five open robots, judged by simulation</h1>
<p class="lede">Each arm's published numbers go through PHLASMA's physics judge at the worst posture. Ground truth is the vendor's own rating, so this is a check against published claims, not against anything we built or measured. Ground-truth cases right: {S["score"]["ground_truth_before"]} before calibration, {S["score"]["ground_truth_after"]} after.</p>
<div class="legend"><span><i class="sw" style="background:#8ef0d6"></i>holds with room</span><span><i class="sw" style="background:#2aa68f"></i>holds</span><span><i class="sw" style="background:#d6a23f"></i>marginal</span><span><i class="sw" style="background:#a63b2b"></i>stalls</span><span>white line: 99 % pass · white ring: vendor rating · x payload, y extension</span></div>
{"".join(cards)}
<p class="muted" style="margin-top:40px">Sources are listed in sources.md. Only published numbers are used, no vendor files are copied. Part of the numbers are our estimates and are marked EST in robots.py.</p></main></body></html>'''
open(os.path.join(HERE, "index.html"), "w").write(doc); print(len(doc))
