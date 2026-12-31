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
  const translated = catalogs[getLanguage()][source] ?? source;
  return translated.replace(/\{(\d+)\}/g,(match, index) => Number(index)<values.length ? String(values[Number(index)]??'') : match);
}
export function setLanguage(language: Language) {
  if (!supported.includes(language)) return;
  localStorage.setItem(KEY,language);
  window.location.reload();
}
