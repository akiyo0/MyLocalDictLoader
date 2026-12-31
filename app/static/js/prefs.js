// Per-browser preferences: theme, UI font (from the server's font folder), entry font size,
// selection popup.  Stored in localStorage; applied before first paint by the inline script in index.html.
import { emit } from './bus.js';
import { $$, api, isDark, LS } from './util.js';

const themeOptions = [...document.querySelectorAll('#apTheme option')];
const defaultTheme = themeOptions.find(option => option.defaultSelected).value;
const DEFAULTS = { theme: defaultTheme, font: '', fontUrl: '', size: 0, dictFont: false, selPopup: true };
export const UI_FAMILY = 'MyDictUI';

function load() {
  const p = { ...DEFAULTS, ...LS.get('prefs', {}) };
  const old = LS.get('appearance', null);  // settings of the previous version
  if (old) {
    if (old.theme) p.theme = old.theme;
    if (old.size) p.size = old.size;
    p.dictFont = !!old.dictFont;
    LS.remove('appearance');
  }
  if (!themeOptions.some(option => option.value === p.theme)) {
    p.theme = DEFAULTS.theme;
  }
  return p;
}

export const prefs = load();
export let fonts = [];  // [{id, names: {zh, en, ja}, url, format}]

export async function loadFonts() {
  try {
    fonts = await api('/api/fonts');
  } catch {
    fonts = [];
  }
  const f = fonts.find((x) => x.id === prefs.font);
  if (prefs.font && !f) setPref('font', '');  // the font file was removed from the folder
  else if (f && prefs.fontUrl !== f.url) setPref('fontUrl', f.url);
  return fonts;
}

export function setPref(key, value) {
  prefs[key] = value;
  if (key === 'font') prefs.fontUrl = fonts.find((f) => f.id === value)?.url || '';
  LS.set('prefs', prefs);
  applyPrefs();
  emit('prefs', prefs);
}

/** Extra CSS injected into every dictionary shadow root. */
export function entryUserCss() {
  let css = '';
  if (prefs.size) css += `.mdx-root { font-size: ${Number(prefs.size)}px; }`;
  if (prefs.dictFont && prefs.fontUrl) css += `.mdx-root, .mdx-root * { font-family: "${UI_FAMILY}", var(--font-base) !important; }`;
  return css;
}

export function applyPrefs() {
  const root = document.documentElement;
  if (prefs.theme !== 'auto') root.dataset.theme = prefs.theme;
  else delete root.dataset.theme;

  let face = document.getElementById('userFontFace');
  if (!face) {
    face = document.createElement('style');
    face.id = 'userFontFace';
    document.head.appendChild(face);
  }
  if (prefs.fontUrl) {
    face.textContent = `@font-face{font-family:"${UI_FAMILY}";src:url("${prefs.fontUrl}");font-display:swap}`;
    root.style.setProperty('--font', `"${UI_FAMILY}", var(--font-base)`);
  } else {
    face.textContent = '';
    root.style.removeProperty('--font');
  }

  const dark = isDark();
  const css = entryUserCss();
  for (const host of $$('.host, .acard .back')) {
    if (dark) host.dataset.dark = ''; else delete host.dataset.dark;
    const st = host.shadowRoot && host.shadowRoot.querySelector('style.user');
    if (st) st.textContent = css;
  }
}

matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyPrefs);
