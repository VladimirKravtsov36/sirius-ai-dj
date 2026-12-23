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
import { chatStore } from '../services/chatStore';
import { MIX_DURATION } from '../services/dj';
import { downloadMix } from '../services/download';
import type { Mix } from '../types';
import { useUI } from './UIContext';

interface PlayerCoreValue {
  mixIndex: number;
  currentMix: Mix | null;
  playing: boolean;
  volume: number;
  mixesCount: number;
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

  const mixes = chatStore.listMixes();
  const currentMix = mixes[mixIndex] || null;

  const showQueuedMix = useCallback(
    (index: number, silent = false) => {
      const track = chatStore.listMixes()[index];
      if (!track) return;
      setMixIndex(index);
      setPlayhead(0);
      setPlaying(false);
      if (!silent) ui.notify(`Микс ${index + 1} из ${chatStore.listMixes().length}`);
    },
    [ui],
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
  const restoreRef = useRef(showQueuedMix);
  restoreRef.current = showQueuedMix;
  useEffect(() => {
    void chatStore.init().then(() => {
      const list = chatStore.listMixes();
      if (list.length) restoreRef.current(list.length - 1, true);
    });
  }, []);

  // Таймер воспроизведения: активен только когда playing, всегда очищается.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      setPlayhead((prev) => {
        const next = Math.min(MIX_DURATION, prev + 1);
        if (next >= MIX_DURATION) setPlaying(false);
        return next;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [playing]);

  const togglePlay = useCallback(() => {
    setPlaying((prev) => {
      const next = !prev;
      if (next && playhead >= MIX_DURATION) setPlayhead(0);
      return next;
    });
  }, [playhead]);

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
