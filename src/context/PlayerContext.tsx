/**
 * Плеер: одно состояние на всё приложение.
 *
 * Состояние воспроизведения живёт в контексте, а не в DOM-узле плеера,
 * поэтому плеер можно отрисовать в студии или в коллекции (см. PlayerMount)
 * без потери позиции и звука. Таймер раз в секунду запускается только
 * во время воспроизведения и всегда очищается (useEffect cleanup).
 *
 * Playhead (текущая секунда) вынесен в отдельный контекст: позиция обновляется
 * каждую секунду, и только полоса перемотки подписана на него, остальные
 * потребители перерисовываются лишь при смене трека или статуса.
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
import { MIX_DURATION } from '../services/dj';
import { downloadMix } from '../services/download';
import { mediaUrl } from '../services/ravix';
import type { Mix } from '../types';
import { useUI } from './UIContext';

interface PlayerCoreValue {
  mixIndex: number;
  currentMix: Mix | null;
  playing: boolean;
  volume: number;
  mixesCount: number;
  /** Длительность текущего микса в секундах: реальное аудио или демо-константа. */
  duration: number;
  showQueuedMix(index: number, silent?: boolean): void;
  showMixById(id: string, silent?: boolean): boolean;
  togglePlay(): void;
  togglePlayMix(mix: Mix): void;
  nextMix(): void;
  prevMix(): void;
  seek(value: number): void;
  setVolume(value: number): void;
  toggleSave(): void;
  downloadCurrent(): void;
  downloadMix(mix: Mix): void;
  /** Запуск микса из чипа в переписке. */
  playMixFromChat(mix: Mix): void;
}

const PlayerCoreContext = createContext<PlayerCoreValue | null>(null);
const PlayheadContext = createContext<number>(0);

export function usePlayerCore(): PlayerCoreValue {
  const ctx = useContext(PlayerCoreContext);
  if (!ctx) throw new Error('usePlayerCore должен вызываться внутри PlayerProvider');
  return ctx;
}

export function usePlayhead(): number {
  return useContext(PlayheadContext);
}

