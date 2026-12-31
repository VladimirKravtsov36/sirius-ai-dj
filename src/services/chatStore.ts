/**
 * Стор чатов и миксов: хранение в localStorage, строгая валидация
 * загруженного состояния, иммутабельные обновления и подписки.
 *
 * Порт модуля MixDJChats из исходной версии. Ключ хранилища сохранён
 * ('mixdj.chats.v1'), поэтому данные старой версии подхватываются как есть.
 *
 * В React состояние читается через useSyncExternalStore (см. hooks/useChatStore.ts),
 * поэтому каждое изменение публикует новый объект-снимок верхнего уровня.
 */

import type {
  AppState,
  AudioAttachment,
  Chat,
  ChatContextData,
  ChatMessage,
  ChatRole,
  Mix,
  Song,
} from '../types';
import { createDefaultAdapter, deepClone, type StorageAdapter } from './storage';

const VERSION = 1;
const DEFAULT_TITLE = 'Новый чат';
const MAX_TITLE_LENGTH = 60;

export function generateId(prefix: string): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/* ---------------- Валидация данных из хранилища ---------------- */

function validateSongs(list: unknown): Song[] | null {
  if (!Array.isArray(list)) return null;
  const songs = list.map(validateSong).filter(Boolean).slice(0, 5) as Song[];
  return songs.length ? songs : null;
}

function validateSong(song: unknown): Song | null {
  if (!isObject(song)) return null;
  if (typeof song.id !== 'string' || !song.id || typeof song.title !== 'string' || !song.title.trim()) {
    return null;
  }
  return {
    id: song.id,
    choiceNumber: typeof song.choiceNumber === "number" ? song.choiceNumber : undefined,
    title: song.title,
    artists: Array.isArray(song.artists)
      ? song.artists.filter((a): a is string => typeof a === 'string' && !!a)
      : [],
    release: typeof song.release === 'string' && song.release ? song.release : null,
    durationSec: Number.isFinite(song.durationSec) ? (song.durationSec as number) : null,
  };
}

function validateAudio(audio: unknown): AudioAttachment | null {
  if (!isObject(audio)) return null;
  const name =
    typeof audio.name === 'string' && audio.name.trim() ? audio.name.trim().slice(0, 200) : null;
  const size = Number.isFinite(audio.size) && (audio.size as number) >= 0 ? Math.round(audio.size as number) : null;
  if (!name || size === null) return null;
  return {
    name,
    size,
    mime: typeof audio.mime === 'string' && audio.mime ? audio.mime.slice(0, 100) : 'audio',
    dur: Number.isFinite(audio.dur) && (audio.dur as number) >= 0 ? Math.round(audio.dur as number) : null,
    data:
      typeof audio.data === 'string' && audio.data.slice(0, 5) === 'data:' && audio.data.length <= 1500000
        ? audio.data
        : null,
  };
}

function validateMessage(message: unknown): ChatMessage | null {
  if (!isObject(message)) return null;
  if (
    typeof message.id !== 'string' ||
    !message.id ||
    (message.role !== 'user' && message.role !== 'bot') ||
    typeof message.text !== 'string' ||
    !message.text.trim() ||
    !Number.isFinite(message.at)
  ) {
    return null;
  }
  const result: ChatMessage = {
    id: message.id,
    role: message.role as ChatRole,
    text: message.text,
    at: message.at as number,
    mixId: typeof message.mixId === 'string' ? message.mixId : null,
  };
  const songs = validateSongs(message.songs);
  if (songs) result.songs = songs;
  const selectedSong = validateSong(message.selectedSong);
  if (selectedSong) result.selectedSong = selectedSong;
  const audio = validateAudio(message.audio);
  if (audio) result.audio = audio;
  return result;
}

