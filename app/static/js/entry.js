// Rendering of lookup results: one card per dictionary, each isolated in a shadow root so
// dictionary CSS cannot leak into the page (or into other dictionaries).  Also audio playback.
import { t, joinList } from './i18n.js';
import { search } from './nav.js';
import { entryUserCss } from './prefs.js';
import { setGroup, state } from './state.js';
import { $$, esc, isDark, LS, toast } from './util.js';

const UK_RE = /(^|[\/\\_\-.])(uk|gb|br|bre)([\/\\_\-.]|$)/i;
const CLAMP_PX = 640;

/* ---------------- audio ---------------- */
let curAudio = null;

export function speak(text, lang = 'en-GB') {
  if (!text || !('speechSynthesis' in window)) { toast(t('audio.failed'), true); return; }
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang;
  speechSynthesis.speak(u);
}

/** Play a sound URL; falls back to browser speech synthesis when the file cannot be played. */
export function playUrl(url, btn, word, lang) {
  try { curAudio?.pause(); } catch { /* ignore */ }
  for (const b of $$('.pron-btn.playing')) b.classList.remove('playing');
  const audio = new Audio(url);
  curAudio = audio;
  let failed = false;
  const done = () => btn?.classList.remove('playing');
  const fail = () => {
    if (failed) return;
    failed = true;
    done();
    speak(word, lang);
  };
  btn?.classList.add('playing');
  audio.addEventListener('ended', done);
  audio.addEventListener('error', fail);
  audio.play().catch((err) => { if (err?.name !== 'AbortError') fail(); });
}

function playSound(dictId, path, word) {
  const url = `/api/audio/${dictId}/` + path.split('/').map(encodeURIComponent).join('/');
  playUrl(url, null, word, UK_RE.test(path) ? 'en-GB' : 'en-US');
}

/* ---------------- results ---------------- */
function chip(word) {
  const b = document.createElement('button');
  b.className = 'link-chip';
  b.textContent = word;
  b.onclick = () => search(word);
  return b;
}

function el(tag, cls, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}

function wordHead(data) {
  const head = el('div', 'word-head', `<h1>${esc(data.results.length ? data.headword : data.query)}</h1>`);
  for (const k of ['uk', 'us']) {
    if (!data.pron[k]) continue;
    const b = el('button', 'pron-btn', `🔊 ${esc(t('pron.' + k))}`);
    b.title = t('pron.' + k + 'Title');
    b.onclick = () => playUrl(data.pron[k], b, data.headword, k === 'uk' ? 'en-GB' : 'en-US');
    head.appendChild(b);
  }
  const ascii = /^[\x00-\x7f]+$/.test(data.headword);
  if (data.results.length && !data.pron.uk && !data.pron.us && 'speechSynthesis' in window && ascii) {
    const b = el('button', 'pron-btn', `🔊 ${esc(t('pron.tts'))}`);
    b.title = t('pron.ttsTitle');
    b.onclick = () => speak(data.headword, 'en-GB');
    head.appendChild(b);
  }
  head.appendChild(el('span', 'meta', data.results.length ? esc(t('lookup.meta', { n: data.results.length, ms: data.ms })) : ''));
  return head;
}

function notices(data, frag) {
  if (data.redirected_from) {
    frag.appendChild(el('div', 'notice',
      `<span>${t('lookup.redirected', { from: `<b>${esc(data.redirected_from)}</b>`, to: `<b>${esc(data.headword)}</b>` })}</span>`));
  }
  if (data.lemmas.length) {
    const n = el('div', 'notice', `<span>${esc(t(data.redirected_from ? 'lookup.otherLemmas' : 'lookup.lemmas'))}</span>`);
    for (const l of data.lemmas) n.appendChild(chip(l));
    frag.appendChild(n);
  }
}

function emptyState(data) {
  const box = el('div', 'empty',
    `<p>${t(state.group ? 'lookup.notFoundGroup' : 'lookup.notFound', { q: `<b>${esc(data.query)}</b>` })}</p>`);
  if (data.suggestions.length) {
    const s = el('div', 'notice', `<span>${esc(t('lookup.didYouMean'))}</span>`);
    s.style.justifyContent = 'center';
    for (const w of data.suggestions) s.appendChild(chip(w));
    box.appendChild(s);
  }
  if (state.group) {
    const p = el('p', '', `<a href="javascript:void 0">${esc(t('lookup.searchAll'))}</a>`);
    p.firstChild.onclick = () => setGroup(0);
    box.appendChild(p);
  }
  return box;
}

