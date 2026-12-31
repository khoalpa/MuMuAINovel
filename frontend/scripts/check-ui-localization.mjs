import assert from 'node:assert/strict';
import { analyze } from './ui-localization.mjs';
import fs from 'node:fs';
import ts from 'typescript';
const source = "const test = state === '完成'; const obj = {value:'完成',label:'完成'}; const View = () => <div title=\"完成\">保存{ok ? '成功' : '失败'}</div>; message.success(\`已保存\${name}\`);";
const keys = analyze(source,'fixture.tsx').map(e=>e.key);
assert.equal(keys.filter(k=>k==='完成').length,2);
for (const key of ['保存','成功','失败','已保存{0}']) assert.ok(keys.includes(key),key);
const controls = analyze('const view = <Table showTotal={n => `共 ${n} 条`} addonBefore="末尾章节数" checkedChildren="是" unCheckedChildren="否" enterButton="搜索" subTitle="正在跳转..." />;', 'controls.tsx');
assert.deepEqual(controls.map(entry => entry.key), ['共 {0} 条', '末尾章节数', '是', '否', '搜索', '正在跳转...']);
const dialog = analyze("modal.confirm({content:'删除项目'}); const chapter = {content:'小说正文'};", 'dialog.tsx');
assert.deepEqual(dialog.map(entry => entry.key), ['删除项目']);
const badges = analyze('const badge = <Badge count={`${n} 章`} />; const data = <Other count="章节" />;', 'badge.tsx');
assert.deepEqual(badges.map(entry => entry.key), ['{0} 章']);
const catalog = JSON.parse(fs.readFileSync('src/i18n/source.json','utf8'));
for (const locale of ['vi-VN','en-US']) {
 const map=JSON.parse(fs.readFileSync('src/i18n/'+locale+'.json','utf8'));
 for (const key of catalog) {
   assert.ok(map[key]?.trim(), locale + ' missing ' + key);
   assert.doesNotMatch(map[key], /[\u3400-\u9fff]/u, locale + ' untranslated ' + key);
 }
 for(const key of Object.keys(map)) assert.equal((key.match(/\{\d+\}/g)||[]).sort().join(),(map[key].match(/\{\d+\}/g)||[]).sort().join(),key);
 console.log(locale,catalog.filter(k=>map[k]).length,'/',catalog.length);
}
// Progress messages: run the real translator on every message with values filled in.
const progress = JSON.parse(fs.readFileSync('src/i18n/progress.json','utf8'));
const translator = ts.transpile(fs.readFileSync('src/i18n/progress.ts','utf8').replace(/^import .*$/gm,'').replace('export function','function'), {target:ts.ScriptTarget.ES2022});
const progressText = locale => new Function('entries','getLanguage','displayText',translator+'\nreturn progressText;')(progress,()=>locale,text=>text);
const fill = (text, values) => text.replace(/\{(\d+)\}/g,(_,index)=>values[index]);
for (const locale of ['vi-VN','en-US']) {
  const show = progressText(locale);
  for (const [source,entry] of Object.entries(progress)) {
    const values=['Lan','7','12','An'];
    assert.equal(show(fill(source,values)),fill(entry[locale],values),source);
  }
}
const labels = fs.readFileSync('src/components/FloatingTaskPanel.tsx','utf8').split('const getTaskTypeLabel')[1].split('default:')[0].match(/'[^']*[\u3400-\u9fff][^']*'/gu).map(text=>text.slice(1,-1));
assert.ok(labels.length>10);
for (const locale of ['vi-VN','en-US']) { const map=JSON.parse(fs.readFileSync('src/i18n/'+locale+'.json','utf8')); for (const label of labels) assert.ok(map[label],locale+' missing '+label); }
const vi = progressText('vi-VN');
assert.equal(vi('正在创作中... 已生成 120 字 (重试 1/3)'),'Đang viết... đã được 120 từ (thử lại 1/3)');
assert.equal(vi('生成大纲中... (0字符)'),'Đang tạo dàn ý... (0 ký tự)');
assert.equal(vi('⚠️ JSON解析失败... (2/3)'),'⚠️ Không đọc được JSON... (2/3)');
assert.equal(vi('任务失败: 项目不存在'),'Tác vụ thất bại: Dự án không tồn tại');
assert.equal(vi('第3章《Mưa đêm》正在分析章节'),'Chương 3 “Mưa đêm”: đang phân tích');
assert.equal(vi('第3章分析失败: Error code: 500\nline 2'),'Phân tích chương 3 thất bại: Error code: 500\nline 2');
assert.equal(vi('已处理末3章 2/3 个章节结构...'),'Đã xử lý cấu trúc 3 chương cuối: 2/3 chương...');
for (const text of ['Đang viết...','{"failed_steps":[{"error":"超时"}]}','没有译文的消息','',null]) assert.equal(vi(text),text??'');
assert.equal(progressText('zh-CN')('任务失败: 项目不存在'),'任务失败: 项目不存在');
console.log('progress messages',Object.keys(progress).length);
console.log('Localization extraction and seed checks passed');
