// Runs the real errorToast module against a fake antd message: one failed request must put
// exactly one notice on screen, and that notice must carry the server's reason.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';

const source = fs.readFileSync('src/utils/errorToast.ts', 'utf8').replace(/^import .*$/gm, '').replace(/^export /gm, '');
const compiled = ts.transpile(source, { target: ts.ScriptTarget.ES2022 });
const nextTick = () => new Promise(resolve => setTimeout(resolve, 5));
let checked = 0;

async function check(name, expected, scenario, language = 'vi-VN') {
  const shown = [];
  const message = { error: content => { shown.push(content); }, warning: content => { shown.push(content); } };
  const { reportRequestError } = new Function('message', 'getLanguage', `${compiled}\nreturn { reportRequestError };`)(message, () => language);
  // Fails the way services/api.ts does: leave the reason, then reject.
  const request = async (reason, ...raw) => {
    await nextTick();
    reportRequestError(reason, raw);
    throw new Error(raw.at(-1) ?? 'Request failed with status code 400');
  };
  await scenario({ message, request });
  await nextTick();
  assert.deepEqual(shown.map(item => (typeof item === 'string' ? item : item.content)), expected, name);
  checked++;
  return shown;
}

const NAME_TAKEN = 'Tên đã tồn tại';
await check('page adds context', ['Lưu thất bại: Tên đã tồn tại'], async ({ message, request }) => {
  await request(NAME_TAKEN).catch(() => message.error('Lưu thất bại'));
});
await check('notice that ends as a sentence', ['Không lưu được. Tên đã tồn tại'], async ({ message, request }) => {
  await request(NAME_TAKEN).catch(() => message.error('Không lưu được.'));
});
await check('Chinese punctuation', ['保存失败：名称已存在'], async ({ message, request }) => {
  await request('名称已存在').catch(() => message.error('保存失败'));
}, 'zh-CN');
await check('silent page', [NAME_TAKEN], async ({ request }) => {
  await request(NAME_TAKEN).catch(() => {});
});
await check('page repeats the reason', [NAME_TAKEN], async ({ message, request }) => {
  await request(NAME_TAKEN).catch(() => message.error(NAME_TAKEN));
});
await check('page repeats the untranslated reason', ['Lưu thất bại: Tên đã tồn tại'], async ({ message, request }) => {
  await request(NAME_TAKEN, '名称已存在').catch(() => message.error('Lưu thất bại: 名称已存在'));
});
await check('page shows the raw axios text', ['Tạo thất bại: Tên đã tồn tại'], async ({ message, request }) => {
  await request(NAME_TAKEN, undefined, 'Request failed with status code 400').catch(error => message.error('Tạo thất bại: ' + error.message));
});
await check('error passes through several functions first', ['Lưu thất bại: Tên đã tồn tại'], async ({ message, request }) => {
  const store = async () => { try { await request(NAME_TAKEN); } catch (error) { await null; throw error; } };
  const service = async () => { try { return await store(); } finally { await null; } };
  await service().catch(() => message.error('Lưu thất bại'));
});
const keyed = await check('notice with a key replaces its loading notice', ['Tạo bìa thất bại: Tên đã tồn tại'], async ({ message, request }) => {
  await request(NAME_TAKEN).catch(() => message.error({ content: 'Tạo bìa thất bại', key: 'cover-1' }));
});
assert.equal(keyed[0].key, 'cover-1');
await check('warnings count too', ['Đã hết hạn: Không tìm thấy'], async ({ message, request }) => {
  await request('Không tìm thấy').catch(() => message.warning('Đã hết hạn'));
});
await check('server down, one page', ['Tải thất bại: Lỗi mạng'], async ({ message, request }) => {
  await Promise.all([1, 2, 3].map(() => request('Lỗi mạng'))).catch(() => message.error('Tải thất bại'));
  await nextTick();
});
await check('two different failures stay separate', ['Tải A thất bại: lý do 1', 'Tải B thất bại: lý do 2'], async ({ message, request }) => {
  await request('lý do 1').catch(() => message.error('Tải A thất bại'));
  await request('lý do 2').catch(() => message.error('Tải B thất bại'));
});
await check('notices without a failed request are untouched', ['Hãy nhập tên', 'Hãy chọn tệp'], async ({ message }) => {
  message.error('Hãy nhập tên');
  message.warning('Hãy chọn tệp');
});
await check('a reason never leaks into a later notice', [NAME_TAKEN, 'Hãy nhập tên'], async ({ message, request }) => {
  await request(NAME_TAKEN).catch(() => {});
  await nextTick();
  message.error('Hãy nhập tên');
});

console.log(`Error notice checks passed: ${checked}`);
