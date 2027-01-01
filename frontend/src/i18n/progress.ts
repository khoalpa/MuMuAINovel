import entries from './progress.json';
import { displayText, getLanguage } from './runtime';

// The server reports progress, results and errors in Chinese, also inside stored tasks, and code such as
// the retry check in Chapters.tsx reads that text. Translate it only where it is shown.
// backend/tests/test_progress_messages.py fails when the server gains a message that
// progress.json does not have.
const catalog: Record<string, Record<'vi-VN' | 'en-US', string>> = entries;
const placeholder = /\{(\d+)\}/g;
const literal = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// The template with the most fixed text wins, so wrappers such as "失败: {0}" come last.
// With as much fixed text, the one with fewer values does: "第{0}章《{1}》" before "第{0}章《{1}》{2}".
const templates = Object.keys(catalog)
  .filter(source => /\{\d+\}/.test(source))
  .sort((a, b) => b.replace(placeholder, '').length - a.replace(placeholder, '').length || a.length - b.length)
  .map(source => ({
    source,
    pattern: new RegExp(`^${source.split(/\{\d+\}/).map(literal).join('([\\s\\S]*?)')}$`),
  }));

// A message placed inside a sentence loses its capital, unless the word is an abbreviation such as AI.
const inSentence = (text: string) => (/^\p{Lu}(\p{Ll}|$)/u.test(text) ? text[0].toLowerCase() + text.slice(1) : text);

export function progressText(value?: string | null): string {
  const language = getLanguage();
  if (!value || language === 'zh-CN' || !/[\u3400-\u9fff]/.test(value)) return value ?? '';
  if (Object.prototype.hasOwnProperty.call(catalog, value)) return catalog[value][language];
  // A route that wraps another route's error puts the status code first: "404: 项目不存在".
  const wrapped = /^[45]\d\d: ([\s\S]+)$/.exec(value);
  if (wrapped) return progressText(wrapped[1]);
  // Several names in one message: "大纲《A》、角色《B》". A title that contains the separator stays whole.
  const listed = value.split('、');
  if (listed.length > 1) {
    const names = listed.map(progressText);
    if (names.every((name, index) => name !== listed[index])) {
      return names.map((name, index) => (index ? inSentence(name) : name)).join(', ');
    }
  }
  for (const { source, pattern } of templates) {
    const match = pattern.exec(value);
    // A value can be a message itself, as in "任务失败: 项目不存在". A quoted value is a title or
    // a name the user gave, so it stays as it is.
    if (match) return catalog[source][language].replace(placeholder, (_, index, offset, whole) => {
      const part = match[Number(index) + 1];
      if (whole[offset - 1] === '“') return part;
      const text = progressText(part);
      return text !== part && /[\p{L}\d] $/u.test(whole.slice(0, offset)) ? inSentence(text) : text;
    });
  }
  return displayText(value);
}

// The analysis report is stored as lines of Chinese labels around the text the model wrote.
export function reportText(value?: string | null): string {
  return (value ?? '').split('\n').map(line => {
    const text = line.trimStart();
    return line.slice(0, line.length - text.length) + progressText(text);
  }).join('\n');
}

// The reason in the body of a failed HTTP request is only ever shown, never compared, once the
// request layer has handled it. Translating it there serves every page, however it shows the error.
export function localizeErrorBody<T>(body: T): T {
  if (body && typeof body === 'object') {
    const fields = body as Record<string, unknown>;
    for (const name of ['detail', 'message', 'error']) {
      const text = fields[name];
      if (typeof text === 'string') fields[name] = progressText(text);
    }
  }
  return body;
}
