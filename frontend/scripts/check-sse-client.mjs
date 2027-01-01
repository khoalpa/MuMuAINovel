// Runs the real SSEPostClient against fake streams: whatever way a stream ends, the caller must
// get exactly one outcome. A promise left pending keeps the screen on its loading overlay forever.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';

const source = fs.readFileSync('src/utils/sseClient.ts', 'utf8').replace(/^import .*$/gm, '').replace(/^export /gm, '');
const compiled = ts.transpile(source, { target: ts.ScriptTarget.ES2022 });
const load = new Function('apiFetch', 'httpErrorText', 'progressText', 'getLanguage', 'offerHigherLimit', `${compiled}\nreturn { ssePost, SSEPostClient };`);
console.error = () => {};
console.log = () => {};

const event = data => `data: ${JSON.stringify(data)}\n\n`;
const progress = event({ type: 'progress', message: 'working', progress: 40 });
const chunk = event({ type: 'chunk', content: 'half' });
const result = event({ type: 'result', data: { id: 7 } });
const done = event({ type: 'done' });
const failure = event({ type: 'error', error: 'server said no', code: 500 });

// `end` decides how the body stops: closed cleanly, broken like a dropped connection, or left open.
function response(parts, end, status = 200) {
  const queue = [...parts];
  return new Response(new ReadableStream({
    pull(controller) {
      if (queue.length) controller.enqueue(new TextEncoder().encode(queue.shift()));
      else if (end === 'close') controller.close();
      else if (end === 'break') controller.error(new TypeError('network error'));
      else return new Promise(() => {});
    },
  }), { status });
}

async function run(fetcher, { throwing = false, signal, direct = false, offer = async () => false } = {}) {
  const calls = { error: [], complete: 0, result: 0 };
  const { ssePost, SSEPostClient } = load(fetcher, async reply => `refused ${reply.status}`, text => text, () => 'vi-VN', offer);
  const options = {
    signal,
    onResult: () => { calls.result++; },
    onComplete: () => { calls.complete++; if (throwing) throw new Error('from onComplete'); },
    onError: text => { calls.error.push(text); if (throwing) throw new Error('from onError'); },
  };
  const pending = direct ? new SSEPostClient('/x', {}, options).connect() : ssePost('/x', {}, options);
  const outcome = await Promise.race([
    pending.then(value => ({ value }), error => ({ error })),
    new Promise(resolve => setTimeout(() => resolve({ hung: true }), 1000)),
  ]);
  await new Promise(resolve => setTimeout(resolve, 20));
  return { ...outcome, calls };
}

const LOST = /^连接中断/;
let checked = 0;
for (const throwing of [false, true]) {
  for (const direct of [false, true]) {
    const check = async (name, fetcher, verify) => {
      const outcome = await run(fetcher, { throwing, direct });
      const label = `${name} (throwing callbacks: ${throwing}, direct: ${direct})`;
      assert.ok(!outcome.hung, `${label}: the promise never settled`);
      try { verify(outcome); } catch (error) { error.message = `${label}: ${error.message}`; throw error; }
      checked++;
    };
    const succeeds = ({ value, error, calls }) => {
      assert.equal(error, undefined);
      assert.deepEqual(value, { id: 7 });
      assert.deepEqual(calls, { error: [], complete: 1, result: 1 });
    };
    const fails = pattern => ({ error, calls }) => {
      assert.match(error?.message ?? '', pattern);
      assert.equal(calls.error.length, 1);
      assert.match(calls.error[0], pattern);
      assert.equal(calls.complete, 0);
    };

    await check('normal end', async () => response([progress, chunk, result, done], 'close'), succeeds);
    await check('dropped after done', async () => response([progress, result, done], 'break'), succeeds);
    await check('closed after result, no done', async () => response([progress, result], 'close'), succeeds);
    await check('dropped after result, no done', async () => response([progress, result], 'break'), succeeds);
    await check('server error', async () => response([progress, failure], 'close'), fails(/^server said no$/));
    await check('server error followed by done', async () => response([progress, failure, done], 'close'), fails(/^server said no$/));
    await check('closed half way', async () => response([progress, chunk], 'close'), fails(LOST));
    await check('dropped half way', async () => response([progress, chunk], 'break'), fails(LOST));
    await check('empty stream', async () => response([], 'close'), fails(LOST));
    await check('server unreachable', async () => { throw new TypeError('Failed to fetch'); }, fails(LOST));
    await check('HTTP error', async () => response([], 'close', 500), fails(/^refused 500$/));
  }
}

// Cancelling is the user's own choice: rejected as an abort, never reported as an error.
const controller = new AbortController();
setTimeout(() => controller.abort(), 50);
const cancelled = await run((_url, { signal }) => new Promise((_resolve, reject) => {
  signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
}), { signal: controller.signal });
assert.equal(cancelled.error?.name, 'AbortError');
assert.deepEqual(cancelled.calls.error, []);
checked++;

// An answer cut off at the token limit: once the user raises the limit, the same request runs again
// and the page sees one success. Without that, or when it is cut off again, it sees the error.
const cut = event({ type: 'error', error: 'cut off' });
for (const [name, raise, replies, outcome] of [
  ['raised', [true], [[chunk, cut], [result, done]], { value: { id: 7 }, errors: [], requests: 2 }],
  ['raised, text only', [true], [[chunk, cut], [chunk, done]], { value: { content: 'half' }, errors: [], requests: 2 }],
  ['raised, cut off answer ends with done', [true], [[chunk, cut, done], [result, done]], { value: { id: 7 }, errors: [], requests: 2 }],
  ['declined', [false], [[chunk, cut]], { errors: ['cut off'], requests: 1 }],
  ['raised, cut off again, declined', [true, false], [[cut], [cut]], { errors: ['cut off'], requests: 2 }],
]) {
  let requests = 0;
  const offered = [];
  const { value, error, hung, calls } = await run(async () => response(replies[requests++], 'close'), {
    offer: async text => { offered.push(text); return raise[offered.length - 1]; },
  });
  assert.ok(!hung, name);
  assert.deepEqual(value, outcome.value, name);
  assert.equal(error?.message, outcome.errors[0], name);
  assert.deepEqual(calls.error, outcome.errors, name);
  assert.equal(requests, outcome.requests, name);
  assert.deepEqual(offered, raise.map(() => 'cut off'), name);
  checked++;
}

process.stdout.write(`SSE client checks passed: ${checked}\n`);
