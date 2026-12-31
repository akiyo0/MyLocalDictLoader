// Sentence page (#/s/<text>): every word is a button, phrases are linked ("came" + "on"),
// likely-unknown words are pre-selected, the selected unit's entry is shown below,
// and the selection can be added to the word book in one go.
import { emit, on } from './bus.js';
import { renderResults } from './entry.js';
import { t } from './i18n.js';
import { lookupWhole } from './nav.js';
import { groupParams, state } from './state.js';
import { $, api, debounce, esc, toast } from './util.js';

const bang = { text: '', tokens: [], units: [], initial: [], cur: null, translation: '', seq: 0, cache: new Map() };

let entrySeq = 0;
const unitKey = (u) => u.idx.join(',') + ':' + u.text;

export async function show(text, regroup = false) {
  const previous = new Map();
  if (regroup) for (const u of bang.units) if (u.found) previous.set(unitKey(u), u.sel);
  const my = ++bang.seq;
  entrySeq++;
  $('#bangAdd').disabled = true;
  $('#bangAi').classList.remove('busy');
  $('#bangAi').disabled = true;
  updateAiButton();
  Object.assign(bang, { text, tokens: [], units: [], cur: null, translation: '' });
  bang.cache.clear();
  $('#q').value = text;
  document.title = t('bang.pageTitle');
  $('#bangTokens').innerHTML = `<span class="muted">${esc(t('bang.splitting'))}</span>`;
  $('#bangChips').innerHTML = '';
  $('#bangResults').innerHTML = '';
  $('#bangTrans').hidden = true;
  let res;
  try {
    res = await api('/api/bang', { json: { text, group: state.group } });
  } catch (e) {
    if (my === bang.seq) $('#bangTokens').innerHTML = `<span class="muted">${esc(t('bang.failed', { msg: e.message }))}</span>`;
    return;
  }
  if (my !== bang.seq) return;
  $('#bangAi').disabled = false;
  apply(res, previous);
  updateAiButton();
  if (!regroup && state.settings.llm?.configured && state.settings.llm.auto) runAi();
}

export function rerender() {
  if (state.view !== 'bang') return;
  document.title = t('bang.pageTitle');
  updateAiButton();
  if (bang.tokens.length) { render(); showCurrent(); }
}

function updateAiButton() {
  const ai = $('#bangAi');
  if (ai.classList.contains('busy')) return;
  ai.textContent = '✨ ' + t('bang.ai');
  ai.title = t(state.settings.llm?.configured ? 'bang.aiTitle' : 'bang.aiNotConfigured');
}

function apply(res, previous) {
  bang.tokens = res.tokens;
  bang.units = res.units;
  bang.initial = res.units.filter((u) => u.sel).map((u) => u.id);
  if (previous) {
    for (const u of bang.units) {
      if (u.found && previous.has(unitKey(u))) u.sel = previous.get(unitKey(u));
    }
  }
  bang.translation = res.translation || '';
  bang.cur = selected()[0]?.id ?? null;
  render();
  showCurrent();
}

function selected() {
  const first = (u) => Math.min(...u.idx);
  return bang.units.filter((u) => u.sel).sort((a, b) => first(a) - first(b));
}

const unitById = (id) => bang.units.find((u) => u.id === id);

