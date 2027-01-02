// The local API (CONTRACT.md). Everything on the page comes through here.
export class ApiError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

async function ask(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? { headers: { Accept: 'application/json' } } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, 'Phlasma isn’t answering. Check that it is still running on this computer.');
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(r.status, data?.error || 'That didn’t work.');
  return data;
}

const run = (id) => `/api/runs/${encodeURIComponent(id)}`;
export const api = {
  app: () => ask('/api/app'),
  catalog: () => ask('/api/catalog'),
  /** the same words, read by the language model this computer has set up */
  readOut: (text) => ask('/api/parse', { text, reader: true }),
  /** one value typed into its own field, read by the server: for what the page can't read by itself */
  value: (verb, key, text, unit, input) => ask('/api/parse', { verb, key, text, unit: unit || null, ...(input ? { input } : {}) }),
  parse: (text, base) => ask('/api/parse', base ? { text, base } : { text }),
  runs: () => ask('/api/runs'),
  info: (id) => ask(run(id)),
  view: (id) => ask(`${run(id)}/view`),
  job: (id) => ask(`${run(id)}/job.json`),
  start: (body) => ask('/api/runs', body),
  /** the same part read in inches or in millimetres: nothing is worked out again */
  units: (id, system) => ask(`${run(id)}/units`, { system }),
  cancel: (id) => ask(`${run(id)}/cancel`, {}),
  fixes: (id) => ask(`${run(id)}/fixes`),
  howto: (id) => ask(`${run(id)}/howto`),
  askHowto: (id, again, way) => ask(`${run(id)}/howto`, again ? { again: true, ...(way ? { way } : {}) } : {}),
  stopHowto: (id) => ask(`${run(id)}/howto/cancel`, {}),
  preview: (body) => ask('/api/preview', body),
  file: (id, path) => (path.startsWith('/') ? path : `${run(id)}/files/${path.split('/').map(encodeURIComponent).join('/')}`),
  zip: (id) => `${run(id)}/export.zip`,
  jobFile: (id) => `${run(id)}/job.json`,
  events(id, on) {
    const es = new EventSource(`${run(id)}/events`);
    let over = false, quiet; // after `done` only late simulations follow; then the server hangs up
    for (const name of ['state', 'progress', 'drape_start', 'shape', 'frame', 'done', 'sim', 'end']) {
      es.addEventListener(name, (e) => {
        let data;
        try { data = JSON.parse(e.data); } catch { return; }
        if (name === 'done') over = true;
        if (name === 'end') es.close();
        on[name]?.(data);
      });
    }
    es.onopen = () => { clearTimeout(quiet); quiet = 0; on.back?.(); };
    es.onerror = () => { if (over) { es.close(); return; } quiet ||= setTimeout(() => on.gone?.(), 4000); if (es.readyState === EventSource.CLOSED) on.lost?.(); };
    return () => { clearTimeout(quiet); es.close(); };
  },
};
