import entries from './progress.json';
import { displayText, getLanguage } from './runtime';

// The server reports progress and errors in Chinese, also inside stored tasks, and code such as
// the retry check in Chapters.tsx reads that text. Translate it only where it is shown.
// backend/tests/test_progress_messages.py fails when the server gains a message that
// progress.json does not have.
const catalog: Record<string, Record<'vi-VN' | 'en-US', string>> = entries;
const placeholder = /\{(\d+)\}/g;
const literal = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// The template with the most fixed text wins, so wrappers such as "失败: {0}" come last.
const templates = Object.keys(catalog)
  .filter(source => /\{\d+\}/.test(source))
  .sort((a, b) => b.replace(placeholder, '').length - a.replace(placeholder, '').length)
  .map(source => ({
    source,
    pattern: new RegExp(`^${source.split(/\{\d+\}/).map(literal).join('([\\s\\S]*?)')}$`),
  }));

export function progressText(value?: string | null): string {
  const language = getLanguage();
  if (!value || language === 'zh-CN' || !/[\u3400-\u9fff]/.test(value)) return value ?? '';
  if (Object.prototype.hasOwnProperty.call(catalog, value)) return catalog[value][language];
  // A route that wraps another route's error puts the status code first: "404: 项目不存在".
  const wrapped = /^[45]\d\d: ([\s\S]+)$/.exec(value);
  if (wrapped) return progressText(wrapped[1]);
  for (const { source, pattern } of templates) {
    const match = pattern.exec(value);
    // A value can be a message itself, as in "任务失败: 项目不存在".
    if (match) return catalog[source][language].replace(placeholder, (_, index) => progressText(match[Number(index) + 1]));
  }
  return displayText(value);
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
