/**
 * Диалог с ИИ-диджеем: отправка сообщений, выбор песни из рекомендаций
 * и асинхронный сценарий ответа (thinking → mixing → результат).
 * Вложения (скрепка) живут здесь же: Composer показывает чип,
 * sendPrompt забирает файл к отправке.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { chatStore, useChatState } from '../hooks/useChatStore';
import { aiUrl } from '../services/config';
import { askBackend, composeReply, prepareAudioFile, resolveSongs } from '../services/dj';
import { rememberAudioUrl, releaseMessageAudio } from '../services/audioPlayer';
import type { Song } from '../types';
import { songLabel } from '../utils/format';
import { usePlayerCore } from './PlayerContext';
import { useUI } from './UIContext';

/** Черновик чата: текст композера и прикреплённый файл. */
export interface ChatDraft {
  text: string;
  file: File | null;
}

const EMPTY_DRAFT: ChatDraft = { text: '', file: null };

interface ChatFlowValue {
  /**
   * Отправка черновика указанного чата.
   * Возвращает true, если сообщение принято (добавлено в чат и запущен диджей);
   * false — чат занят или черновик пуст: черновик сохраняется.
   * chatId фиксируется в момент вызова: переключение чата во время подготовки
   * аудио не меняет получателя, и черновик нового чата остаётся на месте.
   */
  sendPrompt(chatId: string): Promise<boolean>;
  /** Выбор песни из предложенного списка. */
  pickSong(song: Song): void;
  /** Черновик указанного чата (текст + вложение). */
  draft(chatId: string): ChatDraft;
  setDraftText(chatId: string, text: string): void;
  setDraftFile(chatId: string, file: File | null): void;
  /**
   * Удаление чата с полной очисткой: отменяет отложенный ответ диджея,
   * останавливает воспроизведение его вложений и освобождает их ссылки.
   */
  deleteChat(chatId: string): void;
}

const ChatFlowContext = createContext<ChatFlowValue | null>(null);

export function useChatFlow(): ChatFlowValue {
  const ctx = useContext(ChatFlowContext);
  if (!ctx) throw new Error('useChatFlow должен вызываться внутри ChatFlowProvider');
  return ctx;
}

const GREETING_STEP_DELAY = 900;
const REPLY_STEP_DELAY = 1900;

