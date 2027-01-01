import vi from './vi-VN.json';
import en from './en-US.json';
export type Language = 'vi-VN' | 'en-US' | 'zh-CN';
const KEY = 'mumu.ui.language';
const supported: Language[] = ['vi-VN','en-US','zh-CN'];
export function getLanguage(): Language {
  try {
    const stored = localStorage.getItem(KEY) as Language;
    return supported.includes(stored) ? stored : 'vi-VN';
  } catch { return 'vi-VN'; }
}
const catalogs: Record<Language, Record<string,string>> = {'vi-VN':vi,'en-US':en,'zh-CN':{}};
export function t(source: string, values: unknown[] = []): string {
  const catalog = catalogs[getLanguage()];
  const translated = Object.prototype.hasOwnProperty.call(catalog, source) ? catalog[source] : source;
  return translated.replace(/\{(\d+)\}/g,(match, index) => Number(index)<values.length ? String(values[Number(index)]??'') : match);
}
export function setLanguage(language: Language) {
  if (!supported.includes(language)) return;
  localStorage.setItem(KEY,language);
  window.location.reload();
}

// Length in the unit of the text itself: characters for Chinese, words otherwise.
// count_words() in backend/app/services/prompt_language.py must stay the same.
export function countWords(text?: string | null): number {
  if (!text) return 0;
  const words = text.split(/\s+/).filter(Boolean).length;
  const cjk = text.match(/[\u3040-\u30ff\u3400-\u9fff]/g)?.length ?? 0;
  return cjk >= Math.max(words, 1) ? text.length : words;
}

export const formatNumber = (value: number): string => new Intl.NumberFormat(getLanguage()).format(value);

export function formatCount(count: number): string {
  return new Intl.NumberFormat(getLanguage(), {
    notation: count >= 10000 ? 'compact' : 'standard',
    maximumFractionDigits: 1,
  }).format(count);
}

// API descriptions can contain line breaks where the catalog has spaces.
// Match built-in display text only, leaving unknown content exactly as supplied.
export function displayText(value?: string | null): string {
  if (!value || getLanguage() === 'zh-CN') return value ?? '';
  const key = value.trim().replace(/\s+/g, ' ');
  const translated = t(key);
  return translated === key ? value : translated;
}

// A list in the language's own style: "1、2" or "1, 2".
export const joinList = (items: (string | number)[]) => items.join(getLanguage() === 'zh-CN' ? '、' : ', ');

// A field such as the genre holds several names in one text ("玄幻、都市").
export function displayList(value?: string | null): string {
  if (!value || getLanguage() === 'zh-CN') return value ?? '';
  return joinList(value.split(/[、,，]/).map(part => displayText(part.trim())).filter(Boolean));
}

// The analysis stores some kinds as codes, in titles ("Điểm cốt truyện - conflict") and tags.
const MEMORY_CODES = new Map(Object.entries({
  revelation: '揭示', conflict: '冲突', resolution: '解决', transition: '过渡', planted: '已埋下', resolved: '已回收',
}));
export function memoryText(value: string): string {
  return displayText(value).replace(/(^| - )([a-z]+)$/, (whole, lead, code) => (MEMORY_CODES.has(code) ? lead + displayText(MEMORY_CODES.get(code)) : whole));
}

// Show usable command aliases instead of translating commands into invalid triggers.
export function displayTriggers(triggers: string[]): string[] {
  if (getLanguage() === 'zh-CN' || !triggers.some(trigger =>
    /^\/story-(deslop|(long|short)-(analyze|scan|write))$/.test(trigger)
  )) return triggers;
  const aliases = triggers.filter(trigger => !/[\u3400-\u9fff]/u.test(trigger));
  return aliases.length ? aliases : triggers;
}
