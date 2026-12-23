/** Небольшие функции форматирования. */

import type { Song } from '../types';

/** «2:34» из секунд; null/NaN → null. */
export function formatDuration(sec: number | null | undefined): string | null {
  if (!Number.isFinite(sec) || (sec as number) < 0) return null;
  const m = Math.floor((sec as number) / 60);
  const s = Math.floor((sec as number) % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

/** Размер файла: «1.5 МБ» / «700 КБ». */
export function fmtSize(n: number | null | undefined): string {
  if (!Number.isFinite(n) || (n as number) < 0) return '';
  const v = n as number;
  return v >= 1048576 ? (v / 1048576).toFixed(1) + ' МБ' : Math.max(1, Math.round(v / 1024)) + ' КБ';
}

/** «Название — Исполнитель 1, Исполнитель 2». */
export function songLabel(song: Song): string {
  const artists = song.artists && song.artists.length ? ' — ' + song.artists.join(', ') : '';
  return (song.title || 'Без названия') + artists;
}

/** Время плеера: «0:00». */
export function formatTime(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const sec = Math.floor(seconds % 60);
  return `${m}:${String(sec).padStart(2, '0')}`;
}
