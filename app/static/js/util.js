// Small DOM / network helpers shared by every module.
import { lang, t } from './i18n.js';

export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// localStorage can throw (private mode, blocked site data): never let that break the page
export const LS = {
  get(k, d) { try { const v = localStorage.getItem('mydict.' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('mydict.' + k, JSON.stringify(v)); } catch { /* ignore */ } },
  remove(k) { try { localStorage.removeItem('mydict.' + k); } catch { /* ignore */ } },
};

export const debounce = (fn, ms) => { let tm; return (...a) => { clearTimeout(tm); tm = setTimeout(() => fn(...a), ms); }; };
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** JSON API call.  Throws Error(message) on HTTP errors, network errors and timeouts. */
export async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: { 'X-Lang': lang() } };
  if (opts.json !== undefined) {
    o.method = opts.method || 'POST';
    o.body = JSON.stringify(opts.json);
    o.headers['Content-Type'] = 'application/json';
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeout ?? 30000);
  o.signal = ctrl.signal;
  let r;
  try {
    r = await fetch(path, o);
  } catch (e) {
    throw new Error(e.name === 'AbortError' ? t('err.timeout') : t('err.network'));
  } finally {
    clearTimeout(timer);
  }
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try {
      const j = await r.json();
      if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail);
    } catch { /* not json */ }
    throw new Error(msg);
  }
  return opts.raw ? r : r.json();
}

let toastTimer;
export function toast(msg, isErr = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('err', isErr);
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), isErr ? 4000 : 1800);
}

export function isDark() {
  const th = document.documentElement.dataset.theme;
  return th ? th === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
}

export const isTouch = () => matchMedia('(pointer: coarse)').matches;

/** Save a fetch Response as a file, using the server's suggested file name. */
export async function downloadResponse(r, fallbackName) {
  const blob = await r.blob();
  const cd = r.headers.get('Content-Disposition') || '';
  const name = (cd.match(/filename="([^"]+)"/) || [])[1] || fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
