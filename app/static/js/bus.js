// Minimal publish / subscribe so modules react to changes without importing each other.
//
// Events:  status, dicts, groups, group-changed, settings, words-changed, lang, prefs, before-search
const handlers = new Map();

export function on(event, fn) {
  if (!handlers.has(event)) handlers.set(event, new Set());
  handlers.get(event).add(fn);
  return () => handlers.get(event).delete(fn);
}

export function emit(event, data) {
  for (const fn of handlers.get(event) || []) {
    try {
      fn(data);
    } catch (e) {
      console.error(`[bus] handler for "${event}" failed`, e);  // one broken listener must not stop the others
    }
  }
}
