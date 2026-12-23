/**
 * Страница студии: сайдбар чатов + основная область.
 * Разделы «Чат с диджеем» и «Коллекция» оба живут здесь и переключаются
 * классами на body (page-studio / page-collection) — как в исходнике,
 * поэтому состояние чата и плеера сохраняется при переходах.
 */

import { memo } from 'react';
import { useChatState } from '../hooks/useChatStore';
import { useUI } from '../context/UIContext';
import { ChatPanel } from '../components/studio/ChatPanel';
import { Sidebar } from '../components/studio/Sidebar';
import { CollectionView } from '../components/collection/CollectionView';
import { MusicPlayer } from '../components/player/MusicPlayer';

export const StudioPage = memo(function StudioPage() {
  const state = useChatState();
  const ui = useUI();
  const hasMixes = state.mixes.length > 0;

  return (
    <div className="app" id="workspace">
      <Sidebar />
      <main className="main">
        <div className="topbar">
          <div className="eyebrow">ВАШ ЛИЧНЫЙ ИИ-ДИДЖЕЙ</div>
          <div className="top-actions">
            <button
              type="button"
              className="ravix-home-btn"
              onClick={() => ui.goView('about')}
              aria-label="Вернуться на главную"
            >
              ← <span>На главную</span>
            </button>
          </div>
        </div>

        <CollectionView />

        <div className={`content-grid${hasMixes ? ' player-active' : ''}`}>
          <ChatPanel />
          <aside className={`side-panel${hasMixes ? ' player-mode' : ''}`}>
            {!hasMixes && (
              <div className="player-empty">
                <div className="pe-art" aria-hidden="true">
                  ♫
                </div>
                <h3>Плеер пока пуст</h3>
                <p>Опишите идею в чате — RAVIX соберёт микс, и он появится здесь.</p>
              </div>
            )}
            {hasMixes && ui.view !== 'collection' && <MusicPlayer />}
          </aside>
        </div>
      </main>
    </div>
  );
});
