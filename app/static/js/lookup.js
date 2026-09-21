// Lookup view (#/ and #/w/<word>), the search box with suggestions, recent words and the
// "select text -> look it up" popup.
import { emit, on } from './bus.js';
import { renderResults } from './entry.js';
import { t } from './i18n.js';
import { search } from './nav.js';
import { prefs } from './prefs.js';
import { groupParams, refreshStatus, state } from './state.js';
import { $, api, debounce, esc } from './util.js';

let seq = 0;
let onHome = false;  // the home page is showing (its stats follow status updates)

export async function show(word, record) {
  const my = ++seq;
  onHome = false;
  $('#q').value = word;
  document.title = `${word} - MyDict`;
  const box = $('#results');
  const skeleton = setTimeout(() => {
    if (my === seq) box.innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
  }, 150);
  let data;
  try {
    data = await api('/api/lookup?' + groupParams(new URLSearchParams({ q: word, record: String(!!record) })));
  } catch (e) {
    if (my === seq) box.innerHTML = `<div class="empty">${esc(t('lookup.failed', { msg: e.message }))}</div>`;
    return;
  } finally {
    clearTimeout(skeleton);
  }
  if (my !== seq) return;
  state.current = data;
  renderResults(data, box);
  renderJump(data);
  window.scrollTo(0, 0);
  if (record && data.results.length) emit('words-changed');
}

export function home() {
  seq++;
  onHome = true;
  state.current = null;
  document.title = t('app.title');
  $('#q').value = '';
  $('#jumpBlock').hidden = true;
  const st = state.status?.stats || { words: 0, lookups: 0, exported: 0 };
  const ready = state.dicts.filter((d) => d.enabled && d.status === 'ready').length;
  $('#results').innerHTML = `
    <div class="home">
      <h2>${esc(t('home.title'))}</h2>
      <p class="muted">${esc(t('home.intro', { n: ready }))}</p>
      <div class="stats">
        <div class="stat"><b>${st.words}</b><span>${esc(t('home.statWords'))}</span></div>
        <div class="stat"><b>${st.lookups}</b><span>${esc(t('home.statLookups'))}</span></div>
        <div class="stat"><b>${st.exported}</b><span>${esc(t('home.statExported'))}</span></div>
      </div>
      <ul class="tips">
        <li>${t('home.tip1')}</li><li>${t('home.tip2')}</li><li>${t('home.tip3')}</li><li>${t('home.tip4')}</li>
      </ul>
    </div>`;
}

/** Re-render the current page in a new language without querying again. */
export function rerender() {
  if (state.view !== 'lookup') return;
  if (state.current) { renderResults(state.current, $('#results')); renderJump(state.current); } else home();
  refreshRecent();
}

