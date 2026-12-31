import assert from 'node:assert/strict';
import { analyze } from './ui-localization.mjs';
import fs from 'node:fs';
const source = "const test = state === '完成'; const obj = {value:'完成',label:'完成'}; const View = () => <div title=\"完成\">保存{ok ? '成功' : '失败'}</div>; message.success(\`已保存\${name}\`);";
const keys = analyze(source,'fixture.tsx').map(e=>e.key);
assert.equal(keys.filter(k=>k==='完成').length,2);
for (const key of ['保存','成功','失败','已保存{0}']) assert.ok(keys.includes(key),key);
const catalog = JSON.parse(fs.readFileSync('src/i18n/source.json','utf8'));
for (const locale of ['vi-VN','en-US']) {
 const map=JSON.parse(fs.readFileSync('src/i18n/'+locale+'.json','utf8'));
 for(const key of Object.keys(map)) assert.equal((key.match(/\{\d+\}/g)||[]).sort().join(),(map[key].match(/\{\d+\}/g)||[]).sort().join(),key);
 console.log(locale,catalog.filter(k=>map[k]).length,'/',catalog.length);
}
console.log('Localization extraction and seed checks passed');
