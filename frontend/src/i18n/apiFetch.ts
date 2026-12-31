import { getLanguage } from './runtime';

export function apiFetch(url: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  headers.set('X-UI-Language', getLanguage());
  return fetch(url, { ...init, headers });
}
