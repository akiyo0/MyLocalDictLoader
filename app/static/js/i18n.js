// UI language: 中文 / English / 日本語.
//
// Static markup uses attributes:  data-i18n (text), data-i18n-html (trusted markup from MESSAGES),
// data-i18n-ph (placeholder), data-i18n-title (title + aria-label).
import { MESSAGES } from './messages.js';

export const LANGS = { zh: '中文', en: 'English', ja: '日本語' };
const HTML_LANG = { zh: 'zh-CN', en: 'en', ja: 'ja' };

function detect() {
  try {
    const saved = localStorage.getItem('mydict.lang');
    if (saved && LANGS[JSON.parse(saved)]) return JSON.parse(saved);
  } catch { /* ignore */ }
  for (const l of navigator.languages || [navigator.language || '']) {
    const code = String(l).slice(0, 2).toLowerCase();
    if (LANGS[code]) return code;
  }
  return 'zh';
}

let current = detect();

export const lang = () => current;

export function setLang(code) {
  if (!LANGS[code]) return;
  current = code;
  try { localStorage.setItem('mydict.lang', JSON.stringify(code)); } catch { /* ignore */ }
  applyI18n(document);
}

/** Translate a key; {name} placeholders are filled from params.  Falls back to Chinese, then the key. */
export function t(key, params) {
  const entry = MESSAGES[key];
  let s = entry ? (entry[current] ?? entry.zh) : key;
  if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (params[k] ?? m));
  return s;
}

export function applyI18n(root = document) {
  document.documentElement.lang = HTML_LANG[current];
  for (const el of root.querySelectorAll('[data-i18n]')) el.textContent = t(el.dataset.i18n);
  for (const el of root.querySelectorAll('[data-i18n-html]')) el.innerHTML = t(el.dataset.i18nHtml);
  for (const el of root.querySelectorAll('[data-i18n-ph]')) el.placeholder = t(el.dataset.i18nPh);
  for (const el of root.querySelectorAll('[data-i18n-title]')) {
    el.title = t(el.dataset.i18nTitle);
    el.setAttribute('aria-label', el.title);
  }
}

/** "刚刚" / "5 minutes ago" / "今日 12:30" / "2026-09-01" */
export function fmtTime(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000), now = new Date();
  const diff = (now - d) / 1000;
  const pad = (n) => String(n).padStart(2, '0');
  if (diff < 60) return t('time.now');
  if (diff < 3600) return t('time.minutes', { n: Math.floor(diff / 60) });
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return t('time.today', { hm });
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return t('time.yesterday', { hm });
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Join a list with the language's separator ("、" / ", "). */
export const joinList = (items) => items.join(t('sep.list'));
