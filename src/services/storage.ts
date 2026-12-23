/** Адаптер хранилища: localStorage с автоматическим переходом в память при ошибках. */

import type { AppState } from '../types';

export const STORAGE_KEY = 'mixdj.chats.v1';

export interface StorageAdapter {
  load(): Promise<unknown | null>;
  save(data: AppState): Promise<void>;
}

export function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** localStorage → при ошибке чтения/записи (приватный режим, квота) — память. */
export function createDefaultAdapter(): StorageAdapter {
  let memoryData: AppState | null = null;
  let memoryMode = false;

  return {
    async load() {
      if (memoryMode) return memoryData ? deepClone(memoryData) : null;
      try {
        const raw = window.localStorage.getItem(STORAGE_KEY);
        if (!raw) return null;
        return JSON.parse(raw) as unknown;
      } catch {
        memoryMode = true;
        return memoryData ? deepClone(memoryData) : null;
      }
    },

    async save(data: AppState) {
      const snapshot = deepClone(data);
      if (memoryMode) {
        memoryData = snapshot;
        return;
      }
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
      } catch {
        memoryMode = true;
        memoryData = snapshot;
      }
    },
  };
}
