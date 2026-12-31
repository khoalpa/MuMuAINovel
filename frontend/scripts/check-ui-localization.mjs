import assert from 'node:assert/strict';
import { analyze } from './ui-localization.mjs';
import fs from 'node:fs';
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
console.log('Localization extraction and seed checks passed');
