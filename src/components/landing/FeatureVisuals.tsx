/** Визуалы карточек: скриншоты интерфейса и зацикленные GIF-анимации. */

import { memo } from 'react';

/** 01 · ИДЕЯ: зацикленная GIF-анимация промпта. */
function VisualSearch() {
  return (
    <div className="ravix-feature-visual ravix-visual-img">
      <img src="./assets/prompt-bar.gif" alt="Анимация: опишите, какой микс вы хотите" loading="lazy" />
    </div>
  );
}

/** 02 · ДИАЛОГ: неоновый чат с ИИ-диджеем. */
function VisualChat() {
  return (
    <div className="ravix-feature-visual ravix-visual-img">
      <img src="./assets/chat-dj.png" alt="Чат с ИИ-диджеем" loading="lazy" />
    </div>
  );
}

/** 03 · СОХРАНЕНИЕ: GIF-сетка музыкальных плееров. */
function VisualSave() {
  return (
    <div className="ravix-feature-visual ravix-visual-img">
      <img src="./assets/players-grid.gif" alt="Анимация: ваш ремикс в плеере" loading="lazy" />
    </div>
  );
}

/** 04 · ЧАТЫ: два чата рядом — переключение между диалогами. */
function VisualChats() {
  return (
    <div className="ravix-feature-visual ravix-visual-img">
      <img src="./assets/chat-switch.png" alt="Переключение между чатами" loading="lazy" />
    </div>
  );
}

/** 05 · БИБЛИОТЕКА: список сохранённых ремиксов. */
function VisualCollection() {
  return (
    <div className="ravix-feature-visual ravix-visual-img">
      <img src="./assets/collection-list.png" alt="Список сохранённых ремиксов" loading="lazy" />
    </div>
  );
}

/** Визуал по номеру карточки (0..4). */
export const FeatureVisual = memo(function FeatureVisual({ index }: { index: number }) {
  const VISUALS = [VisualSearch, VisualChat, VisualSave, VisualChats, VisualCollection];
  const Visual = VISUALS[index % VISUALS.length];
  return <Visual />;
});
