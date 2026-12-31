import { localizeErrorBody } from './progress';
import { getLanguage, t } from './runtime';

export function apiFetch(url: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  headers.set('X-UI-Language', getLanguage());
  return fetch(url, { ...init, headers }).then(response => {
    if (!response.ok) {
      const read = response.json.bind(response);
      response.json = async () => localizeErrorBody(await read());
    }
    return response;
  }).catch(error => {
    // The browser's own text ("Failed to fetch") is English whatever the UI language is.
    // It stays a TypeError: callers use that to recognise a connection failure.
    if (error instanceof TypeError) throw new TypeError(t('网络错误，请检查网络连接'));
    throw error;
  });
}

// Why the server refused a request, or its status when it gave no reason.
export async function httpErrorText(response: Response): Promise<string> {
  const body = await response.json().catch(() => null);
  const reason = body?.detail;
  return typeof reason === 'string' && reason ? reason : t('请求失败 ({0})', [response.status]);
}