function renderJump(data) {
  const block = $('#jumpBlock');
  block.hidden = !data?.results.length;
  if (block.hidden) return;
  const ul = $('#jumpList');
  ul.innerHTML = '';
  for (const r of data.results) {
    const li = document.createElement('li');
    li.innerHTML = `<a href="javascript:void 0"><span>${esc(r.name)}</span><span class="n">${r.entries.length}</span></a>`;
    li.firstChild.onclick = () => {
      const card = document.getElementById('d-' + r.dict);
      card?.classList.remove('collapsed');
      card?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
    ul.appendChild(li);
  }
  for (const name of data.missing) {
    const li = document.createElement('li');
    li.className = 'miss';
    li.innerHTML = `<a><span>${esc(name)}</span><span class="n">—</span></a>`;
    ul.appendChild(li);
  }
}

export async function refreshRecent() {
  let words;
  try { words = await api('/api/recent?limit=25'); } catch { return; }
  const ul = $('#recentList');
  ul.innerHTML = words.length
    ? words.map((w) => `<li><a href="#/w/${encodeURIComponent(w)}">${esc(w)}</a></li>`).join('')
    : `<li class="muted small" style="padding:4px 8px">${esc(t('lookup.noRecent'))}</li>`;
}

/* ---------------- search box & suggestions ---------------- */
const sugg = { items: [], active: -1, seq: 0 };

const fetchSuggest = debounce(async (text) => {
  const my = ++sugg.seq;
  if (!text.trim()) { hideSuggest(); return; }
  let items;
  try { items = await api('/api/suggest?' + groupParams(new URLSearchParams({ q: text, limit: 10 }))); } catch { return; }
  if (my !== sugg.seq || $('#q').value !== text || document.activeElement !== $('#q')) return;
  sugg.items = items;
  sugg.active = -1;
  renderSuggest(text);
}, 90);

function renderSuggest(text) {
  const ul = $('#suggest');
  if (!sugg.items.length) { hideSuggest(); return; }
  const n = text.trim().length;
  ul.innerHTML = sugg.items.map((w, i) => {
    const head = w.slice(0, n), rest = w.slice(n);
    const same = head.toLowerCase() === text.trim().toLowerCase();
    return `<li role="option" data-i="${i}" class="${i === sugg.active ? 'active' : ''}">${same ? `<mark>${esc(head)}</mark>${esc(rest)}` : esc(w)}</li>`;
  }).join('');
  ul.hidden = false;
}

function hideSuggest() {
  sugg.seq++;
  sugg.items = [];
  sugg.active = -1;
  $('#suggest').hidden = true;
}

function setupSearchBox() {
  const q = $('#q');
  $('#searchForm').addEventListener('submit', (e) => {
    e.preventDefault();
    search(sugg.active >= 0 ? sugg.items[sugg.active] : q.value);
  });
  q.addEventListener('input', () => fetchSuggest(q.value));
  q.addEventListener('blur', () => setTimeout(hideSuggest, 120));
  q.addEventListener('keydown', (e) => {
    if (e.isComposing) return;  // IME is composing: Enter / arrows belong to the IME
    const n = sugg.items.length;
    if (e.key === 'ArrowDown' && n) { e.preventDefault(); sugg.active = (sugg.active + 1) % n; renderSuggest(q.value); }
    else if (e.key === 'ArrowUp' && n) { e.preventDefault(); sugg.active = (sugg.active - 1 + n) % n; renderSuggest(q.value); }
    else if (e.key === 'Escape') { if (!$('#suggest').hidden) hideSuggest(); else q.value = ''; }
  });
  const ul = $('#suggest');
  ul.addEventListener('mousedown', (e) => e.preventDefault());
  ul.addEventListener('click', (e) => {
    const li = e.target.closest('li');
    if (li) search(sugg.items[Number(li.dataset.i)]);
  });
  document.addEventListener('keydown', (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
    if (e.key === '/' && !e.ctrlKey && !e.metaKey && !typing && !document.querySelector('dialog[open]')) {
      e.preventDefault();
      q.focus();
      q.select();
    }
  });
}

/* ---------------- selected text -> lookup popup ---------------- */
function selectedText(e) {
  let s = '';
  try {
    const root = e.target.shadowRoot;
    s = (root?.getSelection ? root.getSelection() : document.getSelection()).toString();
  } catch { /* ignore */ }
  if (!s) { try { s = document.getSelection().toString(); } catch { s = ''; } }
  return s.replace(/\s+/g, ' ').trim().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '');
}

function setupSelectionPopup() {
  const pop = $('#selPop'), btn = $('#selPopBtn');
  let text = '';
  const onUp = (e) => {
    if (!prefs.selPopup) return;
    setTimeout(() => {
      const s = selectedText(e);
      if (!s || s.length > 60) { pop.hidden = true; return; }
      text = s;
      btn.textContent = t('sel.lookup', { text: s.length > 24 ? s.slice(0, 24) + '…' : s });
      pop.hidden = false;
      pop.style.left = Math.max(8, Math.min(e.clientX, window.innerWidth - pop.offsetWidth - 8)) + 'px';
      pop.style.top = Math.min(e.clientY + 14, window.innerHeight - 40) + 'px';
    }, 10);
  };
  $('#results').addEventListener('mouseup', onUp);
  $('#bangResults').addEventListener('mouseup', onUp);
  btn.addEventListener('mousedown', (e) => e.preventDefault());
  btn.addEventListener('click', () => { pop.hidden = true; search(text); });
  document.addEventListener('mousedown', (e) => { if (!pop.contains(e.target)) pop.hidden = true; });
  window.addEventListener('scroll', () => { pop.hidden = true; }, { passive: true });
  on('prefs', (p) => { if (!p.selPopup) pop.hidden = true; });
}

export function setup() {
  setupSearchBox();
  setupSelectionPopup();
  on('before-search', hideSuggest);
  on('group-changed', () => { if (state.view === 'lookup' && state.current) show(state.current.query, false); });
  on('words-changed', () => { refreshRecent(); refreshStatus(); });
  on('status', () => { if (state.view === 'lookup' && onHome) home(); });
}
