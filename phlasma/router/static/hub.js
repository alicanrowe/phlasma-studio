'use strict';
// Hub panel: backend health and sign-in, the shared project record, and tasks with the model and run id that produced each result.
// Uses api() from app.js. Everything shown comes from /api/hub/*; nothing is cached here.
const HUB_SRC = 'alican:router-ui';
let hubTimer = null;
const ago = (s) => s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
const pill = (text, cls) => el('span', 'pill ' + (cls || text), text);

function hubSection(title) { const s = el('section', 'hub-sec'); s.append(el('h2', '', title)); return s; }

function renderHealth(h) {
  const s = hubSection('Backends');
  const hw = [];
  if (h.gpu) hw.push(`GPU ${h.gpu.name}: ${h.gpu.util_pct}% busy, ${h.gpu.vram_free_mib} MiB free`);
  if (h.ollama) hw.push(h.ollama.up ? `Ollama up (${h.ollama.ms} ms), loaded: ${h.ollama.loaded.map((m) => `${m.model} ${m.vram_mib} MiB`).join(', ') || 'none'}` : `Ollama not reachable (${h.ollama.why})`);
  hw.push(`router pid ${h.pid}, up ${ago(h.uptime_s).replace(' ago', '')}`);
  s.append(el('p', 'hint', hw.join(' · ')));
  for (const b of h.backends) {
    const r = el('div', 'hub-row');
    r.append(pill(b.ready ? 'ready' : 'not ready', b.ready ? 'ok' : 'bad'), el('b', 'grow', b.label), el('span', 'hint', `${b.billing}${b.ready ? '' : ': ' + b.why_not}`));
    const c = b.last24h; const n = Object.entries({ ...c.chat, ...c.hub }).map(([k, v]) => `${v} ${k}`).join(', ');
    if (n) r.append(el('span', 'hint', '24h: ' + n));
    if (b.last_error) r.append(el('span', 'hint', `last error ${ago(b.last_error.age_s)}: ${b.last_error.msg}`));
    s.append(r);
  }
  const t = Object.entries(h.tasks).map(([k, v]) => `${v} ${k}`).join(', ') || 'no tasks yet';
  s.append(el('p', 'hint', `Tasks: ${t}${h.stale_tasks.length ? ' · STALE: ' + h.stale_tasks.join(', ') : ''}. Runners: ${Object.keys(h.runners).join(', ') || 'none configured'}.`));
  return s;
}

function renderRecord(c, refresh) {
  const s = hubSection('Shared record');
  s.append(el('p', 'hint', `Every model loads this before it starts. ${Object.keys(c.workers).length ? 'Recent writers: ' + Object.entries(c.workers).map(([w, t]) => `${w} (${ago(t)})`).join(', ') : ''}`));
  for (const [title, list] of [['Goals', c.goals], ['Decisions', c.decisions], ['Rules', c.rules], ['Facts', c.facts]]) {
    for (const n of list) {
      const r = el('div', 'hub-row'); r.append(pill(title.slice(0, -1).toLowerCase(), 'run'), el('span', 'grow', n.text), el('span', 'hint', `${n.source}${n.run_id ? ' · ' + n.run_id : ''}`));
      r.append(btn('Retire', async () => { await api('/api/hub/note/retire', { method: 'POST', body: { id: n.id, source: HUB_SRC } }); refresh(); }));
      s.append(r);
    }
  }
  const f = el('form'); f.innerHTML = '<select aria-label="Kind"><option>goal</option><option>decision</option><option>rule</option><option>fact</option></select><input placeholder="Add to the shared record" aria-label="Text" required><button type="submit">Add</button>';
  f.addEventListener('submit', async (e) => { e.preventDefault(); await api('/api/hub/note', { method: 'POST', body: { kind: f.children[0].value, text: f.children[1].value, source: HUB_SRC } }); refresh(); });
  s.append(f);
  return s;
}

async function showArtifact(a) {
  const r = await fetch(a.link, { headers: { 'X-Router-Code': S.code } });
  const box = $('hubArtifact') || el('section', 'hub-sec'); box.id = 'hubArtifact'; box.replaceChildren(el('h2', '', `${a.name}  (run ${a.run_id || '-'}, ${a.source})`), el('pre', '', (await r.text()).slice(0, 20000)));
  $('hubBody').prepend(box); box.scrollIntoView();
}

