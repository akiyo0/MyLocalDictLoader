// Settings page (#/settings): dictionaries, groups, interface, lookup, AI model, Anki, about.
import { ankiConnect, ankiInvoke, pickFields, pickModel } from './anki.js';
import { emit, on } from './bus.js';
import { joinList, lang, LANGS, setLang, t } from './i18n.js';
import { fonts, loadFonts, prefs, setPref } from './prefs.js';
import { dictName, reloadGroups, saveDictOrder, saveSettings, settingsSaved, state } from './state.js';
import { $, $$, api, debounce, esc, toast } from './util.js';

const LLM_MODELS = {
  anthropic: ['claude-opus-5', 'claude-sonnet-5', 'claude-haiku-4-5'],
  openai: ['deepseek-chat', 'qwen-plus', 'moonshot-v1-8k'],
};
const SIZES = [13, 14, 15, 16, 17, 18, 20, 22];
const ankiMeta = { loaded: false };

/** Set a form control's value unless the user is editing it right now. */
function setValue(el, v) {
  if (el === document.activeElement || el.dataset.unsaved) return;
  if (el.type === 'checkbox') el.checked = !!v; else el.value = v ?? '';
}

export function show() {
  document.title = t('settings.pageTitle');
  render();
}

export function rerender() {
  if (state.view === 'settings') show();
}

function render() {
  renderInterface();
  renderDictList();
  renderGroupList();
  renderQuery();
  renderLlm();
  renderAnki();
  renderAbout();
}

