/** Скачивание деталей микса (текстовый файл) — общее для студии и коллекции. */

import type { Mix } from '../types';

export function downloadMix(mix: Mix): void {
  const content = `RAVIX — ${mix.name}\n\nТреки / инспирация: ${mix.source}`;
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = mix.name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-') + '-детали-микса.txt';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
