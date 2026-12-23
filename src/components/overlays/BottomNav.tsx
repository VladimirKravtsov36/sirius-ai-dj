/**
 * Мобильная навигация: нижнее меню («Чат с диджеем» с бейджем и «Коллекция»)
 * и затемнение выдвижной панели чатов. Видимы только на узких экранах (CSS).
 */

import { memo } from 'react';
import { useUI } from '../../context/UIContext';
import { useChatState } from '../../hooks/useChatStore';
import { IconDisc, IconMic } from '../ui/icons';

export const BottomNav = memo(function BottomNav() {
  const ui = useUI();
  const state = useChatState();
  const chatsCount = state.chats.length;

  return (
    <>
      <div
        className="drawer-backdrop"
        hidden={!ui.drawerOpen}
        onPointerDown={() => ui.setDrawerOpen(false)}
      />
      <nav className="bottom-nav" aria-label="Нижнее меню">
        <button
          type="button"
          className={`bn-btn${ui.view === 'studio' ? ' active' : ''}`}
          aria-label="Чат с диджеем и список чатов"
          onClick={() => {
            ui.goView('studio');
            ui.setDrawerOpen(!ui.drawerOpen);
          }}
        >
          <IconMic />
          <span>Чат с диджеем</span>
          <b className="bn-badge">{chatsCount > 9 ? '9+' : chatsCount}</b>
        </button>
        <button
          type="button"
          className={`bn-btn${ui.view === 'collection' ? ' active' : ''}`}
          aria-label="Моя коллекция"
          onClick={() => {
            ui.goView('collection');
            ui.setDrawerOpen(false);
          }}
        >
          <IconDisc />
          <span>Коллекция</span>
        </button>
      </nav>
    </>
  );
});
