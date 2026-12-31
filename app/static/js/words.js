// Word book (#/words): every word found by a lookup, with counts, and batch actions.
import { exportText, openPreview } from './anki.js';
import { emit, on } from './bus.js';
import { fmtTime, joinList, t } from './i18n.js';
import { state } from './state.js';
import { $, api, debounce, esc, toast } from './util.js';

const PAGE = 200;
const wb = { items: [], total: 0, selected: new Set(), seq: 0 };

export function show() {
  document.title = t('words.pageTitle');
  load(true);
}

export function rerender() {
  if (state.view === 'words') { document.title = t('words.pageTitle'); render(); }
}

async function load(reset) {
  const my = ++wb.seq;
  const params = new URLSearchParams({
    q: $('#wq').value.trim(), status: $('#wstatus').value, sort: $('#wsort').value,
    limit: PAGE, offset: reset ? 0 : wb.items.length,
  });
  let data;
  try { data = await api('/api/words?' + params); } catch (e) { toast(t('words.loadFailed', { msg: e.message }), true); return; }
  if (my !== wb.seq) return;
  wb.items = (reset ? [] : wb.items).concat(data.items);
  wb.total = data.total;
  const keep = new Set(wb.items.map((i) => i.word));
  for (const w of [...wb.selected]) if (!keep.has(w)) wb.selected.delete(w);
  render();
}

function render() {
  $('#wbody').innerHTML = wb.items.map((it) => {
    const sel = wb.selected.has(it.word);
    const forms = it.forms.length ? `<span class="forms">← ${esc(it.forms.join(', '))}</span>` : '';
    return `<tr data-w="${esc(it.word)}" class="${sel ? 'sel' : ''}">
      <td class="c-check"><input type="checkbox" ${sel ? 'checked' : ''} aria-label="${esc(t('words.select'))}"></td>
      <td><a class="w" href="#/w/${encodeURIComponent(it.word)}">${esc(it.word)}</a>${forms}</td>
      <td class="c-num">${it.count}</td>
      <td class="c-time" title="${esc(t('words.firstAt', { time: fmtTime(it.first_at) }))}">${esc(fmtTime(it.last_at))}</td>
      <td class="c-dicts">${esc(joinList(it.dict_names))}</td>
      <td class="c-status"><span class="badge${it.anki_at ? ' ok' : ''}">${esc(t(it.anki_at ? 'words.exported' : 'words.notExported'))}</span></td>
    </tr>`;
  }).join('');
  const empty = $('#wempty');
  empty.hidden = wb.items.length > 0;
  empty.textContent = t(($('#wq').value || $('#wstatus').value !== 'all') ? 'words.noMatch' : 'words.empty');
  const more = $('#btnLoadMore');
  more.hidden = wb.items.length >= wb.total;
  more.textContent = t('words.loadMore', { n: wb.items.length, total: wb.total });
  updateSelection();
}

function updateSelection() {
  const n = wb.selected.size;
  $('#selInfo').textContent = n ? t('words.selected', { n }) : t('words.total', { n: wb.total });
  $('#btnPreview').disabled = !n;
  const all = $('#checkAll');
  all.title = t('words.selectLoaded', { n: wb.items.length, total: wb.total });
  all.setAttribute('aria-label', all.title);
  all.checked = n > 0 && wb.items.every((i) => wb.selected.has(i.word));
  all.indeterminate = n > 0 && !all.checked;
}

async function runAction(act) {
  const words = [...wb.selected];
  if (!words.length) { toast(t('words.selectFirst'), true); return; }
  try {
    if (act === 'export') {
      await exportText(words);
    } else if (act === 'mark' || act === 'unmark') {
      await api('/api/words/anki', { json: { words, done: act === 'mark' } });
      toast(t(act === 'mark' ? 'words.marked' : 'words.unmarked'));
      emit('words-changed');
    } else if (act === 'delete') {
      if (!confirm(t('words.confirmDelete', { n: words.length }))) return;
      await api('/api/words/delete', { json: { words } });
      wb.selected.clear();
      toast(t('toast.deleted'));
      emit('words-changed');
    }
  } catch (e) {
    toast(t('toast.actionFailed', { msg: e.message }), true);
  }
}

export function setup() {
  $('#wq').addEventListener('input', debounce(() => load(true), 200));
  $('#wstatus').addEventListener('change', () => { wb.selected.clear(); load(true); });
  $('#wsort').addEventListener('change', () => load(true));
  $('#btnLoadMore').addEventListener('click', () => load(false));
  const body = $('#wbody');
  body.addEventListener('change', (e) => {
    if (e.target.type !== 'checkbox') return;
    const tr = e.target.closest('tr');
    if (e.target.checked) wb.selected.add(tr.dataset.w); else wb.selected.delete(tr.dataset.w);
    tr.classList.toggle('sel', e.target.checked);
    updateSelection();
  });
  body.addEventListener('click', (e) => {  // clicking anywhere on a row toggles it
    if (e.target.closest('a,input')) return;
    const cb = e.target.closest('tr')?.querySelector('input');
    if (!cb) return;
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event('change', { bubbles: true }));
  });
  $('#checkAll').addEventListener('change', (e) => {
    if (e.target.checked) for (const i of wb.items) wb.selected.add(i.word); else wb.selected.clear();
    render();
  });
  $('#btnPreview').addEventListener('click', () => openPreview([...wb.selected]));

  const menu = $('#moreMenu');
  function showMenu(show) {
    menu.hidden = !show;
    $('#btnMore').setAttribute('aria-expanded', String(show));
    if (show) {
      menu.style.right = '0';
      if (menu.getBoundingClientRect().left < 8) menu.style.right = 'auto';
    }
  }
  $('#btnMore').addEventListener('click', (e) => { e.stopPropagation(); showMenu(menu.hidden); });
  document.addEventListener('click', () => showMenu(false));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !menu.hidden) { showMenu(false); $('#btnMore').focus(); }
  });
  menu.addEventListener('click', (e) => {
    const act = e.target.dataset.act;
    if (!act) return;
    showMenu(false);
    runAction(act);
  });
  on('words-changed', () => { if (state.view === 'words') load(true); });
}
