/**
 * Переход «НАЧАТЬ» → студия: винил увеличивается и «включается» тонармом.
 * Императивная Web Animations API-анимация как в исходнике — клон hero-винила
 * не связан с React-деревом и удаляется по завершении.
 */

let transitionRunning = false;

const REDUCED_MOTION = '(prefers-reduced-motion: reduce)';

export function startVinylTransition(onEnterStudio: () => void): void {
  if (transitionRunning) return;
  const hero = document.getElementById('plHero');
  const vinyl = hero?.querySelector('.ravix-vinyl');
  if (!hero || !vinyl) return;
  transitionRunning = true;

  const rect = vinyl.getBoundingClientRect();
  const disc = vinyl.cloneNode(true) as HTMLElement;
  disc.classList.add('ravix-transition-disc');
  disc.style.cssText += `;position:fixed!important;z-index:2147483000!important;left:${rect.left + rect.width / 2}px!important;top:${rect.top + rect.height / 2}px!important;width:${rect.width}px!important;height:${rect.height}px!important;margin:0!important;transform:translate(-50%,-50%) scale(1);transform-origin:center center;pointer-events:none;will-change:transform,opacity;`;
  disc.style.animation = 'none';
  document.body.appendChild(disc);

  // Стилизованный тонарм опускается на вращающуюся пластинку.
  const arm = document.createElement('div');
  arm.setAttribute('aria-hidden', 'true');
  arm.style.cssText =
    'position:absolute;z-index:8;right:5%;top:7%;width:43%;height:5px;border-radius:8px;background:linear-gradient(180deg,#f3eaff,#8d829b 55%,#33283d);box-shadow:0 2px 8px #0009;transform-origin:92% 50%;transform:rotate(-28deg);';
  const pivot = document.createElement('i');
  pivot.style.cssText =
    'position:absolute;right:-5px;top:50%;width:15px;height:15px;border-radius:50%;transform:translateY(-50%);background:radial-gradient(circle at 35% 30%,#fff,#9b8aa9 45%,#34263e 75%);box-shadow:0 0 0 2px #21182b;';
  const needle = document.createElement('i');
  needle.style.cssText =
    'position:absolute;left:2px;top:50%;width:8px;height:14px;transform:translateY(-10%);border-radius:2px;background:linear-gradient(90deg,#d9cce7,#55445f);';
  arm.append(pivot, needle);
  disc.appendChild(arm);

  const { innerWidth: w, innerHeight: h } = window;
  const cx = rect.left + rect.width / 2;
  const cy = rect.top + rect.height / 2;
  const farthest = Math.max(
    Math.hypot(cx, cy),
    Math.hypot(w - cx, cy),
    Math.hypot(cx, h - cy),
    Math.hypot(w - cx, h - cy),
  );
  const coverScale = (farthest * 2.15) / rect.width;

  const cleanup = () => {
    disc.remove();
    transitionRunning = false;
  };

  if (window.matchMedia(REDUCED_MOTION).matches) {
    onEnterStudio();
    cleanup();
    return;
  }

  arm.animate(
    [
      { transform: 'rotate(-28deg)' },
      { transform: 'rotate(-5deg)', offset: 0.72 },
      { transform: 'rotate(0deg)' },
    ],
    { duration: 420, easing: 'cubic-bezier(.2,.7,.25,1)', fill: 'forwards' },
  );

  const expand = disc.animate(
    [
      { transform: 'translate(-50%,-50%) scale(1) rotate(0deg)' },
      { transform: 'translate(-50%,-50%) scale(1.35) rotate(150deg)', offset: 0.22 },
      { transform: 'translate(-50%,-50%) scale(2.1) rotate(430deg)', offset: 0.58 },
      { transform: `translate(-50%,-50%) scale(${coverScale}) rotate(720deg)` },
    ],
    { duration: 760, easing: 'cubic-bezier(.18,.72,.16,1)', fill: 'forwards' },
  );

  expand.onfinish = () => {
    onEnterStudio();
    const reveal = disc.animate(
      [
        { transform: `translate(-50%,-50%) scale(${coverScale}) rotate(720deg)`, opacity: 1 },
        { transform: `translate(-50%,-50%) scale(${coverScale * 1.025}) rotate(720deg)`, opacity: 0 },
      ],
      { duration: 120, easing: 'ease-in', fill: 'forwards' },
    );
    reveal.onfinish = cleanup;
  };
  expand.oncancel = cleanup;
}
