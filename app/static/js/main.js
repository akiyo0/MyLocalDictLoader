// Entry point: wires the modules together, routes on the URL hash and watches index building.
import * as anki from './anki.js';
import { stopPlayback } from './audio.js';
import * as bang from './bang.js';
import { emit, on } from './bus.js';
import * as groups from './groups.js';
import { applyI18n, joinList, t } from './i18n.js';
import * as lookup from './lookup.js';
import { consumeRecord } from './nav.js';
import { applyPrefs, loadFonts } from './prefs.js';
import * as settings from './settings.js';
import { loadAll, refreshStatus, reloadDicts, state } from './state.js';
import * as words from './words.js';
import { $, $$, esc, isTouch, sleep } from './util.js';

const VIEWS = ['lookup', 'bang', 'words', 'settings'];

function showView(name) {
  state.view = name;
  for (const v of VIEWS) $('#view-' + v).hidden = v !== name;
  for (const a of $$('.nav a')) a.classList.toggle('active', a.dataset.nav === name);
  $('#groupbar').hidden = name !== 'lookup' && name !== 'bang';
}

function decode(s) {
  try { return decodeURIComponent(s); } catch { return s; }
}

function route() {
  stopPlayback();
  emit('navigation');
  const h = location.hash || '#/';
  const record = consumeRecord();
  let m;
  if ((m = h.match(/^#\/w\/(.+)$/))) { showView('lookup'); lookup.show(decode(m[1]), record); }
  else if ((m = h.match(/^#\/s\/(.+)$/))) { showView('bang'); bang.show(decode(m[1])); }
  else if (h === '#/words') { showView('words'); words.show(); }
  else if (h === '#/settings') { showView('settings'); settings.show(); }
  else { showView('lookup'); lookup.home(); }
}

/* ---------------- dictionary loading banner ---------------- */
let polling = false;

async function pollStatus() {
  if (polling) return;
  polling = true;
  const banner = $('#banner');
  try {
    for (let i = 0; i < 4000; i++) {
      try {
        await refreshStatus();
        await reloadDicts();
      } catch { /* server restarting: keep trying */ }
      if (!state.status?.loading) break;
      const busy = state.dicts.filter((d) => d.status === 'pending' || d.status === 'indexing').map((d) => d.name);
      banner.hidden = false;
      banner.textContent = t('banner.indexing', { list: joinList(busy) || t('banner.scanning') });
      await sleep(1500);
    }
  } finally {
    polling = false;
  }
  const errs = state.dicts.filter((d) => d.error);
  banner.hidden = !errs.length;
  if (errs.length) banner.textContent = t('banner.errors', { n: errs.length, list: joinList(errs.map((d) => d.name)) });
  if (state.view === 'lookup' && state.current?.not_ready.length) lookup.show(state.current.query, false);
}

function updateWordCount() {
  $('#wordCount').textContent = state.status?.stats.words || '';
}

function onLangChange() {
  applyI18n(document);
  updateWordCount();
  lookup.rerender();
  bang.rerender();
  words.rerender();
  settings.rerender();
  if (!$('#banner').hidden && !polling) pollStatus();
}

async function init() {
  applyPrefs();
  applyI18n(document);
  for (const m of [lookup, groups, bang, words, anki, settings]) m.setup();
  on('status', updateWordCount);
  on('lang', onLangChange);
  on('rescan', pollStatus);
  on('group-changed', stopPlayback);
  try {
    await Promise.all([loadAll(), loadFonts()]);
  } catch (e) {
    $('#results').innerHTML = `<div class="empty">${esc(t('err.serverDown', { msg: e.message }))}</div>`;
    return;
  } finally {
    document.documentElement.classList.remove('booting');
  }
  applyPrefs();
  updateWordCount();
  emit('groups', state.groups);
  lookup.refreshRecent();
  window.addEventListener('hashchange', route);
  route();
  if (state.status.loading || state.dicts.some((d) => d.error)) pollStatus();
  if (!/^#\/[ws]\//.test(location.hash) && !isTouch()) $('#q').focus();
}

init();
