/**
 * Подписка на стор чатов через useSyncExternalStore.
 * Стор — единственный источник истины; компоненты перерисовываются
 * только когда стор публикует новый снимок.
 */

import { useSyncExternalStore } from 'react';
import { chatStore } from '../services/chatStore';
import type { AppState } from '../types';

export function useChatState(): AppState {
  return useSyncExternalStore(
    (listener) => chatStore.subscribe(listener),
    () => chatStore.getState(),
  );
}

/** Действия стора стабильны (модульный синглтон) — импортируйте напрямую. */
export { chatStore };