function renderTasks(c, h, refresh) {
  const s = hubSection('Tasks');
  const all = [...c.open_tasks, ...c.recent_tasks];
  if (!all.length) s.append(el('p', 'hint', 'No tasks yet.'));
  for (const t of all) {
    const r = el('div', 'hub-row');
    r.append(pill(t.status + (t.stale ? ' (stale)' : ''), t.status), el('b', 'grow', `${t.id}  ${t.title}`));
    const who = [`owner ${t.owner || 'unclaimed'}`, `attempt ${t.attempt}`];
    if (t.result && t.result.backend) who.push(`ran on ${t.result.backend}${t.result.model ? ' / ' + t.result.model : ''}`, `${t.result.tok_in}→${t.result.tok_out} tok`, t.result.billing);
    if (t.result && t.result.runner) who.push(`runner ${t.result.runner}`);
    who.push(`run ${t.id}.${t.attempt}`);
    r.append(el('span', 'hint', who.join(' · ')));
    if (t.detail) r.append(el('span', 'hint', t.detail));
    if (t.error) r.append(el('span', 'hint', 'error: ' + t.error));
    if (t.progress != null && t.status === 'running') { const b = el('div', 'bar'); const i = el('i'); i.style.width = Math.round(t.progress * 100) + '%'; b.append(i); r.append(b); }
    if (t.result && t.result.artifact) r.append(btn('Output', async () => { const a = c.artifacts.find((x) => x.id === t.result.artifact) || (await api('/api/hub/task?id=' + t.id)).artifacts[0]; showArtifact({ ...a, link: a.link || `/api/hub/artifact?id=${a.id}` }); }));
    if (['queued', 'running', 'blocked'].includes(t.status)) r.append(btn('Cancel', async () => { await api(`/api/hub/task/${t.id}/cancel`, { method: 'POST', body: { source: HUB_SRC } }); refresh(); }));
    if (['failed', 'cancelled', 'interrupted'].includes(t.status)) r.append(btn('Retry', async () => { await api(`/api/hub/task/${t.id}/retry`, { method: 'POST', body: { source: HUB_SRC } }); refresh(); }));
    s.append(r);
  }
  const f = el('form');
  const free = h.backends.filter((b) => b.billing !== 'metered' && b.kind !== 'mock').map((b) => `<option value="${b.id}"${b.ready ? '' : ' disabled'}>${b.label}${b.ready ? '' : ' (not ready)'}</option>`).join('');
  f.innerHTML = `<select aria-label="Model">${free}</select><textarea rows="2" placeholder="Run a task on a free or plan model (it loads the shared record first)" aria-label="Task prompt" required></textarea><button type="submit">Run</button>`;
  f.addEventListener('submit', async (e) => {
    e.preventDefault();
    const prompt = f.children[1].value;
    await api('/api/hub/task', { method: 'POST', body: { title: prompt.slice(0, 80), kind: 'llm', source: HUB_SRC, spec: { backend: f.children[0].value, prompt } } });
    f.children[1].value = ''; refresh();
  });
  s.append(f);
  return s;
}

async function renderHub() {
  const body = $('hubBody');
  try {
    const [h, c] = await Promise.all([api('/api/hub/health'), api('/api/hub/context?for=ui')]);
    const keep = $('hubArtifact'); const typing = body.contains(document.activeElement) && /INPUT|TEXTAREA/.test(document.activeElement.tagName);
    if (typing) return;                      // never wipe what is being typed
    body.replaceChildren(...(keep ? [keep] : []), renderTasks(c, h, renderHub), renderRecord(c, renderHub), renderHealth(h));
  } catch (e) { if (e.message !== 'locked') body.replaceChildren(el('p', 'msg', e.message)); }
}
$('hubBtn').addEventListener('click', () => { $('hub').showModal(); renderHub(); clearInterval(hubTimer); hubTimer = setInterval(renderHub, 4000); });
$('hub').addEventListener('close', () => clearInterval(hubTimer));
