/** Декоративные визуалы карточек (чистая статичная разметка). */

import { memo } from 'react';

/** Первая карточка: зацикленная GIF-анимация промпта вместо кругов. */
function VisualSearch() {
  return (
    <div className="ravix-feature-visual ravix-visual-gif">
      <img
        src="./assets/prompt-bar.gif"
        alt="Анимация: опишите, какой микс вы хотите"
        loading="lazy"
      />
    </div>
  );
}

function VisualChat() {
  return (
    <div className="ravix-feature-visual ravix-visual-chat">
      <span className="visual-bubble bubble-one">Смешай jazz и soul</span>
      <span className="visual-bubble bubble-two">Подбираю звучание…</span>
      <span className="visual-spark">✦</span>
    </div>
  );
}

function VisualSave() {
  return (
    <div className="ravix-feature-visual ravix-visual-save">
      <span className="save-disc">R</span>
      <span className="save-arrow">↗</span>
      <span className="save-card">MY COLLECTION</span>
    </div>
  );
}

/** Новая карточка «Переключайся между чатами»: две плашки-чата и стрелка. */
function VisualChats() {
  return (
    <div className="ravix-feature-visual ravix-visual-chats">
      <span className="chat-pill pill-a">Lofi · дождливый вечер</span>
      <span className="chat-swap" aria-hidden="true">
        ⇄
      </span>
      <span className="chat-pill pill-b">Synthwave · ночь</span>
    </div>
  );
}

/** Новая карточка «Собирай свою коллекцию»: полочка миксов с сердцем. */
function VisualCollection() {
  return (
    <div className="ravix-feature-visual ravix-visual-collection">
      <span className="col-mini">♫</span>
      <span className="col-mini">♪</span>
      <span className="col-mini">♫</span>
      <span className="col-heart">♥</span>
    </div>
  );
}

/** Визуал по номеру карточки (0..4). */
export const FeatureVisual = memo(function FeatureVisual({ index }: { index: number }) {
  const VISUALS = [VisualSearch, VisualChat, VisualSave, VisualChats, VisualCollection];
  const Visual = VISUALS[index % VISUALS.length];
  return <Visual />;
});