/* ---------------- interface (per browser) ---------------- */
function renderInterface() {
  $('#apLang').innerHTML = Object.entries(LANGS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  $('#apLang').value = lang();
  $('#apTheme').value = prefs.theme;
  const font = $('#apFont');
  font.innerHTML = `<option value="">${esc(t('ui.fontSystem'))}</option>`
    + fonts.map((f) => `<option value="${esc(f.id)}">${esc(f.names[lang()] || f.file)}</option>`).join('');
  font.value = fonts.some((f) => f.id === prefs.font) ? prefs.font : '';
  $('#apFontHint').textContent = fonts.length
    ? t('ui.fontHint', { dir: state.status?.font_dir || '' })
    : t('ui.fontNone', { dir: state.status?.font_dir || '' });
  $('#apSize').innerHTML = `<option value="0">${esc(t('ui.sizeDefault'))}</option>`
    + SIZES.map((n) => `<option value="${n}">${n}px</option>`).join('');
  $('#apSize').value = String(prefs.size);
  $('#apDictFont').checked = prefs.dictFont;
  $('#apDictFont').disabled = !prefs.font;
  $('#apSelPopup').checked = prefs.selPopup;
}

function setupInterface() {
  $('#apLang').onchange = (e) => {
    setLang(e.target.value);
    emit('lang', e.target.value);
  };
  $('#apTheme').onchange = (e) => setPref('theme', e.target.value);
  $('#apFont').onchange = (e) => { setPref('font', e.target.value); renderInterface(); };
  $('#apSize').onchange = (e) => setPref('size', Number(e.target.value));
  $('#apDictFont').onchange = (e) => setPref('dictFont', e.target.checked);
  $('#apSelPopup').onchange = (e) => setPref('selPopup', e.target.checked);
  $('#btnFontsReload').onclick = async () => { await loadFonts(); renderInterface(); toast(t('ui.fontsReloaded', { n: fonts.length })); };
}

/* ---------------- dictionaries ---------------- */
const STATUS_KEYS = { ready: 'dicts.ready', indexing: 'dicts.indexing', pending: 'dicts.pending', error: 'dicts.error' };

function renderDictList() {
  $('#dictDir').textContent = state.status?.dict_dir || '';
  const ul = $('#dictList');
  ul.innerHTML = '';
  if (!state.dicts.length) {
    ul.innerHTML = `<li class="muted">${esc(t('dicts.none'))}</li>`;
    return;
  }
  state.dicts.forEach((d, i) => {
    const st = d.error ? t('dicts.error', { err: d.error }) : t(STATUS_KEYS[d.status]);
    const li = document.createElement('li');
    li.innerHTML = `
      <input type="checkbox" ${d.enabled ? 'checked' : ''} title="${esc(t('dicts.enable'))}">
      <span class="status-dot ${esc(d.status)}" title="${esc(st)}"></span>
      <div class="grow"><div class="dn">${esc(d.name)} ${d.audio_only ? `<span class="badge">${esc(t('dicts.audio'))}</span>` : ''}</div>
      <div class="dm">${esc(t('dicts.entries', { n: d.entries.toLocaleString() }))} · ${esc(d.file)}${d.error || d.status !== 'ready' ? ' · ' + esc(st) : ''}</div></div>
      <div class="arrows"><button class="icon-btn" data-mv="-1" title="${esc(t('dicts.up'))}" ${i === 0 ? 'disabled' : ''}>↑</button>
      <button class="icon-btn" data-mv="1" title="${esc(t('dicts.down'))}" ${i === state.dicts.length - 1 ? 'disabled' : ''}>↓</button></div>`;
    li.querySelector('input').onchange = (e) => { d.enabled = e.target.checked; saveDictOrder(); };
    for (const b of li.querySelectorAll('[data-mv]')) {
      b.onclick = () => {
        const j = i + Number(b.dataset.mv);
        if (j < 0 || j >= state.dicts.length) return;
        [state.dicts[i], state.dicts[j]] = [state.dicts[j], state.dicts[i]];
        renderDictList();
        saveDictOrder();
      };
    }
    ul.appendChild(li);
  });
}

/* ---------------- groups ---------------- */
function renderGroupList() {
  const ul = $('#groupList');
  ul.innerHTML = state.groups.length ? '' : `<li class="muted small">${esc(t('groups.none'))}</li>`;
  for (const g of state.groups) {
    const li = document.createElement('li');
    const names = joinList(g.dicts.map(dictName).filter(Boolean)) || t('groups.empty');
    li.innerHTML = `<div class="grow"><b>${esc(g.name)}</b><div class="muted small">${esc(names)}</div></div>
      <button class="btn small" data-a="edit">${esc(t('btn.edit'))}</button>
      <button class="btn small danger" data-a="del">${esc(t('btn.delete'))}</button>`;
    li.querySelector('[data-a="edit"]').onclick = () => openGroupEditor(g);
    li.querySelector('[data-a="del"]').onclick = async () => {
      if (!confirm(t('groups.confirmDelete', { name: g.name }))) return;
      try {
        await api(`/api/groups/${g.id}`, { method: 'DELETE' });
        await reloadGroups();
        toast(t('toast.deleted'));
      } catch (e) { toast(e.message, true); }
    };
    ul.appendChild(li);
  }
}

function openGroupEditor(g) {
  const ed = $('#groupEditor');
  ed.hidden = false;
  const chosen = new Set(g ? g.dicts : []);
  ed.innerHTML = `
    <input class="input" id="geName" placeholder="${esc(t('groups.namePh'))}" value="${esc(g ? g.name : '')}" style="width:100%">
    <div class="checks">${state.dicts.map((d) => `<label><input type="checkbox" value="${esc(d.id)}" ${chosen.has(d.id) ? 'checked' : ''}> ${esc(d.name)}</label>`).join('')}</div>
    <div class="actions"><button class="btn" id="geCancel">${esc(t('btn.cancel'))}</button><button class="btn primary" id="geSave">${esc(t('btn.save'))}</button></div>`;
  $('#geName').focus();
  $('#geCancel').onclick = () => { ed.hidden = true; };
  $('#geSave').onclick = async () => {
    const name = $('#geName').value.trim();
    if (!name) { toast(t('groups.nameRequired'), true); return; }
    const dicts = $$('.checks input:checked', ed).map((i) => i.value);
    try {
      if (g) await api(`/api/groups/${g.id}`, { method: 'PUT', json: { name, dicts } });
      else await api('/api/groups', { json: { name, dicts } });
      ed.hidden = true;
      await reloadGroups();
      toast(t('toast.saved'));
    } catch (e) { toast(e.message, true); }
  };
}

/* ---------------- lookup ---------------- */
function renderQuery() {
  for (const el of $$('[data-set]')) setValue(el, state.settings[el.dataset.set]);
}

/* ---------------- AI model ---------------- */
function renderLlm() {
  const l = state.settings.llm;
  for (const el of $$('[data-llm]')) setValue(el, l[el.dataset.llm]);
  const p = l.provider || 'anthropic';
  $('#llmModels').innerHTML = LLM_MODELS[p].map((m) => `<option value="${m}">`).join('');
  $('[data-llm="base_url"]').placeholder = t(p === 'anthropic' ? 'llm.urlPhAnthropic' : 'llm.urlPhOpenai');
  $('[data-llm="api_key"]').placeholder = l.configured ? '' : t(p === 'anthropic' ? 'llm.keyPhAnthropic' : 'llm.keyPhOpenai');
}

function setupLlm() {
  for (const el of $$('[data-llm]')) {
    el.addEventListener('change', async () => {
      const k = el.dataset.llm;
      const v = el.type === 'checkbox' ? el.checked : el.value.trim();
      const patch = { [k]: v };
      if (k === 'provider') {  // switch to a sensible model / endpoint for the new provider
        patch.model = LLM_MODELS[v][0];
        patch.base_url = v === 'openai' ? 'https://api.deepseek.com' : '';
        $('[data-llm="base_url"]').value = patch.base_url;
        $('[data-llm="api_key"]').value = '';
      }
      if (k === 'api_key' && v) {
        // Bind a newly entered key to the endpoint visible in this tab.
        patch.provider = $('[data-llm="provider"]').value;
        patch.base_url = $('[data-llm="base_url"]').value.trim();
      }
      el.dataset.unsaved = '1';
      if (!await saveSettings({ llm: patch })) return;
      delete el.dataset.unsaved;
      renderLlm();
      if (k === 'provider' || k === 'base_url') $('#llmState').textContent = t('llm.keyNote');
    });
  }
  $('#btnLlmTest').onclick = async () => {
    const st = $('#llmState');
    if (!await settingsSaved() || $('[data-llm][data-unsaved]')) {
      st.textContent = t('settings.saveFirst');
      return;
    }
    st.textContent = t('llm.testing');
    try {
      const r = await api('/api/llm/test', { method: 'POST', timeout: 120000 });
      st.innerHTML = `<span style="color:var(--ok)">${esc(t('llm.ok'))}</span> ${esc(t('llm.okDetail', { n: r.units, tr: r.translation }))}`;
    } catch (e) {
      st.innerHTML = `<span style="color:var(--danger)">${esc(e.message)}</span>`;
    }
  };
}

/* ---------------- Anki ---------------- */
function renderAnki() {
  const a = state.settings.anki;
  $('[data-anki="back_dict"]').innerHTML = `<option value="auto">${esc(t('anki.backAuto'))}</option>`
    + state.dicts.map((d) => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join('');
  if (!ankiMeta.loaded) {
    for (const k of ['model', 'front_field', 'back_field']) {
      $(`[data-anki="${k}"]`).innerHTML = `<option value="${esc(a[k])}">${esc(a[k] || t('anki.autoAfterConnect'))}</option>`;
    }
  }
  for (const el of $$('[data-anki]')) setValue(el, a[el.dataset.anki]);
}

async function loadFields(model) {
  const fields = await ankiInvoke('modelFieldNames', { modelName: model });
  const { front, back } = pickFields(fields);
  for (const [k, v] of [['front_field', front], ['back_field', back]]) {
    const el = $(`[data-anki="${k}"]`);
    el.innerHTML = fields.map((f) => `<option>${esc(f)}</option>`).join('');
    el.value = v;
  }
  await saveSettings({ anki: { model, front_field: front, back_field: back } }, true);
}

async function connectAnki() {
  const st = $('#ankiState');
  st.textContent = t('anki.connecting');
  try {
    if (!await settingsSaved() || $('[data-anki][data-unsaved]')) throw new Error(t('settings.saveFirst'));
    await ankiConnect();
    const [decks, models] = await Promise.all([ankiInvoke('deckNames'), ankiInvoke('modelNames')]);
    ankiMeta.loaded = true;
    $('#deckOptions').innerHTML = decks.map((d) => `<option value="${esc(d)}">`).join('');
    const a = state.settings.anki;
    const msel = $('[data-anki="model"]');
    msel.innerHTML = models.map((m) => `<option>${esc(m)}</option>`).join('');
    msel.value = models.includes(a.model) ? a.model : pickModel(models);
    await loadFields(msel.value);
    st.innerHTML = `<span style="color:var(--ok)">${esc(t('anki.connected'))}</span> ${esc(t('anki.connectedDetail', { decks: decks.length, models: models.length }))}`;
  } catch (e) {
    st.innerHTML = `<span style="color:var(--danger)">${esc(e.message)}</span>`;
  }
}

function setupAnki() {
  for (const el of $$('[data-anki]')) {
    el.addEventListener('change', async () => {
      const k = el.dataset.anki;
      const v = el.type === 'checkbox' ? el.checked : el.value.trim();
      el.dataset.unsaved = '1';
      if (!await saveSettings({ anki: { [k]: v } })) return;
      delete el.dataset.unsaved;
      if (k === 'model' && ankiMeta.loaded) loadFields(v).catch((e) => toast(e.message, true));
    });
  }
  $('#btnAnkiConnect').onclick = connectAnki;
}

/* ---------------- about ---------------- */
function renderAbout() {
  const s = state.status;
  const ff = s?.ffmpeg
    ? `<span style="color:var(--ok)">${esc(t('about.ffmpegOk'))}</span>`
    : `<span style="color:var(--danger)">${esc(t('about.ffmpegMissing'))}</span> — ${esc(t('about.ffmpegHint'))}`;
  $('#aboutInfo').innerHTML = `${esc(t('about.dictDir'))}<code>${esc(s?.dict_dir || '')}</code><br>`
    + `${esc(t('about.fontDir'))}<code>${esc(s?.font_dir || '')}</code><br>`
    + `${esc(t('about.ffmpeg'))}${ff}<br>`
    + esc(t('about.stats', { words: s?.stats.words ?? 0, lookups: s?.stats.lookups ?? 0 }));
}

export function setup() {
  setupInterface();
  for (const el of $$('[data-set]')) {
    el.addEventListener('change', () => saveSettings({ [el.dataset.set]: el.type === 'checkbox' ? el.checked : el.value }));
  }
  setupLlm();
  setupAnki();
  $('#btnNewGroup').onclick = () => openGroupEditor(null);
  $('#btnRescan').onclick = async () => {
    try {
      await api('/api/dicts/rescan', { method: 'POST' });
      toast(t('dicts.rescanning'));
      emit('rescan');
    } catch (e) { toast(e.message, true); }
  };
  // redraw only the panels an event affects, so typing elsewhere on the page is never disturbed
  const when = (fn) => debounce(() => { if (state.view === 'settings') fn(); }, 50);
  on('status', when(() => { renderDictList(); renderAbout(); }));
  on('dicts', when(() => { renderDictList(); renderAnki(); }));
  on('groups', when(renderGroupList));
  on('settings', when(() => { renderQuery(); renderLlm(); renderAnki(); }));
}
