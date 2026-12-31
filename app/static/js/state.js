// Client-side application state and the calls that keep it in sync with the server.
import { emit } from './bus.js';
import { t } from './i18n.js';
import { api, LS, toast } from './util.js';

export const state = {
  dicts: [],       // [{id, name, enabled, status, ...}] in display order
  groups: [],      // [{id, name, dicts}]
  settings: null,  // server settings (API key masked)
  status: null,    // {loading, ffmpeg, stats, ...}
  group: LS.get('group', 0),  // selected dictionary group (0 = all)
  current: null,   // last lookup response shown
  view: 'lookup',
};

export async function loadAll() {
  const [settings, groups, status, dicts] = await Promise.all([
    api('/api/settings'), api('/api/groups'), api('/api/status'), api('/api/dicts'),
  ]);
  Object.assign(state, { settings, groups, status, dicts });
  if (state.group && !groups.some((g) => g.id === state.group)) setGroup(0, false);
}

export async function refreshStatus() {
  try {
    state.status = await api('/api/status');
    emit('status', state.status);
  } catch { /* non-critical */ }
}

export async function reloadDicts() {
  state.dicts = await api('/api/dicts');
  emit('dicts', state.dicts);
}

export async function reloadGroups() {
  state.groups = await api('/api/groups');
  if (state.group && !state.groups.some((g) => g.id === state.group)) setGroup(0, false);
  emit('groups', state.groups);
}

let settingsQueue = Promise.resolve(true);

// Each reply contains a full snapshot. Keep submissions and replies in the same order.
export function saveSettings(patch, quiet = false) {
  settingsQueue = settingsQueue.then(() => persistSettings(patch, quiet));
  return settingsQueue;
}

export const settingsSaved = () => settingsQueue;

async function persistSettings(patch, quiet) {
  try {
    state.settings = await api('/api/settings', { method: 'PUT', json: patch });
    emit('settings', state.settings);
    if (!quiet) toast(t('toast.saved'));
    return true;
  } catch (e) {
    toast(t('toast.saveFailed', { msg: e.message }), true);
    return false;
  }
}

export async function saveDictOrder() {
  try {
    state.dicts = await api('/api/dicts', {
      method: 'PUT',
      json: { order: state.dicts.map((d) => d.id), disabled: state.dicts.filter((d) => !d.enabled).map((d) => d.id) },
    });
    emit('dicts', state.dicts);
    toast(t('toast.saved'));
  } catch (e) {
    toast(t('toast.saveFailed', { msg: e.message }), true);
  }
}

export function setGroup(id, notify = true) {
  if (id === state.group) return;
  state.group = id;
  LS.set('group', id);
  if (notify) emit('group-changed', id);
}

export const dictName = (id) => state.dicts.find((d) => d.id === id)?.name;

/** Query-string parameters shared by lookups (the active dictionary group). */
export function groupParams(params) {
  if (state.group) params.set('group', state.group);
  return params;
}
