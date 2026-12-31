// The dictionary-group chips under the search box.
import { on } from './bus.js';
import { joinList, t } from './i18n.js';
import { dictName, setGroup, state } from './state.js';
import { $ } from './util.js';

export function render() {
  const bar = $('#groupbar');
  const chips = [{ id: 0, name: t('groups.all'), title: t('groups.allTitle', { n: state.dicts.filter((d) => d.enabled).length }) }]
    .concat(state.groups.map((g) => ({
      id: g.id, name: g.name,
      title: joinList(g.dicts.map(dictName).filter(Boolean)) || t('groups.empty'),
    })));
  bar.innerHTML = '';
  for (const c of chips) {
    const b = document.createElement('button');
    b.className = 'chip' + (c.id === state.group ? ' active' : '');
    b.textContent = c.name;
    b.setAttribute('aria-pressed', String(c.id === state.group));
    b.title = c.title;
    b.onclick = () => setGroup(c.id);
    bar.appendChild(b);
  }
  const manage = document.createElement('button');
  manage.className = 'chip ghost';
  manage.textContent = state.groups.length ? t('groups.manage') : t('groups.new');
  manage.onclick = () => { location.hash = '#/settings'; };
  bar.appendChild(manage);
}

export function setup() {
  for (const ev of ['groups', 'dicts', 'group-changed', 'lang']) on(ev, render);
}
