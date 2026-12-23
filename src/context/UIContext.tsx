/**
 * Глобальное состояние интерфейса: активный раздел, тост, окно подтверждения,
 * меню чата, мобильная панель чатов, справка и статусы «диджей занят».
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
import type { ConfirmOptions, DJStage, ViewName } from '../types';

interface ToastState {
  text: string;
  /** Меняется на каждое уведомление — чтобы перезапустить анимацию. */
  key: number;
}

interface ChatMenuState {
  chatId: string;
  x: number;
  y: number;
}

interface ConfirmState extends ConfirmOptions {
  name: string;
}

interface UIContextValue {
  view: ViewName;
  goView(view: ViewName, opts?: { instant?: boolean }): void;
  notify(text: string): void;
  toast: ToastState | null;
  confirm(name: string, opts?: ConfirmOptions): Promise<boolean>;
  confirmState: ConfirmState | null;
  resolveConfirm(result: boolean): void;
  pending: Record<string, DJStage>;
  setStage(chatId: string, stage: DJStage | null): void;
  chatMenu: ChatMenuState | null;
  openChatMenu(chatId: string, anchor: DOMRect): void;
  closeChatMenu(): void;
  /** Чат, у которого сейчас редактируется название (inline в сайдбаре). */
  renamingChatId: string | null;
  startRename(chatId: string | null): void;
  helpOpen: boolean;
  setHelpOpen(open: boolean): void;
  drawerOpen: boolean;
  setDrawerOpen(open: boolean): void;
}

const UIContext = createContext<UIContextValue | null>(null);

export function useUI(): UIContextValue {
  const ctx = useContext(UIContext);
  if (!ctx) throw new Error('useUI должен вызываться внутри UIProvider');
  return ctx;
}

export function UIProvider({ children }: { children: ReactNode }) {
  const [view, setView] = useState<ViewName>('about');
  const [toast, setToast] = useState<ToastState | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const [pending, setPending] = useState<Record<string, DJStage>>({});
  const [chatMenu, setChatMenu] = useState<ChatMenuState | null>(null);
  const [renamingChatId, setRenamingChatId] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const toastTimer = useRef<number | undefined>(undefined);
  const confirmResolver = useRef<((result: boolean) => void) | null>(null);

  // Разделы исходной версии управлялись классами на body —
  // CSS изоляции (page-about / page-studio / page-collection) сохранён как есть.
  useEffect(() => {
    document.body.classList.remove('page-about', 'page-studio', 'page-collection');
    document.body.classList.add(`page-${view}`);
  }, [view]);

  // Панель чатов (мобильная) — класс на body, как в исходнике.
  useEffect(() => {
    document.body.classList.toggle('chats-open', drawerOpen);
  }, [drawerOpen]);

  const goView = useCallback((next: ViewName, opts?: { instant?: boolean }) => {
    setView((current) => {
      if (next !== 'about') {
        if (opts?.instant) {
          // Vinyl-переход: студия показывается сразу с верхней позиции.
          window.scrollTo(0, 0);
        } else {
          // Студия и коллекция живут в #workspace — плавно прокручиваем к нему.
          document.getElementById('workspace')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      } else if (current !== 'about') {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
      return next;
    });
  }, []);

  const notify = useCallback((text: string) => {
    window.clearTimeout(toastTimer.current);
    setToast({ text, key: Date.now() });
    toastTimer.current = window.setTimeout(() => setToast(null), 2300);
  }, []);

  useEffect(() => () => window.clearTimeout(toastTimer.current), []);

  const confirm = useCallback((name: string, opts?: ConfirmOptions) => {
    return new Promise<boolean>((resolve) => {
      // Предыдущее окно закрывается как отмена — как в исходнике.
      confirmResolver.current?.(false);
      confirmResolver.current = resolve;
      setConfirmState({ name, ...opts });
    });
  }, []);

  const resolveConfirm = useCallback((result: boolean) => {
    const resolver = confirmResolver.current;
    confirmResolver.current = null;
    setConfirmState(null);
    resolver?.(result);
  }, []);

  const setStage = useCallback((chatId: string, stage: DJStage | null) => {
    setPending((prev) => {
      if (stage === null) {
        if (!(chatId in prev)) return prev;
        const { [chatId]: _removed, ...rest } = prev;
        return rest;
      }
      return prev[chatId] === stage ? prev : { ...prev, [chatId]: stage };
    });
  }, []);

  const openChatMenu = useCallback((chatId: string, anchor: DOMRect) => {
    // Позиция по якорю с удержанием в границах окна (логика исходника).
    const mw = 176;
    const mh = 130;
    const x = Math.max(8, Math.min(anchor.right - mw + 10, window.innerWidth - mw - 8));
    let y = anchor.bottom + 6;
    if (y + mh > window.innerHeight - 8) y = Math.max(8, anchor.top - mh - 6);
    setChatMenu({ chatId, x, y });
  }, []);

  const value = useMemo<UIContextValue>(
    () => ({
      view,
      goView,
      notify,
      toast,
      confirm,
      confirmState,
      resolveConfirm,
      pending,
      setStage,
      chatMenu,
      openChatMenu,
      closeChatMenu: () => setChatMenu(null),
      renamingChatId,
      startRename: setRenamingChatId,
      helpOpen,
      setHelpOpen,
      drawerOpen,
      setDrawerOpen,
    }),
    [view, goView, notify, toast, confirm, confirmState, resolveConfirm, pending, setStage, chatMenu, openChatMenu, renamingChatId, helpOpen, drawerOpen],
  );

  return <UIContext.Provider value={value}>{children}</UIContext.Provider>;
}
