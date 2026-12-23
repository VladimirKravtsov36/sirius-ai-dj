/**
 * Конфигурация приложения.
 *
 * Подключение настоящей нейросети: укажите VITE_AI_URL в .env — бэкенд принимает
 * POST { chat: { chatId, title, messages, messageCount, context } } (контекст
 * всегда только ОДНОГО чата — того, в который отправлено сообщение) и возвращает
 * { text, mixName, source, songs? }. Пока URL пуст, диджей отвечает встроенной
 * демонстрационной логикой на основе того же контекста.
 */

const env = import.meta.env as Record<string, string | undefined>;

/** URL бэкенда ИИ или null для встроенного демо-режима. */
export const aiUrl: string | null = env.VITE_AI_URL?.trim() || null;

/**
 * URL сервера RAVIX (полная интеграция): /login, /chats, /turns, /audio.
 * Пусто — демо-режим со встроенной логикой диджея. В девопе задают '/api'
 * (прокси Vite), в проде пусто — SPA отдаёт сам сервер ravix с того же origin.
 */
export const apiUrl: string = (env.VITE_API_URL?.trim() || '').replace(/\/+$/, '');

/** Сколько песен диджей предлагает за один ответ. */
export function songsPerReply(): number {
  const n = Number(env.VITE_SONGS_PER_REPLY);
  return Number.isFinite(n) && n > 0 ? Math.min(Math.round(n), 5) : 5;
}
