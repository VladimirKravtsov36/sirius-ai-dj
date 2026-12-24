/** Три направления сервиса — по пластинке на каждое. */
const MODES = [
  {
    label: 'Создание ремиксов',
    text: 'Объединяй треки и жанры, меняй темп и звучание — микс соберётся по одному описанию.',
  },
  {
    label: 'Создание каверов',
    text: 'Знакомая песня зазвучит по-новому: другой вокал, темп и настроение.',
  },
  {
    label: 'Изменение текста песни',
    text: 'Перепиши слова под свою историю, сохранив мелодию и ритм.',
  },
];

/** Секция «О сервисе»: горизонтальная витрина возможностей + как пользоваться. */

import { memo, useEffect, useRef } from 'react';
import { useUI } from '../../context/UIContext';
import { FEATURES } from './featureContent';
import { FeatureVisual } from './FeatureVisuals';

export const FeaturesSection = memo(function FeaturesSection() {
  const gridRef = useRef<HTMLDivElement>(null);
  const { goView } = useUI();

  // Лента плашек листается колесом мыши: вертикальная прокрутка превращается
  // в горизонтальную с плавным догоняющим движением (rAF). На краях ленты
  // управление возвращается странице. Если rAF не тикает (вкладка не
  // отрисовывается), позиция доводится страховочным таймером.
  // prefers-reduced-motion — без анимации.
  useEffect(() => {
    const el = gridRef.current;
    if (!el) return;
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let target = el.scrollLeft;
    let rafId = 0;
    let finishTimer = 0;

    const stop = () => {
      if (rafId) cancelAnimationFrame(rafId);
      if (finishTimer) window.clearTimeout(finishTimer);
      rafId = 0;
      finishTimer = 0;
    };

    const glide = () => {
      const diff = target - el.scrollLeft;
      if (Math.abs(diff) < 1) {
        el.scrollLeft = target;
        stop();
        return;
      }
      el.scrollLeft += diff * 0.16;
      rafId = requestAnimationFrame(glide);
    };

    const onWheel = (e: WheelEvent) => {
      if (el.scrollWidth <= el.clientWidth) return;
      const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
      if (!delta) return;
      const max = el.scrollWidth - el.clientWidth;
      const atStart = el.scrollLeft <= 0 && delta < 0;
      const atEnd = el.scrollLeft >= max - 0.5 && delta > 0;
      if (atStart || atEnd) {
        // на границах синхронизируем цель и отдаём скролл странице
        target = Math.max(0, Math.min(max, el.scrollLeft));
        return;
      }
      e.preventDefault();
      target = Math.max(0, Math.min(max, target + delta * 1.4));
      stop();
      if (reduce) {
        el.scrollLeft = target;
        return;
      }
      glide();
      finishTimer = window.setTimeout(() => {
        el.scrollLeft = target;
        stop();
      }, 400);
    };

    el.addEventListener('wheel', onWheel, { passive: false });
    return () => stop();
  }, []);

  return (
    <section className="ravix-about-info" id="aboutInfo" aria-label="О сервисе RAVIX">
      <div className="ravix-info-inner">
        <div className="ravix-info-band">
          <div className="ravix-info-top">
          <div className="ravix-info-left">
            <div className="ravix-info-kicker">УСТРОЙСТВО RAVIX</div>
            <h2>
              Как RAVIX <span>работает</span>
            </h2>
          </div>
            <div className="ravix-info-right">
              <p className="ravix-info-lead">
                Всё начинается с твоей идеи. Листай, чтобы посмотреть, что можно сделать в музыкальной
                студии прямо сейчас.
              </p>
              <div className="ravix-feature-count">
                <span>01</span>
                <i />
                <span>05</span>
                <small>ВОЗМОЖНОСТЕЙ</small>
              </div>
            </div>
          </div>
        <div className="ravix-feature-grid" aria-label="Устройство RAVIX" ref={gridRef}>
          {FEATURES.map((feature, i) => (
            <article className="ravix-feature" key={feature.num}>
              <FeatureVisual index={i} />
              <div className="ravix-feature-meta">
                <span>{feature.num}</span>
                <span>{feature.tag}</span>
              </div>
              <h3>{feature.title}</h3>
              <p>{feature.text}</p>
            </article>
          ))}
        </div>
        <div className="ravix-feature-hint">
          <span>←</span> ПРОКРУТИ, ЧТОБЫ ОТКРЫТЬ ВСЕ ВОЗМОЖНОСТИ <span>→</span>
        </div>
        </div>
        <div className="ravix-modes">
          <div className="ravix-info-kicker">ЧТО МОЖНО УЖЕ СЕГОДНЯ</div>
          <h2>Что можно уже сегодня</h2>
          <div className="ravix-modes-grid">
            {MODES.map((mode) => (
              <figure className="ravix-mode" key={mode.label}>
                <div className="ravix-mode-disc">
                  <span className="ravix-mode-shine" aria-hidden="true" />
                  <span className="ravix-mode-label" aria-hidden="true" />
                </div>
                <figcaption>
                  <span className="ravix-mode-name">{mode.label}</span>
                  <span className="ravix-mode-text">{mode.text}</span>
                </figcaption>
              </figure>
            ))}
          </div>
          <button className="ravix-modes-cta" onClick={() => goView('studio')}>НАЧАТЬ</button>
        </div>
      </div>
    </section>
  );
});
