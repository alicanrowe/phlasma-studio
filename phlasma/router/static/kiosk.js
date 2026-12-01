'use strict';
// Full-screen tower view: what is being worked on, by whom, how far along, and the GPU. Read-only; polls /api/hub/*.
// The access code comes from the page address (#code=..., stored then removed from the address bar) or from this browser's storage.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const mem = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage blocked */ } } };
const hash = new URLSearchParams(location.hash.slice(1));
if (hash.get('code')) { mem.set('router-code', hash.get('code')); history.replaceState(null, '', location.pathname); }
let code = mem.get('router-code') || '';
let previewId = null, previewUrl = null;
const ago = (s) => s < 90 ? `${Math.round(s)}s` : s < 5400 ? `${Math.round(s / 60)}m` : `${(s / 3600).toFixed(1)}h`;

async function api(path) {
  const r = await fetch(path, { headers: { 'X-Router-Code': code }, cache: 'no-store' });
  if (r.status === 401) { $('codeForm').hidden = false; throw new Error('locked'); }
  if (!r.ok) throw new Error(r.statusText);
  return r;
}
$('codeForm').addEventListener('submit', (e) => { e.preventDefault(); code = $('codeInput').value.trim(); mem.set('router-code', code); $('codeForm').hidden = true; tick(); });

function card(t, now) {
  const c = el('div', 'card' + (t.stale ? ' stale' : ''));
  c.append(el('div', 't', t.title));
  const m = el('div', 'm');
  const ran = t.result && t.result.backend ? `${t.result.backend}${t.result.model ? ' / ' + t.result.model : ''}` : '';
  m.append(el('span', '', t.owner || 'unclaimed'), el('span', '', t.id + '.' + t.attempt), el('span', '', ago(now - (t.started || t.created)) + ' running'));
  if (t.stale) m.append(el('span', 'bad', 'no update for ' + ago(now - t.updated)));
  if (ran) m.append(el('span', '', ran));
  c.append(m, el('div', 'd', t.detail || (t.status === 'queued' ? 'waiting to start' : '')));
  const bar = el('div', 'bar' + (t.progress == null ? ' indet' : '')); const i = el('i'); i.style.width = Math.round((t.progress || 0) * 100) + '%'; bar.append(i); c.append(bar);
  return c;
}
const row = (t, now, cls) => { const r = el('div', 'r'); r.append(el('b', '', t.title), el('span', cls, t.status), el('span', '', t.owner || ''), el('span', '', ago(now - (t.finished || t.created)) + ' ago')); return r; };

async function showPreview(arts) {
  const img = arts.find((a) => /\.(png|jpe?g|webp|svg)$/i.test(a.name) && a.path);
  if (!img || img.id === previewId) return;
  const blob = await (await api(img.link)).blob();
  const type = /\.svg$/i.test(img.name) ? 'image/svg+xml' : blob.type;
  const url = URL.createObjectURL(blob.slice(0, blob.size, type));
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewId = img.id; previewUrl = url;
  const fig = $('preview'); const im = el('img'); im.src = url; im.alt = img.name;
  fig.replaceChildren(im, el('figcaption', '', `${img.name} · ${img.source}${img.run_id ? ' · run ' + img.run_id : ''}`));
}

async function tick() {
  try {
    const [h, c] = await Promise.all([api('/api/hub/health').then((r) => r.json()), api('/api/hub/context?for=tower-screen').then((r) => r.json())]);
    const now = c.as_of;
    $('router').className = 'router ok'; $('router').textContent = `router up ${ago(h.uptime_s)} · ${Object.entries(h.tasks).map(([k, v]) => v + ' ' + k).join(', ') || 'no tasks yet'}`;
    const running = c.open_tasks.filter((t) => t.status === 'running' || t.status === 'blocked' || t.status === 'interrupted');
    const queued = c.open_tasks.filter((t) => t.status === 'queued');
    $('now').replaceChildren(...(running.length ? running.slice(0, 5).map((t) => card(t, now)) : [el('div', 'empty', 'Nothing registered right now')]));
    $('queue').replaceChildren(...(queued.length ? queued.slice(0, 5).map((t) => { const r = el('div', 'r'); r.append(el('b', '', t.title), el('span', '', t.owner || 'unclaimed'), el('span', '', ago(now - t.created))); return r; }) : [el('div', 'empty', 'Queue is empty')]));
    $('recent').replaceChildren(...c.recent_tasks.slice(0, 6).map((t) => row(t, now, t.status === 'done' ? 'ok' : 'bad')));
    const g = h.gpu, gp = $('gpu'); gp.replaceChildren();
    if (g) {
      const bar = (p) => { const b = el('div', 'bar'); const i = el('i'); i.style.width = p + '%'; b.append(i); return b; };
      const big1 = el('div', 'big'); big1.append(el('span', '', g.name), el('span', '', g.util_pct + '% busy'));
      const big2 = el('div', 'big'); big2.append(el('span', '', 'VRAM'), el('span', '', `${(g.vram_used_mib / 1024).toFixed(1)} / ${(g.vram_total_mib / 1024).toFixed(0)} GB`));
      gp.append(big1, bar(g.util_pct), big2, bar(Math.round(100 * g.vram_used_mib / g.vram_total_mib)));
      const apps = (h.gpu_apps || []).map((a) => `${a.name || 'pid ' + a.pid}${a.mib ? ' ' + a.mib + ' MiB' : ''}`);
      const loaded = h.ollama && h.ollama.up ? h.ollama.loaded.map((m) => `${m.model} (Ollama)`) : [];
      gp.append(el('div', 'apps', [...loaded, ...apps].join(' · ') || 'no GPU processes reported'));
    } else gp.append(el('div', 'empty', 'GPU not reported'));
    $('backends').replaceChildren(...h.backends.filter((b) => b.enabled && b.kind !== 'mock' && (b.ready || b.billing !== 'metered')).map((b) => el('span', 'chip' + (b.ready ? ' up' : ''), b.label)));
    await showPreview(c.artifacts);
  } catch (e) {
    if (e.message !== 'locked') { $('router').className = 'router bad'; $('router').textContent = 'router not answering: ' + e.message; }
  }
}
const clock = () => { $('clock').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); };
// Nudge the whole view by a pixel or two every minute so a static screen never burns in.
let nudge = 0; setInterval(() => { nudge = (nudge + 1) % 4; $('shift').style.transform = `translate(${[0, 2, 2, 0][nudge]}px, ${[0, 0, 2, 2][nudge]}px)`; }, 60000);
clock(); setInterval(clock, 10000); tick(); setInterval(tick, 3000);
// A slow reload each night keeps a long-running page from drifting; the address and stored code survive it.
setTimeout(() => location.reload(), 6 * 3600 * 1000);
