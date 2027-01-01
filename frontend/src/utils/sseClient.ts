import { getLanguage } from '../i18n/runtime';
import { apiFetch, httpErrorText } from '../i18n/apiFetch';
import { progressText } from '../i18n/progress';
import { offerHigherLimit } from './tokenLimit';
/* eslint-disable @typescript-eslint/no-explicit-any */
export interface SSEMessage {
  type: 'progress' | 'chunk' | 'result' | 'error' | 'done';
  message?: string;
  progress?: number;
  word_count?: number;
  status?: 'processing' | 'success' | 'error' | 'warning' | 'step_failures';
  content?: string;
  data?: any;
  error?: string;
  code?: number;
}

export interface SSEClientOptions {
  onProgress?: (message: string, progress: number, status: string, wordCount?: number) => void;
  onChunk?: (content: string) => void;
  onResult?: (data: any) => void;
  onError?: (error: string, code?: number) => void;
  onComplete?: () => void;
  onConnectionError?: (error: Event) => void;
  signal?: AbortSignal;
}

/** Shown whenever a stream stops before the server reported success or failure. */
export const connectionLostText = () => progressText('连接中断，操作未完成。请先检查结果再重试');

export class SSEClient {
  private eventSource: EventSource | null = null;
  private url: string;
  private options: SSEClientOptions;
  private accumulatedContent: string = '';

  constructor(url: string, options: SSEClientOptions = {}) {
    this.url = url;
    this.options = options;
  }

  connect(): Promise<any> {
    return new Promise((resolve, reject) => {
      try {
        const url = new URL(this.url, window.location.href);
        url.searchParams.set('ui_language', getLanguage());
        this.eventSource = new EventSource(url);

        this.eventSource.onmessage = (event) => {
          try {
            const message: SSEMessage = JSON.parse(event.data);
            this.handleMessage(message, resolve, reject);
          } catch (error) {
            console.error('解析SSE消息失败:', error);
          }
        };

        this.eventSource.onerror = (error) => {
          console.error('SSE连接错误:', error);
          if (this.options.onConnectionError) {
            this.options.onConnectionError(error);
          }
          this.close();
          reject(new Error('SSE连接失败'));
        };

      } catch (error) {
        reject(error);
      }
    });
  }

  private handleMessage(message: SSEMessage, resolve: (value: any) => void, reject: (reason?: any) => void) {
    switch (message.type) {
      case 'progress':
        if (this.options.onProgress && message.progress !== undefined) {
          this.options.onProgress(
            // step_failures carries JSON for the page, not text for the user.
            message.status === 'step_failures' ? message.message || '' : progressText(message.message),
            message.progress,
            message.status || 'processing',
            message.word_count
          );
        }
        break;

      case 'chunk':
        if (message.content) {
          this.accumulatedContent += message.content;
          if (this.options.onChunk) {
            this.options.onChunk(message.content);
          }
        }
        break;

      case 'result':
        if (this.options.onResult && message.data) {
          this.options.onResult(message.data);
        }
        break;

      case 'error':
        if (this.options.onError) {
          this.options.onError(progressText(message.error || '未知错误'), message.code);
        }
        this.close();
        reject(new Error(progressText(message.error || '未知错误')));
        break;

      case 'done':
        if (this.options.onComplete) {
          this.options.onComplete();
        }
        this.close();
        if (!this.options.onResult && this.accumulatedContent) {
          resolve({ content: this.accumulatedContent });
        } else {
          resolve(true);
        }
        break;
    }
  }

  close() {
    if (this.eventSource) {
      this.eventSource.close();
      this.eventSource = null;
    }
  }

  getAccumulatedContent(): string {
    return this.accumulatedContent;
  }
}

export class SSEPostClient {
  private url: string;
  private data: any;
  private options: SSEClientOptions;
  private abortController: AbortController | null = null;
  private externalAbortHandler: (() => void) | null = null;
  private accumulatedContent: string = '';
  private resultData: any = null;
  private settled = false;
  private askAgain = false;

  constructor(url: string, data: any, options: SSEClientOptions = {}) {
    this.url = url;
    this.data = data;
    this.options = options;
  }

  async connect(): Promise<any> {
    return new Promise((resolve, reject) => {
      this.run(resolve, reject);
    });
  }

  private async run(resolve: (value: any) => void, reject: (reason?: any) => void) {
    do {
      this.askAgain = false;
      this.accumulatedContent = '';
      this.resultData = null;
      await this.connectInternal(resolve, reject);
    } while (this.askAgain);
  }

