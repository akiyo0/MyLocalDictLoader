// Run with Node 22+ using node --test tests/playback.test.mjs. No audio device required.
import assert from 'node:assert/strict';
import test from 'node:test';

const spoken = [];
let cancellations = 0;
globalThis.window = {
  addEventListener() {},
  speechSynthesis: {
    speak(utterance) { spoken.push(utterance.text); },
    cancel() { cancellations++; },
  },
};
globalThis.location = { origin: 'http://localhost' };
globalThis.SpeechSynthesisUtterance = class {
  constructor(text) { this.text = text; }
};
const sources = [];
const gains = [];
globalThis.AudioContext = class {
  state = 'running';
  currentTime = 1;
  async resume() {}
  async decodeAudioData(data) {
    assert.equal(data.byteLength, 3);
    return { duration: 0.5 };
  }
  createBufferSource() {
    const source = {
      connect(volume) { return volume; },
      start(time) { this.started = time; },
      stop(time) { this.stopped = time; },
      disconnect() {},
    };
    sources.push(source);
    return source;
  }
  createGain() {
    const events = [];
    gains.push(events);
    return {
      connect() {}, disconnect() {},
      gain: {
        value: 1,
        setValueAtTime(value, time) { events.push([value, time]); },
        linearRampToValueAtTime(value, time) { events.push([value, time]); },
        cancelScheduledValues() { events.length = 0; },
      },
    };
  }
};
const { playUrl, speak, stopPlayback } = await import('../app/static/js/audio.js');
const url = '/api/audio/abc/uk/test.spx';
const sound = () => new Response('pcm');

test.afterEach(() => {
  stopPlayback();
  spoken.length = sources.length = gains.length = cancellations = 0;
});

test('one click buffers exactly once and fades both edges', async () => {
  let requests = 0;
  globalThis.fetch = async (target) => {
    requests++;
    assert.equal(target.searchParams.get('playback'), 'true');
    return sound();
  };
  await playUrl(url, null, 'test');
  assert.equal(requests, 1);
  assert.equal(sources.length, 1);
  const start = sources[0].started;
  assert.deepEqual(gains[0], [[0, start], [1, start + 0.005], [1, start + 0.5 - 0.005], [0, start + 0.5]]);
  sources[0].onended();
  assert.deepEqual(spoken, []);
});

test('a late error from an aborted request cannot speak over its replacement', async () => {
  const pending = Promise.withResolvers();
  let signal;
  globalThis.fetch = (_, options) => { signal = options.signal; return pending.promise; };
  const first = playUrl(url, null, 'first');
  globalThis.fetch = sound;
  await playUrl(url, null, 'second');
  assert.equal(signal.aborted, true);
  pending.resolve(new Response(null, { status: 404 }));
  await first;
  assert.equal(sources.length, 1);
  assert.deepEqual(spoken, []);
});

test('a stale ended event cannot clear the new button or interrupt its audio', async () => {
  const names = new Set();
  const button = { classList: { add: k => names.add(k), remove: k => names.delete(k) } };
  globalThis.fetch = sound;
  await playUrl(url, button, 'first');
  await playUrl(url, button, 'second');
  assert.ok(sources[0].stopped > 1);
  sources[0].onended();
  assert.ok(names.has('playing'));
  sources[1].onended();
  assert.ok(!names.has('playing'));
});

test('only a current failure starts speech, and file playback cancels it', async () => {
  globalThis.fetch = async () => new Response(null, { status: 415 });
  await playUrl(url, null, 'test');
  assert.deepEqual(spoken, ['test']);
  globalThis.fetch = sound;
  await playUrl(url, null, 'other');
  assert.equal(cancellations, 1);
  speak('third');
  assert.ok(sources[0].stopped > 1);
  assert.deepEqual(spoken, ['test', 'third']);
});

test('a cancelled decode cannot start after a new pronunciation', async t => {
  const decoding = Promise.withResolvers();
  const delayed = Promise.withResolvers();
  const mock = t.mock.method(AudioContext.prototype, 'decodeAudioData', () => {
    decoding.resolve();
    return delayed.promise;
  });
  globalThis.fetch = sound;
  const old = playUrl(url, null, 'old');
  await decoding.promise;
  mock.mock.restore();
  await playUrl(url, null, 'new');
  delayed.resolve({ duration: 1 });
  await old;
  assert.equal(sources.length, 1);
  assert.equal(sources[0].buffer.duration, 0.5);
  assert.deepEqual(spoken, []);
});

test('media fallback reuses the response and releases its URL when stopped', async t => {
  t.mock.method(AudioContext.prototype, 'decodeAudioData', async () => { throw Error('codec'); });
  const release = t.mock.method(URL, 'revokeObjectURL');
  let requests = 0, plays = 0, pauses = 0;
  globalThis.fetch = () => { requests++; return sound(); };
  globalThis.Audio = class {
    async play() { plays++; }
    pause() { pauses++; }
  };
  t.after(() => { delete globalThis.Audio; });
  await playUrl(url, null, 'test');
  stopPlayback();
  assert.deepEqual([requests, plays, pauses, release.mock.callCount()], [1, 1, 1, 1]);
  assert.deepEqual(spoken, []);
});
