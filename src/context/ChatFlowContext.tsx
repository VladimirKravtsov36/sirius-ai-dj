/**
 * Диалог с ИИ-диджеем: отправка сообщений, выбор песни из рекомендаций
 * и асинхронный сценарий ответа (thinking → mixing → результат).
 *
 * Черновики (текст + вложение) хранятся по chatId: у каждого чата свой,
 * переключение чатов не переносит их между диалогами. Поле и вложение
 * очищаются только после принятия сообщения.
 *
 * Два режима. Демо (без VITE_API_URL): встроенная логика диджея.
 * RAVIX (задан VITE_API_URL): POST /turns, опрос чата, пока идёт генерация,
 * готовые версии попадают в плеер как реальные аудиофайлы (/audio/{id}).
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
import { aiUrl, apiUrl } from '../services/config';
import { askBackend, composeReply, prepareAudioFile, resolveSongs } from '../services/dj';
import * as ravix from '../services/ravix';
import { isRavixMode } from '../services/ravix';
import type { RavixChatView, RavixEvent } from '../services/ravix';
import { rememberAudioUrl, releaseMessageAudio } from '../services/audioPlayer';
import type { MixAction, Song } from '../types';
import { songLabel } from '../utils/format';
import { usePlayerCore } from './PlayerContext';
import { useUI } from './UIContext';

/** Черновик чата: текст композера и прикреплённый файл. */
export interface ChatDraft {
  text: string;
  files: File[];
}

const EMPTY_DRAFT: ChatDraft = { text: '', files: [] };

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
  mixAction(chatId: string, action: MixAction, label: string): void;
  startMix(chatId: string, mixId: string): void;
  /** Черновик указанного чата (текст + вложение). */
  draft(chatId: string): ChatDraft;
  setDraftText(chatId: string, text: string): void;
  setDraftFiles(chatId: string, files: File[]): void;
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
const POLL_INTERVAL_MS = 1500;
const POLL_MAX_MS = 15 * 60 * 1000; // ACE-Step держит задачу до 10 минут + запас

/** Вход на сервере: живая сессия → запрос пароля у пользователя. */
async function ensureAuth(): Promise<boolean> {
  if (await ravix.authenticated()) return true;
  const entered = window.prompt('Введите пароль сервера RAVIX:');
  if (!entered) return false;
  try {
    await ravix.login(entered);
  } catch (error) {
    if (error instanceof ravix.RavixUnauthorized) {
      throw new Error('Неверный пароль сервера — отправьте сообщение ещё раз и введите правильный.');
    }
    throw error;
  }
  return true;
}

