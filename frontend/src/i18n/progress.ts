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
  for (const { source, pattern } of templates) {
    const match = pattern.exec(value);
    // A value can be a message itself, as in "任务失败: 项目不存在".
    if (match) return catalog[source][language].replace(placeholder, (_, index) => progressText(match[Number(index) + 1]));
  }
  return displayText(value);
}