  private async connectInternal(resolve: (value: any) => void, reject: (reason?: any) => void) {
      try {
        if (this.options.signal?.aborted) {
          throw new DOMException('请求已取消', 'AbortError');
        }

        this.abortController = new AbortController();

        if (this.options.signal) {
          this.externalAbortHandler = () => this.abortController?.abort();
          this.options.signal.addEventListener('abort', this.externalAbortHandler, { once: true });
        }

        const response = await apiFetch(this.url, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          credentials: 'include',
          body: JSON.stringify(this.data),
          signal: this.abortController.signal,
        });

        if (!response.ok) {
          throw new Error(await httpErrorText(response));
        }

        const reader = response.body?.getReader();
        const decoder = new TextDecoder();

        if (!reader) {
          throw new Error('无法获取响应流');
        }

        let buffer = '';
        while (true) {
          const { done, value } = await reader.read();

          if (done) {
            break;
          }

          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split('\n\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.trim() === '' || line.startsWith(':')) {
              continue;
            }

            try {
              // 解析数据
              const dataMatch = line.match(/^data: (.+)$/m);
              if (dataMatch) {
                const data = JSON.parse(dataMatch[1]);

                // 标准消息处理
                const message: SSEMessage = data;
                await this.handleMessage(message, resolve, reject);
              }
            } catch (error) {
              console.error('解析SSE消息失败:', error, line);
            }
          }
        }

        if (!this.askAgain) this.endWithoutSignal(connectionLostText(), resolve, reject);
      } catch (error: any) {
        if (error.name === 'AbortError') {
          console.log('请求已取消');
          this.settled = true;
          reject(error);
        } else {
          console.error('SSE POST请求失败:', error);
          // fetch and the body reader report a dropped connection as a TypeError ("network error").
          const lost = error instanceof TypeError;
          this.endWithoutSignal(lost ? connectionLostText() : error.message || '请求失败', resolve, reject);
        }
      } finally {
        if (this.options.signal && this.externalAbortHandler) {
          this.options.signal.removeEventListener('abort', this.externalAbortHandler);
          this.externalAbortHandler = null;
        }
      }
  }

  private async handleMessage(message: SSEMessage, resolve: (value: any) => void, reject: (reason?: any) => void) {
    if (this.askAgain) return; // the rest of an answer that will be asked for again
    switch (message.type) {
      case 'progress':
        if (this.options.onProgress && message.progress !== undefined) {
          this.options.onProgress(
            // step_failures carries JSON for the page, not text for the user.
            message.status === 'step_failures' ? message.message || '' : progressText(message.message),
            message.progress,
            message.status || 'processing',
            message.word_count
          );
        }
        break;

      case 'chunk':
        if (message.content) {
          this.accumulatedContent += message.content;
          if (this.options.onChunk) {
            this.options.onChunk(message.content);
          }
        }
        break;

      case 'result':
        if (this.options.onResult && message.data) {
          this.options.onResult(message.data);
        }
        this.resultData = message.data;
        break;

      case 'error':
        // The user may raise the token limit that cut off the answer: then the same request runs again.
        if (!this.settled && await offerHigherLimit(message.error)) this.askAgain = true;
        else this.fail(progressText(message.error || '未知错误'), reject, message.code);
        break;

      case 'done':
        this.finish(resolve);
        break;
    }
  }

  // The promise is settled before the callback runs: some callers throw from their callback,
  // which used to leave the promise pending and the screen waiting forever.
  private finish(resolve: (value: any) => void) {
    if (this.settled) return;
    this.settled = true;
    if (this.resultData) {
      resolve(this.resultData);
    } else if (this.accumulatedContent) {
      resolve({ content: this.accumulatedContent });
    } else {
      resolve(true);
    }
    try {
      this.options.onComplete?.();
    } catch (error) {
      console.error('SSE完成回调失败:', error);
    }
  }

  private fail(message: string, reject: (reason?: any) => void, code?: number) {
    if (this.settled) return;
    this.settled = true;
    reject(new Error(message));
    try {
      this.options.onError?.(message, code);
    } catch {
      // Already reported through the rejected promise.
    }
  }

  // The stream stopped without a "done" or "error" event. The server sends the result only
  // after saving, so once it has arrived the work is complete.
  private endWithoutSignal(message: string, resolve: (value: any) => void, reject: (reason?: any) => void) {
    if (this.resultData) {
      this.finish(resolve);
    } else {
      this.fail(message, reject);
    }
  }

  abort() {
    if (this.abortController) {
      this.abortController.abort();
    }
  }

  getAccumulatedContent(): string {
    return this.accumulatedContent;
  }
}

export async function ssePost<T = any>(
  url: string,
  data: any,
  options: SSEClientOptions = {}
): Promise<T> {
  const client = new SSEPostClient(url, data, options);
  try {
    return await client.connect();
  } finally {
    client.abort();
  }
}