// Anki: AnkiConnect client, card preview dialog, sending notes and the text-file export.
import { emit } from './bus.js';
import { playUrl, stopPlayback } from './audio.js';
import { t } from './i18n.js';
import { entryUserCss } from './prefs.js';
import { saveSettings, state } from './state.js';
import { $, api, downloadResponse, esc, isDark, toast } from './util.js';

const PREVIEW_MAX = 30;

/* ---------------- AnkiConnect ---------------- */
export async function ankiInvoke(action, params = {}) {
  const url = state.settings.anki.url || 'http://127.0.0.1:8765';
  let r;
  try {
    // a text/plain body keeps this a "simple" CORS request (no preflight)
    r = await fetch(url, { method: 'POST', body: JSON.stringify({ action, version: 6, params }) });
  } catch {
    throw new Error(t('anki.unreachable'));
  }
  let j;
  try { j = await r.json(); } catch { throw new Error(t('anki.badResponse')); }
  if (j.error) throw new Error(j.error);
  return j.result;
}

/** Ask Anki for permission (Anki shows a dialog the first time). */
export async function ankiConnect() {
  const p = await ankiInvoke('requestPermission');
  if (p.permission !== 'granted') throw new Error(t('anki.denied'));
  return p;
}

export function pickModel(models) {
  return models.find((m) => /^(basic|基础|问答题|基本)$/i.test(m))
    || models.find((m) => /basic|问答|基础|基本/i.test(m)) || models[0];
}

/** Pick sensible front / back fields for a note type, keeping the saved ones when they exist. */
export function pickFields(fields) {
  const a = state.settings.anki;
  const front = fields.includes(a.front_field) ? a.front_field : fields[0];
  const back = fields.includes(a.back_field) && a.back_field !== front ? a.back_field : (fields.find((f) => f !== front) || fields[0]);
  return { front, back };
}

async function resolveModel() {
  const a = state.settings.anki;
  const models = await ankiInvoke('modelNames');
  const model = models.includes(a.model) ? a.model : pickModel(models);
  const { front, back } = pickFields(await ankiInvoke('modelFieldNames', { modelName: model }));
  if (model !== a.model || front !== a.front_field || back !== a.back_field) {
    await saveSettings({ anki: { model, front_field: front, back_field: back } }, true);
  }
  return { model, front, back };
}

/* ---------------- cards ---------------- */
export function cardOptions() {
  const a = state.settings.anki;
  return { back_dict: a.back_dict || 'auto', include_css: !!a.include_css, accent: state.settings.pron_accent || 'uk' };
}

async function fetchCards(words, opts) {
  const out = [];
  for (let i = 0; i < words.length; i += 40) {
    out.push(...await api('/api/anki/cards', { json: { words: words.slice(i, i + 40), ...opts }, timeout: 60000 }));
  }
  return out;
}

export async function exportText(words, opts = cardOptions()) {
  if (words.length > 2000) throw new Error(t('anki.exportLimit'));
  const r = await api('/api/anki/export', { json: { words, ...opts }, raw: true, timeout: 120000 });
  const skipped = Number(r.headers.get('X-Skipped-Words'));
  if (skipped) {
    const msg = t('anki.exportSkipped', { n: words.length - skipped, skipped });
    if (skipped === words.length) { alert(msg); return; }
    if (!confirm(msg)) return;
  }
  await downloadResponse(r, 'mydict-anki.txt');
  toast(t('anki.exported'));
}

/* ---------------- preview dialog ---------------- */
const pv = { words: [], seq: 0 };

function previewOpts() {
  return { back_dict: $('#pvDict').value, include_css: $('#pvCss').checked, accent: state.settings.pron_accent || 'uk' };
}

export function openPreview(words) {
  if (!words.length) return;
  pv.words = words;
  const a = state.settings.anki;
  const ff = !!state.status?.ffmpeg;
  const sel = $('#pvDict');
  sel.innerHTML = `<option value="auto">${esc(t('anki.backAuto'))}</option>`
    + state.dicts.filter((d) => d.enabled && d.status === 'ready')
      .map((d) => `<option value="${esc(d.id)}">${esc(d.name)}${d.audio_only ? esc(t('anki.audioDictSuffix')) : ''}</option>`).join('');
  sel.value = [...sel.options].some((opt) => opt.value === a.back_dict) ? a.back_dict : 'auto';
  $('#pvCss').checked = !!a.include_css;
  $('#pvAudio').checked = !!a.include_audio && ff;
  $('#pvAudio').disabled = !ff;
  $('#pvAudio').parentElement.title = ff ? '' : t('anki.noFfmpeg');
  $('#pvDeck').value = a.deck || 'MyDict';
  $('#pvCount').textContent = t('anki.previewCount', { n: words.length });
  $('#pvStatus').textContent = '';
  $('#pvSend').disabled = false;
  $('#previewDlg').showModal();
  loadPreview();
}

async function loadPreview() {
  const my = ++pv.seq;
  const body = $('#pvBody');
  body.innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
  const show = pv.words.slice(0, PREVIEW_MAX);
  let cards;
  try {
    cards = await fetchCards(show, previewOpts());
  } catch (e) {
    if (my === pv.seq) body.innerHTML = `<div class="empty">${esc(t('anki.cardsFailed', { msg: e.message }))}</div>`;
    return;
  }
  if (my !== pv.seq) return;
  body.innerHTML = '';
  for (const c of cards) body.appendChild(renderCard(c));
  if (pv.words.length > show.length) {
    const m = document.createElement('p');
    m.className = 'muted small';
    m.style.textAlign = 'center';
    m.textContent = t('anki.previewLimited', { shown: show.length, total: pv.words.length });
    body.appendChild(m);
  }
}

