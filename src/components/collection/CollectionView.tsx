/**
 * Раздел «Моя коллекция»: сохранённые миксы (новые сверху), карточки с
 * прослушиванием и скачиванием, удаление через окно подтверждения.
 * Плеер монтируется в слот коллекции — воспроизведение не прерывается.
 */

import { memo } from 'react';
import { usePlayerCore } from '../../context/PlayerContext';
import { useUI } from '../../context/UIContext';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import { MIX_DURATION } from '../../services/dj';
import { downloadMix } from '../../services/download';
import { formatDuration } from '../../utils/format';

export const CollectionView = memo(function CollectionView() {
  const state = useChatState();
  const ui = useUI();
  const { currentMix, playing, togglePlayMix, mixIndex } = usePlayerCore();

  // Сохранённые миксы, новые сверху — как в исходнике.
  const saved = state.mixes.filter((m) => m.saved).slice().reverse();

  const removeMix = async (mixId: string) => {
    const mix = chatStore.getMix(mixId);
    if (!mix) return;
    const ok = await ui.confirm(mix.name, {
      title: 'Убрать из коллекции?',
      intro: 'Песня',
      outro: 'исчезнет из твоей коллекции.',
      yes: 'Убрать',
      warn: 'Микс останется в переписке чата — вернуть можно кнопкой «Сохранить» в плеере.',
    });
    if (!ok) return;
    chatStore.setMixSaved(mixId, false);
    ui.notify('Убрано из коллекции');
  };

  return (
    <section className="view-collection" id="viewCollection" aria-label="Моя коллекция">
      <div className="col-head-row">
        <div className="eyebrow">МОЯ КОЛЛЕКЦИЯ</div>
        <h2 className="col-h2">
          Сохранённые миксы <span className="col-count">{saved.length}</span>
        </h2>
        <p className="col-sub">
          Всё, что вы сохранили кнопкой «Сохранить». Слушайте и скачивайте в любой момент.
        </p>
      </div>

      {saved.length === 0 ? (
        <div className="col-empty">
          <div className="col-empty-icon">♥</div>
          <h3>Пока пусто</h3>
          <p>
            Создайте микс в чате с диджеем и нажмите <b>♡ Сохранить</b> в плеере — он появится
            здесь.
          </p>
          <button type="button" className="col-go-studio" onClick={() => ui.goView('studio')}>
            Перейти в студию
          </button>
        </div>
      ) : (
        <div className="col-grid">
          {saved.map((mix, idx) => {
            const chat = chatStore.getChat(mix.chatId);
            const isCurrent = mixIndex >= 0 && currentMix?.id === mix.id;
            return (
              <article
                key={mix.id}
                className={`col-card${isCurrent ? ' is-current' : ''}`}
                data-mix-id={mix.id}
              >
                <div className="col-head">
                  <span className="col-num">МИКС {String(idx + 1).padStart(2, '0')}</span>
                  <button
                    type="button"
                    className="col-remove"
                    title="Убрать из коллекции"
                    aria-label="Убрать из коллекции"
                    onClick={() => removeMix(mix.id)}
                  >
                    ✕
                  </button>
                </div>
                <h3 className="col-title">{mix.name}</h3>
                <p className="col-source">{mix.source}</p>
                <div className="col-foot">
                  <span className="col-chat" title={chat ? chat.title : ''}>
                    {chat ? 'Чат: ' + chat.title : 'Сохранённый микс'}
                  </span>
                  <span className="col-dur">
                    {formatDuration(mix.durationSec) ??
                      (mix.audioUrl ? '—:—' : formatDuration(MIX_DURATION))}
                  </span>
                </div>
                <div className="col-actions">
                  <button
                    type="button"
                    className={`col-play${isCurrent ? ' is-current' : ''}`}
                    onClick={() => togglePlayMix(mix)}
                  >
                    {isCurrent ? (playing ? 'Ⅱ Пауза' : '▶ Играть дальше') : '▶ Слушать'}
                  </button>
                  <button type="button" className="col-dl" onClick={() => downloadMix(mix)}>
                    ↓ Скачать
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
});
