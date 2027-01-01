import { apiFetch } from '../i18n/apiFetch';

/** What fits a model. The server leaves out what the service behind the model does not report. */
export interface TokenLimitAdvice {
  suggested: number | null;
  /** What the longest answers of the app take. */
  need: number;
  /** The longest answer that the model has room for. */
  ceiling: number | null;
  /** The limit saved in the settings. */
  current: number | null;
}

interface ModelConfig {
  provider?: string;
  api_key?: string;
  api_base_url?: string;
  llm_model?: string;
}

async function post(url: string, body: unknown) {
  const response = await apiFetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

export const getTokenLimitAdvice = (model: ModelConfig): Promise<TokenLimitAdvice> =>
  post('/api/settings/token-limit', model);

// The text of TruncatedReply in backend/app/services/token_limit.py, before it is translated.
const CUT = /AI的回答在 (\d+) 个 Token 处被截断/;

type Ask = (limit: number, suggested: number | null) => Promise<boolean>;
let ask: Ask | undefined;
let asking = false;

/** TokenLimitDialog puts itself here, so that code outside React can open it. */
export const setTokenLimitDialog = (dialog?: Ask) => { ask = dialog; };

/**
 * After an answer was cut off at the token limit, offers to raise the limit.
 * True once the higher limit is saved: the caller can then ask the AI again.
 * False for any other error, and when the user declines, so that the caller reports the error.
 */
export async function offerHigherLimit(error?: string | null): Promise<boolean> {
  const limit = Number(CUT.exec(error ?? '')?.[1]);
  if (!limit || !ask || asking) return false;
  asking = true;
  try {
    const advice: TokenLimitAdvice = await post('/api/settings/token-limit', { cut_at: limit });
    // The limit came from elsewhere, such as the preset for chapter analysis, or has changed since.
    if (advice.current !== limit) return false;
    if (!(await ask(limit, advice.suggested))) return false;
    await post('/api/settings', { max_tokens: advice.suggested });
    return true;
  } catch {
    return false;
  } finally {
    asking = false;
  }
}

/** For requests that report a failed answer in the field `error` instead of an HTTP error. */
export async function askAgainWhenCut<T extends { error?: string }>(request: () => Promise<T>): Promise<T> {
  const reply = await request();
  return (await offerHigherLimit(reply.error)) ? request() : reply;
}
