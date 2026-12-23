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
import { chatStore } from '../hooks/useChatStore';
import { aiUrl } from '../services/config';
import { askBackend, composeReply, prepareAudioFile, resolveSongs } from '../services/dj';
import { rememberAudioUrl } from '../services/audioPlayer';
import type { Song } from '../types';
import { songLabel } from '../utils/format';
import { usePlayerCore } from './PlayerContext';
import { useUI } from './UIContext';

interface ChatFlowValue {
  /**
   * Отправка сообщения из композера.
   * Возвращает true, если сообщение принято (добавлено в чат и запущен диджей);
   * false — чат занят или сообщение пустое: черновик в композере сохраняется.
   */
  sendPrompt(text: string): Promise<boolean>;
  /** Выбор песни из предложенного списка. */
  pickSong(song: Song): void;
  /** Выбранный, но ещё не отправленный аудиофайл. */
  attachedFile: File | null;
  setAttachedFile(file: File | null): void;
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
  const [attachedFile, setAttachedFile] = useState<File | null>(null);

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
          ui.setStage(chatId, 'mixing');

          timers.current.push(
            window.setTimeout(() => {
              // Если подключён бэкенд — ему уходит тот же изолированный ctx;
              // при ошибке отвечает встроенная логика.
              Promise.resolve(aiUrl ? askBackend(ctx).catch(() => null) : null).then(async (remote) => {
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
    async (text: string): Promise<boolean> => {
      const cleaned = (text || '').trim();
      const chatId = chatStore.getActiveChatId();
      const file = attachedFile;

      if (!chatId || ui.pending[chatId]) return false; // диджей занят — черновик сохраняется
      if (!cleaned && !file) return false;

      let prepared = null;
      if (file) prepared = await prepareAudioFile(file);
      const audio = prepared
        ? { name: prepared.name, size: prepared.size, mime: prepared.mime, dur: prepared.dur, data: prepared.data }
        : null;

      const msg = chatStore.addMessage(
        chatId,
        'user',
        cleaned || (prepared ? 'Аудио: ' + prepared.name : ''),
        null,
        audio ? { audio } : null,
      );
      // Большие файлы играют только в этой сессии (ObjectURL).
      if (prepared && msg && prepared.url) rememberAudioUrl(msg.id, prepared.url);

      setAttachedFile(null);
      askDJ(chatId);
      return true;
    },
    [askDJ, attachedFile, ui],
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

  const value = useMemo<ChatFlowValue>(
    () => ({ sendPrompt, pickSong, attachedFile, setAttachedFile }),
    [sendPrompt, pickSong, attachedFile],
  );

  return <ChatFlowContext.Provider value={value}>{children}</ChatFlowContext.Provider>;
}
