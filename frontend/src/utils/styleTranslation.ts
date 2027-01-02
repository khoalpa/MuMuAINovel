import { useCallback, useRef, useState } from 'react';
import { getLanguage } from '../i18n/runtime';
import { writingStyleApi } from '../services/api';

/** A translated name, description, tag or prompt of a writing style. */
export interface StyleTranslation {
  text: string;
  /** Lines that still contain Chinese. */
  untranslated: number;
  /** A list of forbidden Chinese words became a list of worn phrases in the interface language. */
  list_replaced: boolean;
}

/** Translations by their original text. */
export type StyleTranslations = Record<string, StyleTranslation>;

interface TranslateOptions {
  signal?: AbortSignal;
  onProgress?: (percent: number) => void;
  /** Ask the AI even for texts that have a translation. */
  again?: boolean;
}

const KEY = `mumu.style-translations.${getLanguage()}`;
const MAX_STORED = 2_000_000; // characters; browsers allow about 5 million for the whole site

const isChinese = (text?: string | null): text is string => /[\u3400-\u9fff]/.test(text ?? '');

/** Whether the AI can translate one of the texts into the interface language. */
export const canTranslate = (...texts: (string | null | undefined)[]) =>
  getLanguage() !== 'zh-CN' && texts.some(isChinese);

function load(): StyleTranslations {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? '{}');
  } catch {
    return {};
  }
}

function store(added: StyleTranslations) {
  // A text that stayed as it was gets another chance after the page is opened again.
  const useful = Object.entries(added).filter(([source, { text }]) => text !== source);
  let all = Object.entries({ ...load(), ...Object.fromEntries(useful) });
  if (JSON.stringify(all).length > MAX_STORED) all = all.slice(all.length >> 1); // the newest are last
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(all)));
  } catch {
    // Without room in the browser the translations last until the page is closed.
  }
}

/** Translates texts of writing styles with the AI of the user. This browser keeps the results. */
export function useStyleTranslations() {
  const [translations, setTranslations] = useState(load);
  const latest = useRef(translations);

  const translate = useCallback(async (texts: (string | null | undefined)[], { signal, onProgress, again }: TranslateOptions = {}) => {
    const missing = [...new Set(texts.filter(isChinese))].filter(text => again || !latest.current[text]);
    if (missing.length) {
      const reply = await writingStyleApi.translate(missing, { signal, onProgress: (_, percent) => onProgress?.(percent) });
      const added = Object.fromEntries(missing.map((text, index) => [text, reply.translations[index]]));
      latest.current = { ...latest.current, ...added };
      setTranslations(latest.current);
      store(added);
    }
    return latest.current;
  }, []);

  return { translations, translate };
}
