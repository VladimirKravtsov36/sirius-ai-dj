/** Hero лендинга: фоновые свечения и частицы, заголовок, CTA и винил. */

import { memo } from 'react';
import { useUI } from '../../context/UIContext';
import { startVinylTransition } from './vinylTransition';
import { VinylScene } from './VinylScene';

/** Позиции частиц фиксированы — как в исходной разметке (координаты в %). */
const PARTICLES: Array<[left: number, top: number, delay: number]> = [
  [3, 12, 0], [40, 65, -0.9], [77, 58, -1.8], [20, 51, -2.7],
  [57, 44, -3.6], [94, 37, -4.5], [37, 30, -5.4], [74, 23, -6.3],
  [17, 16, -7.2], [54, 69, -8.1], [91, 62, 0], [34, 55, -0.9],
  [71, 48, -1.8], [14, 41, -2.7],
];

const Particles = memo(function Particles() {
  return (
    <div className="pl-particles">
      {PARTICLES.map(([left, top, delay], i) => (
        <i key={i} style={{ left: `${left}%`, top: `${top}%`, animationDelay: `${delay}s` }} />
      ))}
    </div>
  );
});

export const LandingHero = memo(function LandingHero() {
  const { goView } = useUI();

  return (
    <section className="pl-hero" id="plHero">
      <div className="pl-bg" aria-hidden="true">
        <i className="pl-glow g1" />
        <i className="pl-glow g2" />
        <Particles />
      </div>
      <div className="pl-center">
        <div className="pl-eyebrow">ИИ-ДИДЖЕЙ НОВОГО ПОКОЛЕНИЯ</div>
        <h1 className="pl-title">
          СОЗДАЙ СВОЮ<span> МУЗЫКУ</span>
        </h1>
        <p className="pl-sub">
          RAVIX — музыкальная студия с искусственным интеллектом. Объединяй треки, создавай
          ремиксы и экспериментируй со звуком — голосом или одним сообщением.
        </p>
        <button
          className="pl-cta"
          onClick={() => startVinylTransition(() => goView('studio', { instant: true }))}
        >
          НАЧАТЬ
        </button>
      </div>
      <VinylScene />
      <div className="pl-scroll" aria-hidden="true">
        SCROLL TO EXPLORE<span />
      </div>
    </section>
  );
});