export function PlayerProvider({ children }: { children: ReactNode }) {
  const ui = useUI();
  const [mixIndex, setMixIndex] = useState(-1);
  const [playing, setPlaying] = useState(false);
  const [playhead, setPlayhead] = useState(0);
  const [volume, setVolumeState] = useState(70);
  // Длительность из метаданных загруженного аудиофайла (у демо-миксов — null).
  const [mediaDuration, setMediaDuration] = useState<number | null>(null);
  // Принудительный перезапуск того же аудио (повторный выбор текущего микса).
  const [restartNonce, setRestartNonce] = useState(0);

  const mixes = chatStore.listMixes();
  const currentMix = mixes[mixIndex] || null;
  // Микс с реальным аудио (RAVIX) играется элементом Audio, демо — таймером.
  const audioUrl = currentMix?.audioUrl || null;
  const storedDuration =
    typeof currentMix?.durationSec === 'number' &&
    Number.isFinite(currentMix.durationSec) &&
    currentMix.durationSec > 0
      ? currentMix.durationSec
      : null;
  // Настоящая длительность: метаданные аудио → сохранённое значение → демо-константа.
  const duration = audioUrl ? (mediaDuration ?? storedDuration ?? MIX_DURATION) : MIX_DURATION;
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const uiRef = useRef(ui);
  uiRef.current = ui;
  const volumeRef = useRef(volume);
  volumeRef.current = volume;

  const showQueuedMix = useCallback(
    (index: number, silent = false) => {
      const track = chatStore.listMixes()[index];
      if (!track) return;
      // Тот же аудиофайл уже выбран — не пересоздаём элемент (иначе пропадёт
      // загруженная длительность), а перезапускаем его с начала.
      const sameAudio = !!track.audioUrl && track.audioUrl === audioUrl;
      if (sameAudio) {
        if (audioRef.current) {
          audioRef.current.pause();
          audioRef.current.currentTime = 0;
        }
        setRestartNonce((n) => n + 1);
      } else if (audioRef.current) {
        // Смена микса: остановить прежнее аудио и начать с нуля.
        audioRef.current.pause();
        audioRef.current = null;
      }
      if (track.chatId && chatStore.getChat(track.chatId)?.context?.lastMixId !== track.id) {
        chatStore.updateChatContext(track.chatId, { lastMixId: track.id });
      }
      setMixIndex(index);
      setPlayhead(0);
      setPlaying(false);
      if (!sameAudio) setMediaDuration(null);
      if (!silent) ui.notify(`Микс ${index + 1} из ${chatStore.listMixes().length}`);
    },
    [ui, audioUrl],
  );

  const showMixById = useCallback(
    (id: string, silent = false) => {
      const i = chatStore.listMixes().findIndex((m) => m.id === id);
      if (i < 0) return false;
      showQueuedMix(i, silent);
      return true;
    },
    [showQueuedMix],
  );

  // Инициализация стора и восстановление последнего микса при загрузке
  // (миксы переживают перезагрузку и не привязаны к чату).
  const { activeChatId } = useChatState();
  const restoreRef = useRef(showQueuedMix);
  restoreRef.current = showQueuedMix;
  useEffect(() => {
    if (!activeChatId) return;
    const lastId = chatStore.getChat(activeChatId)?.context?.lastMixId;
    const list = chatStore.listMixes();
    let index = list.findIndex(m => m.chatId === activeChatId && m.id === lastId);
    if (index < 0) index = list.map(m => m.chatId).lastIndexOf(activeChatId);
    if (index >= 0) restoreRef.current(index, true);
    else {
      audioRef.current?.pause();
      setPlaying(false);
      setMixIndex(-1);
      setPlayhead(0);
      setMediaDuration(null);
    }
  }, [activeChatId]);

  // Таймер демо-воспроизведения: активен только когда playing и нет аудио.
  useEffect(() => {
    if (!playing || audioUrl) return;
    const timer = window.setInterval(() => {
      setPlayhead((prev) => {
        const next = Math.min(duration, prev + 1);
        if (next >= duration) setPlaying(false);
        return next;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [playing, audioUrl, duration]);

  // Реальное аудио: элемент создаётся сразу при выборе микса (preload="metadata"),
  // чтобы плеер знал настоящую длительность ещё до нажатия «▶». События элемента
  // двигают playhead и сохраняют длительность в стор (переживает перезагрузку).
  useEffect(() => {
    if (!audioUrl) return;
    const mixId = currentMix?.id ?? null;
    const el = new Audio();
    el.preload = 'metadata';
    el.volume = volumeRef.current / 100;
    audioRef.current = el;

    const applyDuration = () => {
      const d = el.duration;
      if (!Number.isFinite(d) || d <= 0) return;
      setMediaDuration(d);
      if (mixId) chatStore.setMixDuration(mixId, d);
    };
    const onTimeUpdate = () => {
      if (audioRef.current === el) setPlayhead(el.currentTime);
    };
    const onEnded = () => {
      if (audioRef.current !== el) return;
      setPlaying(false);
      setPlayhead(0);
    };
    const onError = () => {
      if (audioRef.current !== el) return;
      setPlaying(false);
      uiRef.current.notify('Не удалось загрузить аудио версии');
    };

    el.addEventListener('loadedmetadata', applyDuration);
    el.addEventListener('durationchange', applyDuration);
    el.addEventListener('timeupdate', onTimeUpdate);
    el.addEventListener('ended', onEnded);
    el.addEventListener('error', onError);

    setMediaDuration(null);
    el.src = mediaUrl(audioUrl);
    el.load();

    return () => {
      el.removeEventListener('loadedmetadata', applyDuration);
      el.removeEventListener('durationchange', applyDuration);
      el.removeEventListener('timeupdate', onTimeUpdate);
      el.removeEventListener('ended', onEnded);
      el.removeEventListener('error', onError);
      el.pause();
      if (audioRef.current === el) audioRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [audioUrl]);

  // Воспроизведение/пауза: элемент уже создан эффектом выше; pause() оставляет
  // его для метаданных и продолжения с текущей позиции.
  useEffect(() => {
    const el = audioRef.current;
    if (!audioUrl || !el) return;
    if (!playing) {
      el.pause();
      return;
    }
    void el.play().catch(() => setPlaying(false));
  }, [playing, audioUrl, restartNonce]);

  // Громкость применяется к реальному аудио; демо-таймер громкость не имитирует.
  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = volume / 100;
  }, [volume]);

  const togglePlay = useCallback(() => {
    if (playing) {
      setPlaying(false);
      return;
    }
    // Позиция в конце трека — начинаем воспроизведение с начала.
    if (playhead >= duration) {
      setPlayhead(0);
      if (audioRef.current) audioRef.current.currentTime = 0;
    }
    setPlaying(true);
  }, [playing, playhead, duration]);

  const togglePlayMix = useCallback(
    (mix: Mix) => {
      const i = chatStore.listMixes().findIndex((m) => m.id === mix.id);
      if (i < 0) return;
      if (mixIndex !== i) {
        showQueuedMix(i, true);
        setPlaying(true);
      } else {
        togglePlay();
      }
    },
    [mixIndex, showQueuedMix, togglePlay],
  );

  const seek = useCallback((value: number) => {
    setPlayhead(value);
    if (audioRef.current) audioRef.current.currentTime = value;
  }, []);

  const setVolume = useCallback((value: number) => {
    setVolumeState(value);
  }, []);

  const nextMix = useCallback(() => {
    if (mixIndex < chatStore.listMixes().length - 1) showQueuedMix(mixIndex + 1);
    else ui.notify('Следующего микса пока нет');
  }, [mixIndex, showQueuedMix, ui]);

  const prevMix = useCallback(() => {
    if (mixIndex > 0) showQueuedMix(mixIndex - 1);
    else ui.notify('Это первый микс');
  }, [mixIndex, showQueuedMix, ui]);

  const toggleSave = useCallback(() => {
    const m = chatStore.listMixes()[mixIndex];
    if (!m) return;
    chatStore.setMixSaved(m.id, !m.saved);
    ui.notify(!m.saved ? 'Микс добавлен в «Мою коллекцию»' : 'Микс убран из коллекции');
  }, [mixIndex, ui]);

  const downloadCurrent = useCallback(() => {
    const m = chatStore.listMixes()[mixIndex];
    if (m) downloadMix(m);
  }, [mixIndex]);

  // «Играет/пауза» в чипе микса внутри переписки.
  const playMixFromChat = useCallback(
    (mix: Mix) => {
      if (showMixById(mix.id)) {
        setPlaying(true);
        ui.notify(`Играет «${mix.name}»`);
      }
    },
    [showMixById, ui],
  );

  const coreValue = useMemo<PlayerCoreValue>(
    () => ({
      mixIndex,
      currentMix,
      playing,
      volume,
      mixesCount: mixes.length,
      duration,
      showQueuedMix,
      showMixById,
      togglePlay,
      togglePlayMix,
      nextMix,
      prevMix,
      seek,
      setVolume,
      toggleSave,
      downloadCurrent,
      downloadMix,
      playMixFromChat,
    }),
    [
      mixIndex,
      currentMix,
      playing,
      volume,
      mixes.length,
      duration,
      showQueuedMix,
      showMixById,
      togglePlay,
      togglePlayMix,
      nextMix,
      prevMix,
      seek,
      setVolume,
      toggleSave,
      downloadCurrent,
      playMixFromChat,
    ],
  );

  return (
    <PlayerCoreContext.Provider value={coreValue}>
      <PlayheadContext.Provider value={playhead}>{children}</PlayheadContext.Provider>
    </PlayerCoreContext.Provider>
  );
}