export function ChatFlowProvider({ children }: { children: ReactNode }) {
  const ui = useUI();
  const player = usePlayerCore();
  // Черновики по chatId: у каждого чата свой текст и своё вложение.
  const [drafts, setDrafts] = useState<Record<string, ChatDraft>>({});
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;

  // Подписка на стор: черновики удалённых чатов подчищаются.
  const storeState = useChatState();
  useEffect(() => {
    const ids = new Set(storeState.chats.map((c) => c.id));
    setDrafts((prev) => {
      const gone = Object.keys(prev).filter((id) => !ids.has(id));
      if (!gone.length) return prev;
      const next = { ...prev };
      for (const id of gone) delete next[id];
      return next;
    });
  }, [storeState.chats]);

  const draft = useCallback((chatId: string) => drafts[chatId] ?? EMPTY_DRAFT, [drafts]);

  const setDraftText = useCallback((chatId: string, text: string) => {
    setDrafts((prev) => ({
      ...prev,
      [chatId]: { ...EMPTY_DRAFT, ...prev[chatId], text },
    }));
  }, []);

  const setDraftFile = useCallback((chatId: string, file: File | null) => {
    setDrafts((prev) => ({
      ...prev,
      [chatId]: { ...EMPTY_DRAFT, ...prev[chatId], file },
    }));
  }, []);

  // Таймеры сценария очищаются при размонтировании — без утечек.
  const timers = useRef<number[]>([]);
  useEffect(() => {
    const list = timers.current;
    return () => list.forEach((t) => window.clearTimeout(t));
  }, []);

  const askDJ = useCallback(
    (chatId: string) => {
      const ctx = chatStore.buildContext(chatId); // история ТОЛЬКО этого чата
      if (!ctx) return;
      // Чат могли удалить, пока ответ готовится: отложенные шаги отменяются.
      const chatAlive = () => !!chatStore.getChat(chatId);
      const userCount = ctx.messages.filter((m) => m.role === 'user').length;

      ui.setStage(chatId, 'thinking');
      chatStore.addMessage(
        chatId,
        'bot',
        userCount <= 1
          ? 'Принято! Подбираю звучание под вашу идею...'
          : 'Принято! Помню нашу переписку в этом чате — делаю следующий вариант...',
      );

      timers.current.push(
        window.setTimeout(() => {
          if (!chatAlive()) {
            ui.setStage(chatId, null);
            return;
          }
          ui.setStage(chatId, 'mixing');

          timers.current.push(
            window.setTimeout(() => {
              // Если подключён бэкенд — ему уходит тот же изолированный ctx;
              // при ошибке отвечает встроенная логика.
              Promise.resolve(aiUrl ? askBackend(ctx).catch(() => null) : null).then(async (remote) => {
                if (!chatAlive()) {
                  // Удаление чата отменяет отложенный ответ: никаких миксов и
                  // переключений общего плеера.
                  ui.setStage(chatId, null);
                  return;
                }
                const local = composeReply(ctx);
                const okRemote = !!remote && typeof remote.text === 'string' && !!remote.text.trim();

                const lastUser = [...ctx.messages].filter((m) => m.role === 'user').slice(-1)[0];
                const songs = await resolveSongs(
                  okRemote ? (remote as NonNullable<typeof remote>) : local,
                  okRemote,
                  lastUser ? lastUser.text : '',
                );

                const offer = !okRemote && local.offerSongs && songs.length > 0;
                const reply = okRemote ? (remote as NonNullable<typeof remote>) : local;
                const mix = offer
                  ? null
                  : chatStore.addMix({ name: reply.mixName, source: reply.source, chatId });

                chatStore.addMessage(chatId, 'bot', reply.text, mix ? mix.id : null, {
                  songs: songs.length ? songs : null,
                });
                if (mix) chatStore.updateChatContext(chatId, { lastMixId: mix.id, requests: userCount });
                ui.setStage(chatId, null);

                // Плеер общий: если пользователь ушёл в другой чат и там уже
                // что-то выбрано — не перебиваем.
                if (mix && (chatId === chatStore.getActiveChatId() || player.mixIndex < 0)) {
                  player.showMixById(mix.id);
                }
              });
            }, REPLY_STEP_DELAY),
          );
        }, GREETING_STEP_DELAY),
      );
    },
    [player, ui],
  );

  const sendPrompt = useCallback(
    async (chatId: string): Promise<boolean> => {
      const draftValue = { ...EMPTY_DRAFT, ...draftsRef.current[chatId] };
      if (!chatId || ui.pending[chatId]) return false;
      const cleaned = draftValue.text.trim();
      const file = draftValue.file;
      if (!cleaned && !file) return false;

      let prepared = null;
      if (file) prepared = await prepareAudioFile(file);
      const audio = prepared
        ? { name: prepared.name, size: prepared.size, mime: prepared.mime, dur: prepared.dur, data: prepared.data }
        : null;

      const msg = chatStore.addMessage(
        chatId, // chatId зафиксирован на момент отправки: переключение чата не меняет получателя
        'user',
        cleaned || (prepared ? 'Аудио: ' + prepared.name : ''),
        null,
        audio ? { audio } : null,
      );
      // Большие файлы играют только в этой сессии (ObjectURL).
      if (prepared && msg && prepared.url) rememberAudioUrl(msg.id, prepared.url);

      // Черновик очищается у ИСХОДНОГО чата, черновик нового чата не трогается.
      setDrafts((prev) => {
        if (!(chatId in prev)) return prev;
        const { [chatId]: _removed, ...rest } = prev;
        return rest;
      });
      askDJ(chatId);
      return true;
    },
    [askDJ, ui],
  );

  const pickSong = useCallback(
    (song: Song) => {
      const chatId = chatStore.getActiveChatId();
      const chat = chatStore.getChat(chatId);
      if (!chatId || !chat || ui.pending[chatId]) return;

      // Находим сообщение бота со списком и убираем список навсегда.
      const owner = chat.messages.find((m) => m.songs?.some((s) => s.id === song.id));
      if (owner) chatStore.clearSongs(chatId, owner.id);

      // Выбор = сообщение пользователя в ЭТОМ чате (переживает перезагрузку
      // и попадает в контекст ИИ).
      chatStore.addMessage(chatId, 'user', 'Выбрал(а) песню: ' + songLabel(song), null, {
        selectedSong: song,
      });
      chatStore.updateChatContext(chatId, {
        pickedSongs: (chat.context.pickedSongs || []).concat([song]),
      });
      ui.notify('Выбрано: ' + songLabel(song));
      askDJ(chatId);
    },
    [askDJ, ui],
  );

  const deleteChat = useCallback(
    (chatId: string) => {
      const chat = chatStore.getChat(chatId);
      if (!chat) return;
      const messageIds = chat.messages.map((m) => m.id);
      chatStore.deleteChat(chatId);
      // Остановить играющее вложение чата и освободить его ссылки.
      releaseMessageAudio(messageIds);
      ui.setStage(chatId, null); // отложенный ответ отменяется гардом в askDJ
    },
    [ui],
  );

  const value = useMemo<ChatFlowValue>(
    () => ({ sendPrompt, pickSong, draft, setDraftText, setDraftFile, deleteChat }),
    [sendPrompt, pickSong, draft, setDraftText, setDraftFile, deleteChat],
  );

  return <ChatFlowContext.Provider value={value}>{children}</ChatFlowContext.Provider>;
}
