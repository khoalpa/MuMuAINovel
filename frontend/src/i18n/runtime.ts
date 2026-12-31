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

// Show usable command aliases instead of translating commands into invalid triggers.
export function displayTriggers(triggers: string[]): string[] {
  if (getLanguage() === 'zh-CN' || !triggers.some(trigger =>
    /^\/story-(deslop|(long|short)-(analyze|scan|write))$/.test(trigger)
  )) return triggers;
  const aliases = triggers.filter(trigger => !/[\u3400-\u9fff]/u.test(trigger));
  return aliases.length ? aliases : triggers;
}
