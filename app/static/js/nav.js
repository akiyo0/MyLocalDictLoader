// Navigation: every search goes through the URL hash so back / forward work.
//   #/            home           #/w/<word>   lookup        #/s/<text>   sentence page
//   #/words       word book      #/settings   settings
import { emit } from './bus.js';
import { $, isTouch } from './util.js';

let recordNext = false;

/** True once per user-initiated search: lookups reached via back/forward are not counted again. */
export function consumeRecord() {
  const r = recordNext;
  recordNext = false;
  return r;
}

export function isSentence(text) {
  const words = text.match(/[A-Za-z]+(?:['’][A-Za-z]+)*/g) || [];
  if (words.length >= 3) return true;
  const cjk = text.match(/[぀-ヿ㐀-鿿]/g) || [];
  return cjk.length >= 8 || (cjk.length >= 4 && /[，。！？；,.!?]/.test(text));
}

function navigate(hash) {
  recordNext = true;
  if (location.hash === hash) window.dispatchEvent(new HashChangeEvent('hashchange'));
  else location.hash = hash;
}

/** Look up a word (or open the sentence page for a sentence). */
export function search(word) {
  word = (word || '').replace(/\s+/g, ' ').trim();
  if (!word) return;
  emit('before-search', word);
  const q = $('#q');
  q.value = word;
  if (isTouch()) q.blur(); else q.select();
  navigate((isSentence(word) ? '#/s/' : '#/w/') + encodeURIComponent(word));
}

/** Look up text as a single entry, even if it looks like a sentence. */
export function lookupWhole(text) {
  navigate('#/w/' + encodeURIComponent(text));
}
