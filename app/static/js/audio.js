// One owner for playback across dictionary cards, sentence lookups and Anki preview.
import { t } from './i18n.js';
import { toast } from './util.js';

const FADE = 0.005; // seconds, long enough to soften a discontinuity at a clip boundary
let context;
let current;

export function stopPlayback() {
  const previous = current;
  current = null; // invalidate callbacks before stopping any source
  previous?.controller.abort();
  previous?.stop?.();
  previous?.button?.classList.remove('playing');
}

function begin(button) {
  stopPlayback();
  current = { controller: new AbortController(), button };
  button?.classList.add('playing');
  return current;
}

function finish(job) {
  if (current !== job) return;
  job.button?.classList.remove('playing');
  current = null;
}

export function speak(text, lang = 'en-GB', button) {
  const job = begin(button);
  const synth = window.speechSynthesis;
  const fail = () => {
    if (current !== job) return;
    finish(job);
    toast(t('audio.failed'), true);
  };
  if (!text || !synth) return fail();
  try {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = lang;
    utterance.onend = () => finish(job);
    utterance.onerror = fail;
    job.stop = () => synth.cancel();
    synth.speak(utterance);
  } catch { fail(); }
}

async function prepareContext() {
  // Resume during the click. Some mobile browsers can leave resume() pending indefinitely.
  let timer;
  try {
    if (!context || context.state === 'closed') context = new AudioContext({ latencyHint: 'playback' });
    if (context.state === 'running') return context;
    const ctx = context;
    return await Promise.race([
      ctx.resume().then(() => ctx.state === 'running' ? ctx : null),
      new Promise(resolve => { timer = setTimeout(() => resolve(null), 800); }),
    ]);
  } catch { return null; }
  finally { clearTimeout(timer); }
}

function playBuffer(job, ctx, buffer) {
  const source = ctx.createBufferSource();
  const volume = ctx.createGain();
  const gain = volume.gain;
  source.buffer = buffer;
  source.connect(volume).connect(ctx.destination);
  const start = ctx.currentTime + 0.01; // schedule the full attack before the next render quantum
  const end = start + buffer.duration;
  const fade = Math.min(FADE, buffer.duration / 3);
  gain.setValueAtTime(0, start);
  gain.linearRampToValueAtTime(1, start + fade);
  gain.setValueAtTime(1, end - fade);
  gain.linearRampToValueAtTime(0, end);
  source.onended = () => {
    source.disconnect();
    volume.disconnect();
    finish(job);
  };
  job.stop = () => {
    const now = ctx.currentTime;
    const level = gain.value;
    gain.cancelScheduledValues(now);
    gain.setValueAtTime(level, now);
    gain.linearRampToValueAtTime(0, now + fade);
    source.stop(now + fade);
  };
  source.start(start);
}

// Some browsers can play a codec in a media element but cannot decode it in Web Audio.
function playBlob(job, blob, fail) {
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  const release = () => URL.revokeObjectURL(url);
  job.stop = () => { audio.pause(); release(); };
  audio.onended = () => { release(); finish(job); };
  audio.onerror = fail;
  audio.play().catch(fail);
}

export async function playUrl(url, button, word, lang) {
  const job = begin(button);
  const fail = () => {
    if (current === job) speak(word, lang, button);
  };
  const ready = prepareContext();
  try {
    const target = new URL(url, location.origin);
    target.searchParams.set('playback', 'true');
    const response = await fetch(target, { signal: job.controller.signal, cache: 'no-cache' });
    if (!response.ok) return fail();
    const blob = await response.blob();
    if (current !== job) return;
    const ctx = await ready;
    if (current !== job) return;
    if (ctx?.state === 'running') {
      try {
        const buffer = await ctx.decodeAudioData(await blob.arrayBuffer());
        if (current === job) playBuffer(job, ctx, buffer);
        return;
      } catch { /* use the same buffered response in the media element */ }
    }
    if (current === job) playBlob(job, blob, fail);
  } catch { fail(); }
}

window.addEventListener('pagehide', stopPlayback);