function render() {
  const focused = document.activeElement?.closest('#bangTokens .tk, #bangChips button')?.dataset.focus;
  const sel = selected();
  // one colour per selected multi-token unit so several phrases stay distinguishable
  const phColor = new Map();
  sel.filter((u) => u.idx.length > 1).forEach((u, n) => u.idx.forEach((i) => { if (!phColor.has(i)) phColor.set(i, n % 4); }));
  const onTok = new Set(sel.flatMap((u) => u.idx));
  const linked = new Set(bang.units.filter((u) => u.idx.length > 1).flatMap((u) => u.idx));
  const curTok = new Set(unitById(bang.cur)?.idx || []);
  const wordUnit = new Map(bang.units.filter((u) => u.idx.length === 1).map((u) => [u.idx[0], u]));

  const box = $('#bangTokens');
  box.innerHTML = '';
  bang.tokens.forEach((tk, i) => {
    if (tk.k === 'w' || tk.k === 'c') {
      const b = document.createElement('button');
      const wu = wordUnit.get(i);
      b.className = ['tk', onTok.has(i) && 'on', phColor.has(i) && 'ph' + phColor.get(i), linked.has(i) && 'linked',
        curTok.has(i) && 'cur', wu && !wu.found && 'miss', wu?.seen && 'seen'].filter(Boolean).join(' ');
      b.textContent = tk.t;
      b.dataset.i = i;
      b.dataset.focus = 'token-' + i;
      b.setAttribute('aria-pressed', String(onTok.has(i)));
      const hints = bang.units.filter((u) => u.idx.includes(i))
        .map((u) => (u.query !== u.text || u.gloss) ? `${u.query}${u.gloss ? ': ' + u.gloss : ''}` : '').filter(Boolean);
      if (wu?.seen) hints.push(t('bang.inWordbook'));
      b.title = hints.join('\n');
      box.appendChild(b);
    } else if (tk.k === 'p' || tk.k === 'n') {
      const s = document.createElement('span');
      s.className = tk.k === 'p' ? 'tk-p' : 'tk-n';
      s.textContent = tk.t;
      box.appendChild(s);
    }
  });

  const tr = $('#bangTrans');
  tr.hidden = !bang.translation;
  tr.innerHTML = bang.translation ? `<b>${esc(t('bang.translation'))}</b>${esc(bang.translation)}` : '';

  const chips = $('#bangChips');
  chips.innerHTML = sel.length ? '' : `<span class="bang-empty">${esc(t('bang.noneSelected'))}</span>`;
  for (const u of sel) {
    const c = document.createElement('span');
    c.className = 'uchip' + (u.id === bang.cur ? ' cur' : '') + (u.found ? '' : ' miss');
    c.title = u.found ? t('bang.chipTitle', { q: u.query }) : t('bang.notInDict');
    const label = u.query.toLowerCase() !== u.text.toLowerCase() ? `${u.text} → ${u.query}` : u.query;
    c.innerHTML = `<button class="pick" data-focus="pick-${u.id}" aria-pressed="${u.id === bang.cur}">${esc(label)}${u.gloss ? `<span class="g">${esc(u.gloss)}</span>` : ''}</button>`
      + `<button class="x" data-focus="remove-${u.id}" title="${esc(t('bang.deselect'))}" aria-label="${esc(t('bang.deselect'))}">✕</button>`;
    c.onclick = (e) => {
      if (e.target.closest('.x')) { toggle(u, false); return; }
      bang.cur = u.id;
      render();
      showCurrent();
    };
    chips.appendChild(c);
  }
  if (focused) (document.querySelector(`[data-focus="${focused}"]`) || chips.querySelector('.pick') || box.querySelector('.tk'))?.focus({ preventScroll: true });
  const n = sel.filter((u) => u.found).length;
  const add = $('#bangAdd');
  add.disabled = !n;
  add.textContent = n ? t('bang.addN', { n }) : t('bang.add');
}

function toggle(u, on) {
  u.sel = on === undefined ? !u.sel : on;
  if (u.sel) bang.cur = u.id;
  else if (bang.cur === u.id) bang.cur = selected()[0]?.id ?? null;
  render();
  showCurrent();
}

// a click on any token of a phrase toggles the whole phrase; Alt / right-click / long-press picks the single word
function onToken(i, single) {
  let u = null;
  if (!single) {
    u = bang.units.find((x) => x.idx.length > 1 && x.idx.includes(i) && x.sel)
      || bang.units.find((x) => x.idx.length > 1 && x.idx.includes(i));
  }
  u = u || bang.units.find((x) => x.idx.length === 1 && x.idx[0] === i);
  if (!u) {
    const text = bang.tokens[i].t;
    u = { id: Math.max(-1, ...bang.units.map((x) => x.id)) + 1, idx: [i], text, query: text,
      kind: 'word', found: true, sel: false, seen: false, gloss: '' };
    bang.units.push(u);
  }
  toggle(u);
}

