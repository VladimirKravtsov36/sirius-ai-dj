/** Декоративная виниловая пластинка на hero. Статичная разметка — memo. */

import { memo } from 'react';

export const VinylScene = memo(function VinylScene() {
  return (
    <div className="ravix-vinyl-scene" aria-label="Декоративная виниловая пластинка RAVIX">
      <div className="ravix-vinyl-orbit ravix-orbit-one" />
      <div className="ravix-vinyl-orbit ravix-orbit-two" />
      <div className="ravix-vinyl">
        <div className="ravix-vinyl-grooves" />
        <div className="ravix-vinyl-shine" />
        <div className="ravix-vinyl-label">
          <span className="ravix-label-top">RAVIX · STUDIO</span>
          <span className="ravix-label-mark">R</span>
          <span className="ravix-label-bottom">SIDE A — 33⅓ RPM</span>
        </div>
        <div className="ravix-vinyl-spindle" />
      </div>
      <div className="ravix-vinyl-caption">
        <span>01 / 01</span> YOUR SOUND. YOUR SIDE.
      </div>
    </div>
  );
});
