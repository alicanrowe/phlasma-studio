// One small observable: the state every piece of the page reads.
export function createStore(initial) {
  let state = initial;
  const subs = new Set();
  return {
    get: () => state,
    set(patch) { const was = state; state = { ...state, ...patch }; for (const f of subs) f(state, was); },
    on(f) { subs.add(f); return () => subs.delete(f); },
  };
}
