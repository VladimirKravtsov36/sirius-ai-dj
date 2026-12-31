/** Общие типы данных приложения. */

export type ChatRole = 'user' | 'bot';

/** Песня из каталога рекомендаций. */
export interface Song {
  choiceNumber?: number;
  id: string;
  title: string;
  artists: string[];
  release: string | null;
  durationSec: number | null;
}

/** Вложенное аудио сообщения. Малые файлы хранятся целиком как data URL. */
export interface AudioAttachment {
  name: string;
  size: number;
  mime: string;
  dur: number | null;
  data: string | null;
}

export interface ChatMessage {
  id: string;
  role: ChatRole;
  text: string;
  at: number;
  mixId: string | null;
  songs?: Song[];
  selectedSong?: Song;
  audio?: AudioAttachment;
}

export interface MixTrack {
  title: string;
  durationSec: number | null;
  version: number | null;
  chat: string;
}

export interface MixDraft {
  token: string;
  tracks: [MixTrack | null, MixTrack | null];
  slot: 0 | 1 | null;
  options: MixTrack[];
  hint: string;
  offer: boolean;
}

export interface MixAction {
  kind: 'confirm' | 'swap' | 'replace' | 'pick' | 'cancel' | 'add';
  token: string;
  index?: number;
}

export interface ChatContextData {
  mixDraft?: MixDraft | null;
  pickedSongs?: Song[];
  lastMixId?: string;
  requests?: number;
  [key: string]: unknown;
}

export interface Chat {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: ChatMessage[];
  settings: Record<string, unknown>;
  context: ChatContextData;
}

/** Микс — элемент общего списка плеера и коллекции. */
export interface Mix {
  id: string;
  name: string;
  source: string;
  chatId: string | null;
  saved: boolean;
  createdAt: number;
  /** Реальное аудио версии (RAVIX): /audio/{id}; в демо-режиме отсутствует. */
  audioUrl?: string | null;
  /** Длительность реального аудио в секундах; null/undefined — демо-микс. */
  durationSec?: number | null;
}

export interface AppState {
  version: number;
  activeChatId: string | null;
  chats: Chat[];
  mixes: Mix[];
}

/** Этап подготовки ответа диджеем. */
export type DJStage = 'thinking' | 'mixing' | 'rendering' | 'uploading' | 'crossfading';

/** Раздел приложения. */
export type ViewName = 'about' | 'studio' | 'collection';

/** Ответ диджея (локальная логика или бэкенд). */
export interface DJReply {
  text: string;
  mixName: string;
  source: string;
  offerSongs?: boolean;
  songs?: Song[];
}

/** Аудио, подготовленное к отправке вместе с сообщением. */
export interface PreparedAudio extends AudioAttachment {
  url: string;
}

/** Опции окна подтверждения (удаление чата / микса из коллекции). */
export interface ConfirmOptions {
  title?: string;
  intro?: string;
  outro?: string;
  yes?: string;
  warn?: string;
}