function validateContext(context: unknown): ChatContextData {
  if (!isObject(context)) return {};
  const result: ChatContextData = deepClone(context) as ChatContextData;
  if (result.pickedSongs !== undefined) {
    const picked = Array.isArray(result.pickedSongs)
      ? (result.pickedSongs.map(validateSong).filter(Boolean) as Song[])
      : [];
    result.pickedSongs = picked;
  }
  return result;
}

function validateChat(chat: unknown): Chat | null {
  if (!isObject(chat)) return null;
  if (
    typeof chat.id !== 'string' ||
    !chat.id ||
    typeof chat.title !== 'string' ||
    !Number.isFinite(chat.createdAt) ||
    !Number.isFinite(chat.updatedAt) ||
    !Array.isArray(chat.messages)
  ) {
    return null;
  }
  return {
    id: chat.id,
    title: chat.title.slice(0, MAX_TITLE_LENGTH),
    createdAt: chat.createdAt as number,
    updatedAt: chat.updatedAt as number,
    messages: chat.messages.map(validateMessage).filter(Boolean) as ChatMessage[],
    settings: isObject(chat.settings) ? deepClone(chat.settings) : {},
    context: validateContext(chat.context),
  };
}

function validateMix(mix: unknown): Mix | null {
  if (!isObject(mix)) return null;
  if (
    typeof mix.id !== 'string' ||
    !mix.id ||
    typeof mix.name !== 'string' ||
    typeof mix.source !== 'string' ||
    typeof mix.saved !== 'boolean' ||
    !Number.isFinite(mix.createdAt)
  ) {
    return null;
  }
  return {
    id: mix.id,
    name: mix.name,
    source: mix.source,
    chatId: typeof mix.chatId === 'string' ? mix.chatId : null,
    saved: mix.saved,
    createdAt: mix.createdAt as number,
    audioUrl: typeof mix.audioUrl === 'string' && mix.audioUrl ? mix.audioUrl : null,
    durationSec:
      typeof mix.durationSec === 'number' && Number.isFinite(mix.durationSec)
        ? mix.durationSec
        : null,
  };
}

function validateState(data: unknown): AppState | null {
  if (!isObject(data) || !Array.isArray(data.chats) || !Array.isArray(data.mixes)) return null;

  const chats: Chat[] = [];
  const chatIds = new Set<string>();
  for (const item of data.chats) {
    const chat = validateChat(item);
    if (chat && !chatIds.has(chat.id)) {
      chatIds.add(chat.id);
      chats.push(chat);
    }
  }

  const mixes: Mix[] = [];
  const mixIds = new Set<string>();
  for (const item of data.mixes) {
    const mix = validateMix(item);
    if (mix && !mixIds.has(mix.id)) {
      mixIds.add(mix.id);
      mixes.push(mix);
    }
  }

  chats.sort((a, b) => b.updatedAt - a.updatedAt);

  const activeChatId = chats.some((c) => c.id === data.activeChatId)
    ? (data.activeChatId as string)
    : chats.length
      ? chats[0].id
      : null;

  return { version: VERSION, activeChatId, chats, mixes };
}

/* ---------------- Названия чатов по первому сообщению ---------------- */

