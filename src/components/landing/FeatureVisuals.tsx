/** Декоративные визуалы карточек возможностей (чистая статичная разметка). */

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

function VisualMix() {
  return (
    <div className="ravix-feature-visual ravix-visual-mix">
      <span className="mix-wave wave-a" />
      <span className="mix-plus">+</span>
      <span className="mix-wave wave-b" />
      <span className="mix-equal">＝</span>
      <span className="mix-wave wave-c" />
    </div>
  );
}

function VisualTune() {
  return (
    <div className="ravix-feature-visual ravix-visual-tune">
      <span className="tune-knob">♫</span>
      <span className="tune-line" />
      <span className="tune-pill">BASS</span>
      <span className="tune-pill">MOOD</span>
      <span className="tune-pill">TEMPO</span>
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

const VISUALS = [VisualSearch, VisualChat, VisualMix, VisualTune, VisualSave] as const;

/** Визуал по номеру карточки (0..4). */
export const FeatureVisual = memo(function FeatureVisual({ index }: { index: number }) {
  const Visual = VISUALS[index % VISUALS.length];
  return <Visual />;
});