async function showCurrent() {
  const my = ++entrySeq;
  const box = $('#bangResults');
  const u = unitById(bang.cur);
  if (!u) { box.innerHTML = ''; return; }
  const key = `${u.query}|${state.group}`;
  let data = bang.cache.get(key);
  if (!data) {
    box.replaceChildren();
    try {
      data = await api('/api/lookup?' + groupParams(new URLSearchParams({ q: u.query, record: 'false' })));
    } catch (e) {
      if (my !== entrySeq) return;
      box.innerHTML = `<div class="empty">${esc(t('lookup.failed', { msg: e.message }))}</div>`;
      return;
    }
    if (my !== entrySeq) return;
    bang.cache.set(key, data);
  }
  renderResults(data, box);
}

async function runAi() {
  if (!state.settings.llm?.configured) {
    toast(t('bang.aiNotConfigured'), true);
    location.hash = '#/settings';
    return;
  }
  const btn = $('#bangAi');
  if (btn.classList.contains('busy')) return;
  const my = bang.seq;
  btn.classList.add('busy');
  btn.textContent = '✨ ' + t('bang.aiBusy');
  try {
    const res = await api('/api/bang/ai', { json: { text: bang.text, group: state.group }, timeout: 120000 });
    if (my !== bang.seq) return;
    bang.cache.clear();
    apply(res);
    toast(t('bang.aiDone'));
  } catch (e) {
    if (my === bang.seq) toast(t('bang.aiFailed', { msg: e.message }), true);
  } finally {
    if (my === bang.seq) {
      btn.classList.remove('busy');
      updateAiButton();
    }
  }
}

async function addSelected() {
  const my = bang.seq;
  const sel = selected().filter((u) => u.found);
  if (!sel.length) return;
  $('#bangAdd').disabled = true;
  try {
    const r = await api('/api/words/add', { json: { group: state.group, items: sel.map((u) => ({ query: u.query, form: u.text })) } });
    emit('words-changed');
    if (my !== bang.seq) return;
    const added = new Set(r.added.map((w) => w.toLowerCase()));
    for (const u of bang.units) if (added.has(u.query.toLowerCase())) u.seen = true;
    toast(t('bang.added', { n: r.added.length }) + (r.missing.length ? t('bang.addedMissing', { n: r.missing.length }) : ''));
  } catch (e) {
    toast(t('bang.addFailed', { msg: e.message }), true);
  }
  render();
}

export function setup() {
  const box = $('#bangTokens');
  box.addEventListener('click', (e) => {
    const b = e.target.closest('.tk');
    if (b) onToken(Number(b.dataset.i), e.altKey || e.shiftKey);
  });
  box.addEventListener('contextmenu', (e) => {
    const b = e.target.closest('.tk');
    if (!b) return;
    e.preventDefault();
    onToken(Number(b.dataset.i), true);
  });
  $('#bangAi').onclick = runAi;
  $('#bangAdd').onclick = addSelected;
  $('#bangClear').onclick = () => {
    for (const u of bang.units) u.sel = false;
    bang.cur = null;
    render();
    showCurrent();
  };
  $('#bangReset').onclick = () => {
    const init = new Set(bang.initial);
    for (const u of bang.units) u.sel = init.has(u.id);
    bang.cur = selected()[0]?.id ?? null;
    render();
    showCurrent();
  };
  $('#bangWhole').onclick = () => lookupWhole(bang.text);
  on('navigation', () => { bang.seq++; entrySeq++; });
  on('group-changed', () => { if (state.view === 'bang') show(bang.text, true); });
  on('settings', () => { if (state.view === 'bang') updateAiButton(); });
  // keep the sticky selection bar just under the (variable-height) top bar
  const setTop = () => document.documentElement.style.setProperty('--topbar-h', $('.topbar').offsetHeight + 'px');
  setTop();
  window.addEventListener('resize', debounce(setTop, 100));
}