function generateChatTitle(text: string): string {
  let result = text
    .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, '')
    .replace(/[^a-zA-Zа-яА-ЯёЁ0-9\s-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  const introductions = [
    'хотел бы', 'хотела бы', 'здравствуйте', 'здравствуй', 'пожалуйста', 'привет',
    'помоги', 'подскажи', 'сделай', 'нужно', 'надо', 'хочу', 'хай', 'ку', 'эй', 'я', 'мне', 'мы',
  ];

  let changed = true;
  while (changed && result) {
    changed = false;
    for (const word of introductions) {
      const regex = new RegExp('^' + word.replace(/\s+/g, '\\s+') + '(?:\\s+|$)', 'i');
      if (regex.test(result)) {
        result = result.replace(regex, '').trim();
        changed = true;
        break;
      }
    }
  }

  const words = result.split(/\s+/).filter(Boolean).slice(0, 5);
  if (!words.length) return DEFAULT_TITLE;

  result = words.join(' ');
  result = result.charAt(0).toLocaleUpperCase('ru-RU') + result.slice(1);

  if (result.length > 32) {
    const shortened = result.slice(0, 32);
    const lastSpace = shortened.lastIndexOf(' ');
    result = (lastSpace > 0 ? shortened.slice(0, lastSpace) : shortened.slice(0, 31)).trim() + '…';
  }

  return result || DEFAULT_TITLE;
}

function createEmptyChat(): Chat {
  const now = Date.now();
  return {
    id: generateId('chat'),
    title: DEFAULT_TITLE,
    createdAt: now,
    updatedAt: now,
    messages: [],
    settings: {},
    context: {},
  };
}

function createEmptyState(): AppState {
  const chat = createEmptyChat();
  return { version: VERSION, activeChatId: chat.id, chats: [chat], mixes: [] };
}

/* ---------------- Стор ---------------- */

export interface ChatStore {
  init(): Promise<void>;
  ready(): boolean;
  getState(): AppState;
  subscribe(listener: () => void): () => void;
  getActiveChatId(): string | null;
  getChat(id: string | null): Chat | null;
  createChat(): Chat;
  selectChat(id: string): void;
  renameChat(id: string, title: string): boolean;
  deleteChat(id: string): boolean;
  copyChat(id: string): Chat | null;
  addMessage(
    chatId: string,
    role: ChatRole,
    text: string,
    mixId?: string | null,
    extra?: { songs?: Song[] | null; selectedSong?: Song; audio?: AudioAttachment } | null,
  ): ChatMessage | null;
  updateChatContext(chatId: string, patch: ChatContextData): boolean;
  buildContext(chatId: string): {
    chatId: string;
    title: string;
    messages: { role: ChatRole; text: string; audio?: { name: string } }[];
    messageCount: number;
    context: ChatContextData;
  } | null;
  clearSongs(chatId: string, messageId: string): boolean;
  addMix(data: {
    name: string;
    source: string;
    chatId?: string | null;
    audioUrl?: string | null;
    durationSec?: number | null;
  }): Mix;
  getMix(id: string): Mix | null;
  listMixes(): Mix[];
  /** Сохраняет настоящую длительность аудио микса (секунды). */
  setMixDuration(id: string, durationSec: number): boolean;
  /** Обновляет название микса (например, на название исходной песни). */
  setMixName(id: string, name: string): boolean;
  setMixSaved(id: string, saved: boolean): boolean;
}

export function createChatStore(adapter: StorageAdapter = createDefaultAdapter()): ChatStore {
  let state: AppState = createEmptyState();
  let initialized = false;
  let pendingSave: Promise<void> = Promise.resolve();
  const listeners = new Set<() => void>();

  function publish() {
    // Новый снимок верхнего уровня — useSyncExternalStore видит изменение.
    state = { ...state };
    listeners.forEach((listener) => listener());
  }

  function commit() {
    if (!state) return;
    const snapshot = deepClone(state);
    pendingSave = pendingSave
      .then(() => adapter.save(snapshot))
      .catch(() => {
        /* ошибка хранилища не останавливает работу */
      });
    publish();
  }

  function mutate(fn: (draft: AppState) => AppState) {
    state = fn(state);
    commit();
  }

  const store: ChatStore = {
    async init() {
      if (initialized) return;
      let loaded: unknown = null;
      try {
        loaded = await adapter.load();
      } catch {
        loaded = null;
      }
      state = validateState(loaded) || createEmptyState();
      if (!state.chats.length) state = createEmptyState();
      initialized = true;
      commit();
    },

    ready: () => initialized,

    getState: () => state,

    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },

    getActiveChatId() {
      return state.activeChatId || (state.chats.length ? state.chats[0].id : null);
    },

    getChat(id) {
      return state.chats.find((c) => c.id === id) || null;
    },

    createChat() {
      const chat = createEmptyChat();
      mutate((s) => ({ ...s, chats: [chat, ...s.chats], activeChatId: chat.id }));
      return chat;
    },

    selectChat(id) {
      if (!store.getChat(id)) return;
      mutate((s) => ({ ...s, activeChatId: id }));
    },

    renameChat(id, title) {
      if (typeof title !== 'string') return false;
      const cleanTitle = title.trim().slice(0, MAX_TITLE_LENGTH);
      if (!cleanTitle || !store.getChat(id)) return false;
      mutate((s) => ({
        ...s,
        chats: s.chats.map((c) => (c.id === id ? { ...c, title: cleanTitle } : c)),
      }));
      return true;
    },

    deleteChat(id) {
      const index = state.chats.findIndex((c) => c.id === id);
      if (index === -1) return false;

      const rest = state.chats.filter((c) => c.id !== id);
      let chats = rest;
      let activeChatId = state.activeChatId;

      if (activeChatId === id) {
        const nextIndex = Math.min(index, rest.length - 1);
        activeChatId = rest.length ? rest[nextIndex].id : null;
      }
      if (!chats.length) {
        const newChat = createEmptyChat();
        chats = [newChat];
        activeChatId = newChat.id;
      }
      mutate((s) => ({ ...s, chats, activeChatId }));
      return true;
    },

    copyChat(id) {
      const original = store.getChat(id);
      if (!original) return null;
      const now = Date.now();
      const copiedChat: Chat = {
        id: generateId('chat'),
        title:
          original.title.length + 8 > MAX_TITLE_LENGTH
            ? original.title.slice(0, MAX_TITLE_LENGTH - 8).trimEnd() + ' (копия)'
            : original.title + ' (копия)',
        createdAt: now,
        updatedAt: original.updatedAt,
        messages: original.messages.map((message) => {
          // Содержимое сохраняется полностью: вложения, рекомендации, выбранные песни.
          // Новые id сообщений и глубокие копии полей — копия не связана с оригиналом.
          const copyMessage: ChatMessage = {
            id: generateId('msg'),
            role: message.role,
            text: message.text,
            at: message.at,
            mixId: message.mixId,
          };
          if (message.songs) copyMessage.songs = deepClone(message.songs);
          if (message.selectedSong) copyMessage.selectedSong = deepClone(message.selectedSong);
          if (message.audio) copyMessage.audio = deepClone(message.audio);
          return copyMessage;
        }),
        settings: deepClone(original.settings),
        context: deepClone(original.context),
      };
      const index = state.chats.indexOf(original);
      const chats = [...state.chats];
      chats.splice(index + 1, 0, copiedChat);
      mutate((s) => ({ ...s, chats }));
      return copiedChat;
    },

    addMessage(chatId, role, text, mixId = null, extra = null) {
      const chat = store.getChat(chatId);
      if (!chat || (role !== 'user' && role !== 'bot') || typeof text !== 'string' || !text.trim()) {
        return null;
      }

      const message: ChatMessage = {
        id: generateId('msg'),
        role,
        text: text.trim(),
        at: Date.now(),
        mixId: typeof mixId === 'string' ? mixId : null,
      };

      if (extra && extra.songs !== undefined && extra.songs !== null) {
        const songs = validateSongs(extra.songs);
        if (songs) message.songs = songs;
      }
      if (extra?.selectedSong) {
        const selectedSong = validateSong(extra.selectedSong);
        if (selectedSong) message.selectedSong = selectedSong;
      }
      if (extra?.audio) {
        const audio = validateAudio(extra.audio);
        if (audio) message.audio = audio;
      }

      const isFirstUserMessage =
        role === 'user' && chat.title === DEFAULT_TITLE && !chat.messages.some((m) => m.role === 'user');

      const updatedChat: Chat = {
        ...chat,
        messages: [...chat.messages, message],
        title: isFirstUserMessage ? generateChatTitle(message.text) : chat.title,
        updatedAt: Date.now(),
      };

      mutate((s) => {
        // Обновлённый чат поднимается наверх списка.
        const chats = s.chats.filter((c) => c.id !== chatId);
        const index = s.chats.indexOf(chat);
        chats.splice(Math.max(0, index), 0, updatedChat);
        return { ...s, chats };
      });

      return message;
    },

    updateChatContext(chatId, patch) {
      const chat = store.getChat(chatId);
      if (!chat) return false;
      mutate((s) => ({
        ...s,
        chats: s.chats.map((c) =>
          c.id === chatId ? { ...c, context: { ...c.context, ...patch } } : c,
        ),
      }));
      return true;
    },

    buildContext(chatId) {
      const chat = store.getChat(chatId);
      if (!chat) return null;
      const messages = chat.messages.map((message) => {
        const item: { role: ChatRole; text: string; audio?: { name: string } } = {
          role: message.role,
          text: message.text,
        };
        // ИИ видит факт вложения и имя файла (данные аудио не передаются)
        if (message.audio) item.audio = { name: message.audio.name };
        return item;
      });
      return {
        chatId: chat.id,
        title: chat.title,
        messages,
        messageCount: messages.length,
        context: deepClone(chat.context),
      };
    },

    clearSongs(chatId, messageId) {
      const chat = store.getChat(chatId);
      const message = chat?.messages.find((m) => m.id === messageId);
      if (!chat || !message || !message.songs) return false;
      mutate((s) => ({
        ...s,
        chats: s.chats.map((c) =>
          c.id === chatId
            ? {
                ...c,
                messages: c.messages.map((m) => {
                  if (m.id !== messageId) return m;
                  const { songs: _songs, ...rest } = m;
                  return rest;
                }),
              }
            : c,
        ),
      }));
      return true;
    },

    addMix(data) {
      const mix: Mix = {
        id: generateId('mix'),
        name: typeof data?.name === 'string' ? data.name : '',
        source: typeof data?.source === 'string' ? data.source : '',
        chatId: typeof data?.chatId === 'string' ? data.chatId : null,
        saved: false,
        createdAt: Date.now(),
        audioUrl: typeof data?.audioUrl === 'string' && data.audioUrl ? data.audioUrl : null,
        durationSec:
          typeof data?.durationSec === 'number' && Number.isFinite(data.durationSec)
            ? data.durationSec
            : null,
      };
      mutate((s) => ({ ...s, mixes: [...s.mixes, mix] }));
      return mix;
    },

    getMix(id) {
      return state.mixes.find((m) => m.id === id) || null;
    },

    listMixes: () => state.mixes,

    setMixDuration(id, durationSec) {
      const mix = store.getMix(id);
      if (!mix || !Number.isFinite(durationSec) || durationSec <= 0) return false;
      // Уже сохранена та же длительность (в пределах долей секунды) — не пишем зря.
      if (
        typeof mix.durationSec === 'number' &&
        Math.abs(mix.durationSec - durationSec) < 0.05
      ) {
        return true;
      }
      mutate((s) => ({
        ...s,
        mixes: s.mixes.map((m) => (m.id === id ? { ...m, durationSec } : m)),
      }));
      return true;
    },

    setMixName(id, name) {
      const mix = store.getMix(id);
      const trimmed = typeof name === 'string' ? name.trim() : '';
      if (!mix || !trimmed || mix.name === trimmed) return false;
      mutate((s) => ({
        ...s,
        mixes: s.mixes.map((m) => (m.id === id ? { ...m, name: trimmed } : m)),
      }));
      return true;
    },

    setMixSaved(id, saved) {
      const mix = store.getMix(id);
      if (!mix || typeof saved !== 'boolean' || mix.saved === saved) return mix ? true : false;
      mutate((s) => ({
        ...s,
        mixes: s.mixes.map((m) => (m.id === id ? { ...m, saved } : m)),
      }));
      return true;
    },
  };

  return store;
}

/** Единственный экземпляр стора на приложение. */
export const chatStore = createChatStore();