function renderCard(c) {
  const el = document.createElement('div');
  el.className = 'acard' + (c.back ? '' : ' none');
  el.dataset.w = c.word;
  el.innerHTML = `<div class="front"><b>${esc(c.front)}</b>
    ${c.audio ? '<button class="pron-btn">🔊</button>' : ''}
    <span class="res"></span><span class="src">${esc(c.source || '')}</span></div><div class="back"></div>`;
  const btn = el.querySelector('.pron-btn');
  if (btn) btn.onclick = () => playUrl(c.audio.url, btn, c.word, state.settings.pron_accent === 'us' ? 'en-US' : 'en-GB');
  const back = el.querySelector('.back');
  if (c.back) {
    if (isDark()) back.dataset.dark = '';
    back.attachShadow({ mode: 'open' }).innerHTML = '<link rel="stylesheet" href="/static/entry.css">'
      + `<style class="user">${entryUserCss()}</style><div class="mdx-root">${c.back}</div>`;
  } else {
    back.textContent = t('anki.noBack');
  }
  return el;
}

function setResult(word, cls, text) {
  const el = document.querySelector(`#pvBody .acard[data-w="${CSS.escape(word)}"] .res`);
  if (el) { el.className = 'res ' + cls; el.textContent = text; }
}

async function send() {
  const words = pv.words;
  const status = $('#pvStatus');
  const btn = $('#pvSend');
  const opts = previewOpts();
  const withAudio = $('#pvAudio').checked;
  const deck = $('#pvDeck').value.trim() || 'MyDict';
  const tags = (state.settings.anki.tags || '').split(/\s+/).filter(Boolean);
  btn.disabled = true;
  status.textContent = t('anki.connecting');
  let m;
  try {
    await ankiConnect();
    m = await resolveModel();
    await ankiInvoke('createDeck', { deck });
    if (deck !== state.settings.anki.deck) saveSettings({ anki: { deck } }, true);
  } catch (e) {
    status.textContent = '';
    btn.disabled = false;
    toast(e.message, true);
    return;
  }
  const done = [], dup = [], failed = [], skipped = [];
  for (let i = 0; i < words.length; i += 20) {
    let cards;
    try { cards = await fetchCards(words.slice(i, i + 20), opts); } catch { failed.push(...words.slice(i, i + 20)); continue; }
    for (const c of cards) {
      status.textContent = t('anki.progress', { i: done.length + dup.length + failed.length + skipped.length + 1, n: words.length });
      if (!c.back) { skipped.push(c.word); setResult(c.word, 'dup', t('anki.resSkipped')); continue; }
      const note = {
        deckName: deck, modelName: m.model,
        fields: { [m.front]: esc(c.front), [m.back]: c.back },
        tags, options: { allowDuplicate: false, duplicateScope: 'deck' },
      };
      if (withAudio && c.audio) note.audio = [{ url: location.origin + c.audio.url, filename: c.audio.filename, fields: [m.front] }];
      try {
        await ankiInvoke('addNote', { note });
        done.push(c.word);
        setResult(c.word, 'ok', t('anki.resAdded'));
      } catch (e) {
        if (/duplicate/i.test(e.message)) { dup.push(c.word); setResult(c.word, 'dup', t('anki.resDuplicate')); continue; }
        if (note.audio) {  // retry once without audio (e.g. Anki could not download it)
          delete note.audio;
          try {
            await ankiInvoke('addNote', { note });
            done.push(c.word);
            setResult(c.word, 'ok', t('anki.resAddedNoAudio'));
            continue;
          } catch { /* fall through */ }
        }
        failed.push(c.word);
        setResult(c.word, 'err', t('anki.resFailed', { msg: e.message }));
      }
    }
  }
  if (done.length + dup.length) {
    try { await api('/api/words/anki', { json: { words: done.concat(dup), done: true } }); } catch { /* ignore */ }
  }
  status.textContent = t('anki.summary', { added: done.length, dup: dup.length })
    + (skipped.length ? t('anki.summarySkipped', { n: skipped.length }) : '')
    + (failed.length ? t('anki.summaryFailed', { n: failed.length }) : '');
  btn.disabled = false;
  toast(t('anki.sent', { n: done.length, deck }));
  emit('words-changed');
}

export function setup() {
  const dlg = $('#previewDlg');
  dlg.addEventListener('close', stopPlayback);
  dlg.querySelector('[data-close]').onclick = () => dlg.close();
  dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  $('#pvDict').addEventListener('change', () => { saveSettings({ anki: { back_dict: $('#pvDict').value } }, true); loadPreview(); });
  $('#pvCss').addEventListener('change', () => { saveSettings({ anki: { include_css: $('#pvCss').checked } }, true); loadPreview(); });
  $('#pvAudio').addEventListener('change', () => saveSettings({ anki: { include_audio: $('#pvAudio').checked } }, true));
  $('#pvSend').addEventListener('click', send);
  $('#pvExport').addEventListener('click', () => exportText(pv.words, previewOpts()).catch((e) => toast(e.message, true)));
}
