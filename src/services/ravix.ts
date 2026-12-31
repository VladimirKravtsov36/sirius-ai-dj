/**
 * Клиент API RAVIX: вход, чаты, ходы диалога, аудио версий.
 *
 * Используется, когда задан VITE_API_URL (см. config.ts). Cookie сессии
 * работает «из коробки»: в девопе — прокси Vite (тот же origin), в проде
 * SPA отдаёт сам сервер ravix.
 */

import { apiUrl } from './config';

/** Событие в истории чата ravix (user / assistant / cover). */
export interface RavixEvent {
  choices?: { number: number; title: string; artists: string[]; release: string | null; durationSec: number | null }[];
  source?: string;
  durationSec?: number;
  type?: string;
  text?: string;
  status?: string;
  job_id?: string;
  result_audio_id?: string;
  /** Название исходной песни (в событиях cover). */
  title?: string;
  artists?: string[];
  retryable?: boolean;
  ts?: number;
  [key: string]: unknown;
}

/** Снимок чата ravix (ответы GET /chats/{id} и POST /turns). */
export interface RavixChatView {
  mix_draft?: import('../types').MixDraft | null;
  id: string;
  title?: string;
  updated?: number;
  events: RavixEvent[];
  active_job?: { job_id: string; status: string } | null;
}

/** Ошибка API со статусом: 404 — чат/задача не найдены (например, смена сессии). */
export class RavixApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** 401 — нет сессии: нужен вход (пароль сервера). */
export class RavixUnauthorized extends RavixApiError {
  constructor() {
    super(401, 'Требуется вход');
  }
}

const SESSION_KEY = 'ravix-session';
let memorySession = '';

/** Токен сессии: localStorage, а при недоступности хранилища — память вкладки. */
export function storedSession(): string {
  if (memorySession) return memorySession;
  try {
    memorySession = localStorage.getItem(SESSION_KEY) || '';
  } catch {
    /* приватный режим — токен живёт до перезагрузки */
  }
  return memorySession;
}

export function storeSession(token: string): void {
  memorySession = token;
  try {
    if (token) localStorage.setItem(SESSION_KEY, token);
    else localStorage.removeItem(SESSION_KEY);
  } catch {
    /* хранилище недоступно — токен остаётся в памяти вкладки */
  }
}

function sessionHeaders(): Record<string, string> {
  const token = storedSession();
  return token ? { 'X-Ravix-Session': token } : {};
}

function detailOf(body: unknown): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  return typeof d === 'string' ? d : '';
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl + path, {
      credentials: 'same-origin',
      ...init,
      headers: {
        ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        // Cookie браузер может не хранить (iframe-предпросмотр, приватность) —
        // дублируем вход токеном сессии, выданным при /login.
        ...sessionHeaders(),
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new Error('Сервер недоступен — проверьте соединение.');
  }
  if (res.status === 401) throw new RavixUnauthorized();
  const body = (await res.json().catch(() => null)) as unknown;
  if (!res.ok) throw new RavixApiError(res.status, detailOf(body) || `Ошибка сервера: ${res.status}`);
  return body as T;
}

export async function login(password: string): Promise<void> {
  const result = await request<{ ok?: boolean; session?: string }>('/login', {
    method: 'POST',
    body: JSON.stringify({ password }),
  });
  if (!result?.session) {
    throw new Error('Сервер не выдал токен сессии — обновите сервер RAVIX.');
  }
  storeSession(result.session);
}

/** Есть ли живая сессия: лёгкий запрос списка чатов. */
export async function authenticated(): Promise<boolean> {
  try {
    await request('/chats');
    return true;
  } catch (error) {
    if (error instanceof RavixUnauthorized) return false;
    throw error; // сеть/сервер — не путаем с «нужен вход»
  }
}

export async function createChat(): Promise<{ id: string }> {
  return request('/chats', { method: 'POST', body: '{}' });
}

export async function getChat(chatId: string): Promise<RavixChatView> {
  return request(`/chats/${encodeURIComponent(chatId)}`);
}

/** Ход диалога; playerVersion — правка выбранной версии (блок 01 доски). */
export async function sendTurn(
  chatId: string,
  message: string,
  playerVersion?: number,
  mixAction?: import("../types").MixAction,
): Promise<RavixChatView> {
  return request('/turns', {
    method: 'POST',
    body: JSON.stringify({
      chat_id: chatId,
      message,
      mix_action: mixAction,
      ...(typeof playerVersion === 'number' && playerVersion >= 1
        ? { player_version: playerVersion }
        : {}),
    }),
  });
}

/** Повтор неудавшейся генерации теми же параметрами (план Гоши). */
export async function retryTurn(chatId: string, jobId: string): Promise<RavixChatView> {
  return request('/turns', {
    method: 'POST',
    body: JSON.stringify({ chat_id: chatId, retry_job_id: jobId }),
  });
}

/** В старых чатах у карточек сохранён URL версии, без отдельного ID. */
export function versionId(url?: string | null): string | null {
  const prefix = apiUrl + '/audio/';
  if (!url?.startsWith(prefix)) return null;
  const id = url.slice(prefix.length);
  return /^(?!upload-|mix-)[a-zA-Z0-9_-]+$/.test(id) ? id : null;
}

export function versionLyrics(id: string, signal: AbortSignal): Promise<{ lyrics: string }> {
  return request('/audio/' + encodeURIComponent(id) + '/lyrics', { signal });
}

/** Потоковое аудио версии; download — сохранить файл (?download=1). */
export function audioUrl(audioId: string, download = false): string {
  return `${apiUrl}/audio/${encodeURIComponent(audioId)}${download ? '?download=1' : ''}`;
}

/**
 * URL /audio с токеном сессии в query: <audio> и ссылка скачивания не могут
 * отправлять заголовок X-Ravix-Session. Cookie при этом тоже принимается.
 */
export function mediaUrl(url: string, download = false): string {
  const params: string[] = [];
  if (download) params.push('download=1');
  const token = storedSession();
  if (token) params.push(`session=${encodeURIComponent(token)}`);
  if (!params.length) return url;
  return `${url}${url.includes('?') ? '&' : '?'}${params.join('&')}`;
}

let modeProbe: Promise<boolean> | null = null;

/**
 * RAVIX-режим без явного VITE_API_URL (прод: SPA отдаёт сам сервер).
 * Проба /chats: сервер ravix отвечает JSON (200 или 401), статический хостинг
 * — HTML/404. Результат кешируется.
 */
export function isRavixMode(): Promise<boolean> {
  if (apiUrl) return Promise.resolve(true);
  if (!modeProbe) {
    modeProbe = fetch('/chats', { credentials: 'same-origin' })
      .then((res) => (res.headers.get('content-type') || '').includes('json'))
      .catch(() => false);
  }
  return modeProbe;
}

export function sendAudio(chatId: string, files: File[], message: string): Promise<RavixChatView> {
  const form = new FormData();
  for (const file of files) form.append('files', file);
  form.append('message', message);
  return request('/chats/' + encodeURIComponent(chatId) + '/audio', { method: 'POST', body: form });
}
