import ts from 'typescript';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const han = /[\u3400-\u9fff]/u;
const uiProps = new Set(['tip','notFoundContent','leftTitle','rightTitle','cancelButtonText','subTitle','enterButton','addonBefore','addonAfter','checkedChildren','unCheckedChildren','suffix','price','label','title','placeholder','description','message','tooltip','okText','cancelText','confirmText','emptyText','extra','help','aria-label','alt','text','registerDescription','registerAction','children','tab','header','footer','loadingText']);
const uiCalls = /^(?:progressText|set\w*(?:Message|Error|ErrorDetails)|onProgressUpdate|showBrowserNotification)$|^(message|notification|Modal|modal)\.(success|error|warning|warn|info|loading|confirm|open)$/;
function propName(n) { return n?.name?.text ?? n?.name?.getText(); }
function display(n) {
  const p = n.parent;
  if (!p) return false;
  if (ts.isJsxAttribute(p)) return uiProps.has(propName(p));
  if (ts.isJsxExpression(p)) {
    if (ts.isJsxAttribute(p.parent)) {
      if (propName(p.parent) === 'count' && p.parent.parent.parent.tagName?.getText() === 'Badge') return true;
      return uiProps.has(propName(p.parent));
    }
    return ts.isJsxElement(p.parent) || ts.isJsxFragment(p.parent);
  }
  if (ts.isPropertyAssignment(p) && p.initializer === n) {
    if (propName(p) === 'content') {
      // Only dialog text is UI. Keep manuscript and request content untouched.
      const call = p.parent.parent;
      return ts.isCallExpression(call) && uiCalls.test(call.expression.getText());
    }
    return uiProps.has(propName(p));
  }
  if (ts.isArrowFunction(p) && p.body === n) {
    const owner = ts.isJsxExpression(p.parent) ? p.parent.parent : p.parent;
    return (ts.isJsxAttribute(owner) || ts.isPropertyAssignment(owner)) && ['showTotal','render'].includes(propName(owner));
  }
  // Notices show the text of an error, and a default is shown when the caller passes nothing.
  if (ts.isNewExpression(p)) return p.expression.getText() === 'Error' && p.arguments.includes(n);
  if (ts.isBindingElement(p)) return p.initializer === n && uiProps.has(propName(p));
  if (ts.isVariableDeclaration(p)) return p.initializer === n && /^err(?:or)?(?:Msg|Message)$/.test(propName(p));
  if (ts.isConditionalExpression(p)) return p.condition !== n && display(p);
  if (ts.isParenthesizedExpression(p)) return display(p);
  if (ts.isBinaryExpression(p) && [ts.SyntaxKind.BarBarToken,ts.SyntaxKind.QuestionQuestionToken,ts.SyntaxKind.AmpersandAmpersandToken].includes(p.operatorToken.kind)) return p.right === n && display(p);
  if (ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.PlusToken) return display(p);
  if (ts.isCallExpression(p) && p.arguments.includes(n)) return uiCalls.test(p.expression.getText()) || p.expression.getText() === 'window.confirm';
  return false;
}
export function analyze(source, fileName) {
  const ast = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true, fileName.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const entries = [];
  const add = (key, start, end, replacement) => {
    if (han.test(key)) entries.push({key,start,end,replacement});
  };
  function visit(n) {
    if (ts.isJsxText(n)) {
      const raw = n.getFullText();
      const key = raw.trim().replace(/\s*\r?\n\s*/g, ' ');
      if (han.test(key)) {
        const lead = raw.startsWith(' ') ? ' ' : '';
        const tail = raw.endsWith(' ') ? ' ' : '';
        add(key,n.getFullStart(),n.end,lead+'{__uiT('+JSON.stringify(key)+')}'+tail);
      }
    } else if ((ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) && display(n)) {
      const key = n.text;
      const call = '__uiT('+JSON.stringify(key)+')';
      add(key,n.getStart(),n.end,ts.isJsxAttribute(n.parent)?'{'+call+'}':call);
    } else if (ts.isTemplateExpression(n) && display(n)) {
      let key = n.head.text;
      const values = [];
      for (const [i,span] of n.templateSpans.entries()) {
        key += '{'+i+'}'+span.literal.text;
        values.push(span.expression.getText());
      }
      if (han.test(key)) {
        add(key,n.getStart(),n.end,'__uiT('+JSON.stringify(key)+',['+values.join(',')+'])');
        return;
      }
    }
    ts.forEachChild(n,visit);
  }
  visit(ast);
  return entries;
}
export function sourceFiles(root) {
  return fs.readdirSync(root,{withFileTypes:true}).flatMap(e => {
    const p=path.join(root,e.name);
    return e.isDirectory() ? (e.name==='i18n'?[]:sourceFiles(p)) : /\.tsx?$/.test(e.name)?[p]:[];
  });
}
export function uiLocalization() {
  return {
    name:'mumu-ui-localization', enforce:'pre',
    transform(code,id) {
      if (!/[/\\]src[/\\].*\.tsx?$/.test(id) || /[/\\]i18n[/\\]/.test(id)) return;
      const entries=analyze(code,id);
      if (!entries.length) return;
      let result=code;
      for (const e of entries.sort((a,b)=>b.start-a.start)) result=result.slice(0,e.start)+e.replacement+result.slice(e.end);
      return {code:"import { t as __uiT } from '/src/i18n/runtime';\n"+result,map:null};
    }
  };
}
if (process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  const root=path.resolve('src');
  const keys=[...new Set(sourceFiles(root).flatMap(f=>analyze(fs.readFileSync(f,'utf8'),f).map(e=>e.key)))].sort();
  fs.writeFileSync('src/i18n/source.json', JSON.stringify(keys,null,2)+'\n');
  console.log('UI source strings:',keys.length);
}