/** Скольких событий чата мы уже отобразили (ключ в context чата). */
function seenCount(chatId: string): number {
  const chat = chatStore.getChat(chatId);
  const value = chat?.context?.ravixSeen;
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

/**
 * Название песни для микса версии: из события cover (сервер кладёт туда
 * название исходного трека), иначе — последняя выбранная в чате песня.
 */
function coverMixName(chatId: string, event: RavixEvent): string {
  const title = typeof event.title === 'string' ? event.title.trim() : '';
  if (title) return title;
  const chat = chatStore.getChat(chatId);
  const picked = chat?.context?.pickedSongs;
  if (Array.isArray(picked) && picked.length) {
    const last = picked[picked.length - 1];
    if (last && typeof last.title === 'string' && last.title.trim()) return last.title.trim();
  }
  for (let i = (chat?.messages.length || 0) - 1; i >= 0; i--) {
    const selected = chat?.messages[i]?.selectedSong;
    if (selected?.title && selected.title.trim()) return selected.title.trim();
  }
  return 'Новая версия';
}

/** Превращает новые события ravix в сообщения/миксы; true — генерация ещё идёт. */
function applyEvents(
  chatId: string,
  view: RavixChatView,
  player: ReturnType<typeof usePlayerCore>,
): boolean {
  const events = Array.isArray(view.events) ? view.events : [];
  const seen = seenCount(chatId);
  const chat = chatStore.getChat(chatId);
  if (!chat) return false;
  const applied = new Set<string>(
    Array.isArray(chat.context?.ravixCoverDone) ? chat.context.ravixCoverDone as string[] : [],
  );
  for (const [index, event] of events.entries()) {
    if (event.type === 'assistant' && event.text && index >= seen) {
      const previous = chatStore.getChat(chatId)?.messages;
      const lastMessage = previous?.[previous.length - 1];
      if (lastMessage?.songs?.[0]?.choiceNumber) chatStore.clearSongs(chatId, lastMessage.id);
      // Статус показывается только во время работы, в том числе для старых чатов.
      if (/^(Создаю новую версию|Готовлю новую версию)/.test(event.text) && events[index + 1]?.type === 'cover') continue;
      const songs = event.choices?.map(({ number, ...song }) => ({
        ...song, id: "choice:" + index + ":" + number, choiceNumber: number,
      }));
      chatStore.addMessage(chatId, 'bot', event.text, null, { songs });
    }
    if (event.type !== 'cover') continue;
    const signature = [event.job_id || '', event.ts || 0, event.status || ''].join('|');
    const fresh = !applied.has(signature);
    applied.add(signature);
    if (event.status === 'done' && event.result_audio_id) {
      const audioUrl = ravix.audioUrl(event.result_audio_id);
      const existing = chatStore.listMixes().find(m => m.audioUrl === audioUrl && m.chatId === chatId);
      const mix = existing ?? chatStore.addMix({
        name: coverMixName(chatId, event),
        source: event.source || 'RAVIX · ACE-Step',
        chatId,
        audioUrl,
        durationSec: event.durationSec ?? null,
      });
      if (event.title && mix.name !== event.title) chatStore.setMixName(mix.id, event.title);
      // Восстанавливаем карточки и для версий, которые раньше попадали только в плеер.
      if (!chatStore.getChat(chatId)?.messages.some(m => m.mixId === mix.id)) {
        chatStore.addMessage(chatId, 'bot', 'Трек готов', mix.id);
      }
      if (!existing && chatId === chatStore.getActiveChatId() && !player.playing) {
        player.showMixById(mix.id, true);
      }
    } else if (fresh && (event.status === 'lyrics_failed' || event.status === 'needs_input' || event.status === 'failed') && event.text) {
      chatStore.addMessage(chatId, 'bot', event.text);
    }
  }

  chatStore.updateChatContext(chatId, { mixDraft: view.mix_draft ?? null, ravixSeen: events.length, ravixCoverDone: [...applied] });
  return view.active_job?.status === 'running';
}

export function ChatFlowProvider({ children }: { children: ReactNode }) {
  const ui = useUI();
  const player = usePlayerCore();

  // Черновики по chatId: у каждого чата свой текст и своё вложение.
  const [drafts, setDrafts] = useState<Record<string, ChatDraft>>({});
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;

  // Таймеры сценария очищаются при размонтировании — без утечек.
  const timers = useRef<number[]>([]);
  useEffect(() => {
    const list = timers.current;
    return () => list.forEach((t) => window.clearTimeout(t));
  }, []);

  // Опрос активен для каждого чата не более одного цикла одновременно.
  const polling = useRef<Set<string>>(new Set());
  const storeState = useChatState();
  const activeChatId = storeState.activeChatId;
  const playerRef = useRef(player);
  playerRef.current = player;
  const [ravixReady, setRavixReady] = useState(false);
  useEffect(() => {
    let cancelled = false;
    void isRavixMode().then((ok) => {
      if (!cancelled) setRavixReady(ok);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // Черновики удалённых чатов подчищаются.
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

  // При 401 — вход и один повтор того же запроса.
  const call = useCallback(async <T,>(fn: () => Promise<T>): Promise<T> => {
    try {
      return await fn();
    } catch (error) {
      if (!(error instanceof ravix.RavixUnauthorized) || !(await ensureAuth())) throw error;
      return await fn();
    }
  }, []);

  /** 404 — чат принадлежит другой сессии: отвязать и предложить новый. */
  const handleUnbound = useCallback((chatId: string) => {
    chatStore.updateChatContext(chatId, { ravixChatId: null, mixDraft: null, ravixSeen: 0, ravixCoverDone: [] });
    chatStore.addMessage(
      chatId,
      'bot',
      'Сессия на сервере сменилась — старый чат там недоступен. Отправьте сообщение ещё раз, я начну новый.',
    );
  }, []);

  /** Опрос, пока задача на GPU не завершится (ход или восстановление). */
  const pollRavix = useCallback(
    async (chatId: string, rid: string) => {
      if (polling.current.has(chatId)) return;
      polling.current.add(chatId);
      try {
        const deadline = Date.now() + POLL_MAX_MS;
        while (Date.now() < deadline) {
          await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
          const fresh = await call(() => ravix.getChat(rid));
          if (!applyEvents(chatId, fresh, playerRef.current)) return;
        }
        chatStore.addMessage(
          chatId,
          'bot',
          'Генерация идёт дольше 15 минут. Загляните в этот чат позже — версия появится здесь.',
        );
      } finally {
        polling.current.delete(chatId);
      }
    },
    [call],
  );

  /** Восстановление открытого чата: снимок сервера, готовые версии и опрос. */
  const refreshRavix = useCallback(
    async (chatId: string) => {
      const chat = chatStore.getChat(chatId);
      const rid = typeof chat?.context?.ravixChatId === 'string' ? chat.context.ravixChatId : null;
      if (!rid || polling.current.has(chatId)) return;
      try {
        const view = await call(() => ravix.getChat(rid));
        if (applyEvents(chatId, view, playerRef.current) && view.active_job) {
          ui.setStage(chatId, 'rendering');
          try {
            await pollRavix(chatId, rid);
          } finally {
            ui.setStage(chatId, null);
          }
        }
      } catch (error) {
        if (error instanceof ravix.RavixApiError && error.status === 404) handleUnbound(chatId);
      }
    },
    [call, handleUnbound, pollRavix, ui.setStage],
  );

  // Открытие чата и возврат на вкладку: догоняем состояние сервера.
  useEffect(() => {
    if (ravixReady && activeChatId) void refreshRavix(activeChatId);
  }, [activeChatId, ravixReady, refreshRavix]);

  const draft = useCallback((chatId: string) => drafts[chatId] ?? EMPTY_DRAFT, [drafts]);

  const setDraftText = useCallback((chatId: string, text: string) => {
    setDrafts((prev) => ({
      ...prev,
      [chatId]: { ...(prev[chatId] ?? EMPTY_DRAFT), text },
    }));
  }, []);

  const setDraftFiles = useCallback((chatId: string, files: File[]) => {
    if (files.length > 2 || files.some(file => !file.size || file.size > 40 * 1024 * 1024)) {
      ui.notify('Можно добавить две записи по 40 МБ. Уберите лишний файл или выберите запись поменьше.');
      return;
    }
    setDrafts((prev) => ({
      ...prev,
      [chatId]: { ...(prev[chatId] ?? EMPTY_DRAFT), files },
    }));
  }, [ui]);

  /** Демо: встроенная логика диджея без сервера (исходный сценарий). */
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

  /** RAVIX: ход через сервер и опрос, пока задача на GPU не завершится. */
  const askRavix = useCallback(
    async (chatId: string, text: string, playerVersion?: number, files?: File[], action?: MixAction) => {
      const confirm = action?.kind === 'confirm' || /^(свести|сведи|соедини)$/i.test(text.trim()) &&
        chatStore.getChat(chatId)?.context?.mixDraft?.slot === null;
      ui.setStage(chatId, files ? 'uploading' : confirm ? 'crossfading' : 'thinking');
      try {
        const chat = chatStore.getChat(chatId);
        let rid = typeof chat?.context?.ravixChatId === 'string' ? chat.context.ravixChatId : null;
        if (!rid) {
          rid = (await call(() => ravix.createChat())).id;
          chatStore.updateChatContext(chatId, { ravixChatId: rid });
        }
        const view = await call(() => files
          ? ravix.sendAudio(rid, files, text)
          : ravix.sendTurn(rid, text, playerVersion, action));
        if (files) {
          chatStore.addMessage(chatId, 'user', [text, files.map(f => f.name).join(' → ')].filter(Boolean).join('\n'));
          setDrafts(prev => {
            if (prev[chatId]?.files !== files) return prev;
            const next = { ...prev };
            delete next[chatId];
            return next;
          });
        }
        const running = applyEvents(chatId, view, playerRef.current);
        if (running) {
          ui.setStage(chatId, 'rendering');
          await pollRavix(chatId, rid);
        }
      } catch (error) {
        if (error instanceof ravix.RavixApiError && error.status === 409 && action) {
          const chat = chatStore.getChat(chatId);
          const id = chat?.context?.ravixChatId;
          if (typeof id === 'string') {
            const updated = await call(() => ravix.getChat(id)).catch(() => null);
            if (updated) applyEvents(chatId, updated, playerRef.current);
          }
          ui.notify('Карточка изменилась. Проверьте порядок треков.');
        } else if (error instanceof ravix.RavixApiError && error.status === 404) {
          handleUnbound(chatId);
        } else {
          const message =
            error instanceof ravix.RavixUnauthorized
              ? 'Нужен вход: обновите страницу и введите пароль сервера.'
              : error instanceof Error
                ? error.message
                : 'Сервер не ответил.';
          chatStore.addMessage(chatId, 'bot', message);
        }
      } finally {
        ui.setStage(chatId, null);
      }
    },
    [call, handleUnbound, pollRavix, ui],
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

  const sendPrompt = useCallback(
    async (chatId: string): Promise<boolean> => {
      const draftValue = { ...EMPTY_DRAFT, ...draftsRef.current[chatId] };
      if (!chatId || ui.pending[chatId]) return false;
      const cleaned = draftValue.text.trim();
      const last = chatStore.getChat(chatId)?.messages.slice(-1)[0];
      if (last?.songs?.[0]?.choiceNumber) chatStore.clearSongs(chatId, last.id);
      const files = draftValue.files;
      const file = files[0];
      if (files.length) {
        if (apiUrl || (await isRavixMode())) {
          await askRavix(chatId, cleaned, undefined, files);
          return true;
        }
        if (files.length > 1) {
          ui.notify('Для сведения двух файлов нужен запущенный сервер RAVIX.');
          return false;
        }
      }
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

      // RAVIX: явный VITE_API_URL или авто-детект (SPA отдан самим сервером).
      if (apiUrl || (await isRavixMode())) {
        // player_version (блок 01 доски): правка версии, выбранной в плеере.
        const current = player.currentMix;
        let playerVersion: number | undefined;
        if (current?.audioUrl && current.chatId === chatId) {
          const versions = chatStore.listMixes().filter((m) => m.chatId === chatId && m.audioUrl);
          const index = versions.findIndex((m) => m.id === current.id);
          if (index >= 0) playerVersion = index + 1;
        }
        void askRavix(chatId, cleaned || (prepared ? 'Аудио: ' + prepared.name : ''), playerVersion);
        return true;
      }
      askDJ(chatId);
      return true;
    },
    [askDJ, askRavix, player, ui],
  );

  const pickSong = useCallback(
    (song: Song) => {
      const chatId = chatStore.getActiveChatId();
      const chat = chatStore.getChat(chatId);
      if (!chatId || !chat || ui.pending[chatId]) return;

      // Находим сообщение бота со списком и убираем список навсегда.
      const owner = chat.messages.find((m) => m.songs?.some((s) => s.id === song.id));
      if (typeof song.choiceNumber === 'number') {
        if (!owner || chat.messages[chat.messages.length - 1]?.id !== owner.id) return;
        chatStore.clearSongs(chatId, owner.id);
        const text = songLabel(song);
        chatStore.addMessage(chatId, 'user', text, null, { selectedSong: song });
        const current = player.currentMix;
        const versions = chatStore.listMixes().filter(m => m.chatId === chatId && m.audioUrl);
        const version = versions.findIndex(m => m.id === current?.id) + 1;
        void askRavix(chatId, String(song.choiceNumber), version || undefined);
        return;
      }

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

      if (apiUrl || ravixReady) {
        // RAVIX: выбор из списка демо-рекомендаций шлём текстом — агент сам
        // найдёт запись в Яндекс Музыке и спросит недостающие роли.
        void askRavix(chatId, `Возьми «${songLabel(song)}» — сделай из неё кавер.`);
        return;
      }
      askDJ(chatId);
    },
    [askDJ, askRavix, player, ravixReady, ui],
  );

  const mixAction = useCallback((chatId: string, action: MixAction, label: string) => {
    if (ui.pending[chatId] || chatStore.getChat(chatId)?.context?.mixDraft?.token !== action.token) return;
    chatStore.addMessage(chatId, 'user', label);
    void askRavix(chatId, label, undefined, undefined, action);
  }, [askRavix, ui]);

  const startMix = useCallback((chatId: string, mixId: string) => {
    if (ui.pending[chatId] || chatStore.getActiveChatId() !== chatId) return;
    const versions = chatStore.listMixes().filter(m => m.chatId === chatId && m.audioUrl);
    const index = versions.findIndex(m => m.id === mixId);
    if (index < 0) return;
    chatStore.addMessage(chatId, 'user', 'Свести с другим треком: ' + versions[index].name);
    void askRavix(chatId, 'Сведи этот трек', index + 1);
  }, [askRavix, ui]);

  const value = useMemo<ChatFlowValue>(
    () => ({ sendPrompt, pickSong, mixAction, startMix, draft, setDraftText, setDraftFiles, deleteChat }),
    [sendPrompt, pickSong, mixAction, startMix, draft, setDraftText, setDraftFiles, deleteChat],
  );

  return <ChatFlowContext.Provider value={value}>{children}</ChatFlowContext.Provider>;
}
