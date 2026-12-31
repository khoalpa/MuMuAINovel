import { message } from 'antd';
import { getLanguage } from '../i18n/runtime';

// A failed request has two reporters: the shared API layer, which knows the reason, and the page
// that made the call, which knows what the user was doing ("Save failed"). Showing both put two
// notices on screen for one error. The API layer now leaves its reason here instead; the page's
// own notice, raised while it handles the same rejection, picks the reason up. If the page stays
// silent, the reason is shown on its own.

export interface Reason {
  text: string;
  /** Raw forms of the same reason that a page may have put in its notice. */
  raw: string[];
}

const VISIBLE_MS = 3000;
const showError = message.error;
let pending: Reason[] = [];
let timer: ReturnType<typeof setTimeout> | undefined;
let lastShown = { text: '', at: 0 };

export function mergeReasons(notice: string, reasons: Reason[]): string {
  let merged = notice;
  for (const { text, raw } of reasons) {
    for (const form of raw) {
      if (form && form !== text) merged = merged.split(form).join(text);
    }
    if (merged.includes(text)) continue;
    const chinese = getLanguage() === 'zh-CN';
    const separator = /[.!?。！？]\s*$/.test(merged) ? (chinese ? '' : ' ') : (chinese ? '：' : ': ');
    merged = merged.trimEnd() + separator + text;
  }
  return merged;
}

export function reportRequestError(text: string, raw: unknown[] = []) {
  pending.push({ text, raw: raw.filter((form): form is string => typeof form === 'string') });
  // The page handles the rejection in the same turn, before this timer runs.
  timer ??= setTimeout(() => {
    const reasons = new Set(pending.map(reason => reason.text));
    pending = [];
    timer = undefined;
    for (const reason of reasons) {
      // Several requests of one page can fail for the same reason, such as a stopped server.
      if (Date.now() - lastShown.at < VISIBLE_MS && lastShown.text.includes(reason)) continue;
      showError({ content: reason, key: reason });
    }
  }, 0);
}

function withReason(show: typeof message.error): typeof message.error {
  return (content, ...rest) => {
    if (!pending.length) return show(content, ...rest);
    const reasons = pending;
    pending = [];
    clearTimeout(timer);
    timer = undefined;
    const merge = (notice: string) => {
      const text = mergeReasons(notice, reasons);
      lastShown = { text, at: Date.now() };
      return text;
    };
    if (typeof content === 'string') return show(merge(content), ...rest);
    if (content && typeof content === 'object' && 'content' in content && typeof content.content === 'string') {
      return show({ ...content, content: merge(content.content) }, ...rest);
    }
    return show(content, ...rest);
  };
}

message.error = withReason(message.error);
message.warning = withReason(message.warning);
