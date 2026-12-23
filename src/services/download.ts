/**
 * Скачивание: реальное аудио версии (RAVIX) — WAV с сервера (?download=1),
 * демо-микс — текстовый файл с деталями. Общее для студии и коллекции.
 */

import type { Mix } from '../types';

export function downloadMix(mix: Mix): void {
  if (mix.audioUrl) {
    // Реальное аудио версии: сервер отдаёт WAV с заголовком Content-Disposition.
    const a = document.createElement('a');
    a.href = mix.audioUrl + (mix.audioUrl.includes('?') ? '&' : '?') + 'download=1';
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
    return;
  }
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