/** Render a /api/lookup response into ``box``. */
export function renderResults(data, box) {
  box.innerHTML = '';
  const frag = document.createDocumentFragment();
  frag.appendChild(wordHead(data));
  notices(data, frag);
  if (!data.results.length) frag.appendChild(emptyState(data));
  data.results.forEach((r, i) => frag.appendChild(makeCard(r, i > 0)));
  if (data.results.length && data.missing.length) {
    frag.appendChild(el('div', 'missing', esc(t('lookup.missing', { list: joinList(data.missing) }))));
  }
  if (data.not_ready.length) {
    frag.appendChild(el('div', 'missing', esc(t('lookup.notReady', { list: joinList(data.not_ready) }))));
  }
  box.appendChild(frag);
}

function makeCard(res, clamp) {
  const art = el('article', 'card' + (res.audio_only ? ' audio' : ''));
  art.id = 'd-' + res.dict;
  if (LS.get('collapsed', {})[res.dict]) art.classList.add('collapsed');
  const keys = [...new Set(res.entries.map((e) => e.key))].join(' · ');
  art.innerHTML = `<header title="${esc(t('card.toggle'))}"><span class="dname">${esc(res.name)}</span>
    <span class="dkey">${esc(keys)}</span><span class="caret">▼</span></header>
    <div class="card-body"><div class="host"></div></div>
    <button class="expand" hidden>${esc(t('card.expand'))}</button>`;
  art.querySelector('header').onclick = () => {
    art.classList.toggle('collapsed');
    const c = LS.get('collapsed', {});
    if (art.classList.contains('collapsed')) c[res.dict] = 1; else delete c[res.dict];
    LS.set('collapsed', c);
  };

  const host = art.querySelector('.host');
  if (isDark()) host.dataset.dark = '';
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = ['/static/entry.css', ...res.css].map((h) => `<link rel="stylesheet" href="${esc(h)}">`).join('')
    + `<style class="user">${entryUserCss()}</style>`
    + '<div class="mdx-root">' + res.entries.map((e) => e.html).join('<hr class="mdx-sep">') + '</div>';
  revealWhenStyled(host, root);
  if (clamp) clampLong(art);
  root.addEventListener('click', (e) => onEntryClick(e, res, root));
  return art;
}

// avoid a flash of unstyled content: show the entry once its stylesheets loaded (500 ms at most)
function revealWhenStyled(host, root) {
  const links = [...root.querySelectorAll('link[rel="stylesheet"]')];
  if (!links.length) return;
  host.style.visibility = 'hidden';
  let pending = links.length;
  const reveal = () => { host.style.visibility = ''; };
  const timer = setTimeout(reveal, 500);
  for (const l of links) {
    const done = () => { if (--pending <= 0) { clearTimeout(timer); reveal(); } };
    l.addEventListener('load', done, { once: true });
    l.addEventListener('error', done, { once: true });
  }
}

// long entries in secondary dictionaries are clamped so every dictionary stays within reach
function clampLong(art) {
  const body = art.querySelector('.card-body');
  const more = art.querySelector('.expand');
  const check = () => {
    if (body.scrollHeight > CLAMP_PX && !art.dataset.expanded) { art.classList.add('clamped'); more.hidden = false; }
  };
  setTimeout(check, 60);
  setTimeout(check, 600);
  more.onclick = () => { art.dataset.expanded = '1'; art.classList.remove('clamped'); more.hidden = true; };
}

function onEntryClick(e, res, root) {
  const a = e.target.closest('a');
  const href = (a?.getAttribute('href') || '').trim();
  if (!href) return;
  e.preventDefault();
  if (/^sound:\/\//i.test(href)) {
    const path = href.replace(/^sound:\/\//i, '').replace(/\\/g, '/').replace(/^\/+/, '');
    const word = (a.previousSibling?.textContent || '').trim().split(/[|,]/).pop().trim();
    playSound(res.dict, path, word || state.current?.headword);
  } else if (/^(entry|bword):\/\//i.test(href)) {
    let target = href.replace(/^(entry|bword):\/\//i, '');
    try { target = decodeURIComponent(target); } catch { /* keep raw */ }
    if (target.startsWith('#')) scrollToAnchor(root, target.slice(1));
    else if (target.split('#')[0].trim()) search(target.split('#')[0].trim());
  } else if (href.startsWith('#')) {
    scrollToAnchor(root, href.slice(1));
  } else if (/^https?:\/\//i.test(href)) {
    window.open(href, '_blank', 'noopener');
  }
}

function scrollToAnchor(root, id) {
  let target = null;
  try {
    const q = CSS.escape(id);
    target = root.getElementById(id) || root.querySelector(`[name="${q}"], [bookmark="${q}"], [eid="${q}"]`);
  } catch { /* invalid selector */ }
  if (target) window.scrollTo({ top: target.getBoundingClientRect().top + window.scrollY - 130, behavior: 'smooth' });
}
