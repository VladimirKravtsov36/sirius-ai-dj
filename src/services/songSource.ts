/**
 * Источник данных о песнях.
 *
 * ВНИМАНИЕ: сейчас используется ВЫДУМАННЫЙ демонстрационный каталог — названия,
 * исполнители, релизы и длительность не являются реальными. Чтобы подключить
 * настоящий источник, замените search() так, чтобы он возвращал массив объектов
 * той же формы { id, title, artists, release, durationSec } с реальными
 * метаданными; если каких-то данных нет — возвращайте null в этом поле,
 * а не случайное значение.
 */

import type { Song } from '../types';
import { songsPerReply } from './config';

const CATALOG: Omit<Song, 'id'>[] = [
  { title: 'Neon Skyline', artists: ['Ava Meridian'], release: 'Midnight District', durationSec: 214 },
  { title: 'Velvet Current', artists: ['KaitoMB'], release: 'Soft Machines EP', durationSec: 198 },
  { title: 'Paper Lanterns', artists: ['Nova & The Drift'], release: 'Paper Lanterns — Single', durationSec: 226 },
  { title: 'Glasswork', artists: ['Iris Vale'], release: 'Halcyon Rooms', durationSec: 243 },
  { title: 'Afterglow Avenue', artists: ['The Quiet Parade'], release: 'Afterglow Avenue — Single', durationSec: 201 },
  { title: 'Slow Tides', artists: ['Mira Solene'], release: 'Low Horizon', durationSec: 257 },
  { title: 'Copper Lights', artists: ['Felix Ardent'], release: 'Night Algebra', durationSec: 233 },
  { title: 'Wildflower Static', artists: ['June Harbour'], release: 'Wildflower Static — Single', durationSec: 189 },
  { title: 'Silver Motel', artists: ['Ray Calloway'], release: 'Motel Blue', durationSec: 220 },
  { title: 'Echo Park', artists: ['Delphine'], release: 'Echo Park — Single', durationSec: 208 },
  { title: 'Marble Halls', artists: ['Orion Blue'], release: 'Violet Architecture', durationSec: 265 },
  { title: 'Fever Dream', artists: ['Lola Vex'], release: 'Fever Dream — Single', durationSec: 195 },
  { title: 'Golden Hour Loop', artists: ['Sol & Lune'], release: 'Daybreak Tapes', durationSec: 236 },
  { title: 'City of Sleep', artists: ['The Night Owls'], release: 'Insomnia', durationSec: 248 },
  { title: 'Cherry Bomb', artists: ['Rubi Red'], release: 'Cherry Bomb — Single', durationSec: 186 },
  { title: 'Low Orbit', artists: ['Kei Nakamura'], release: 'Orbital', durationSec: 271 },
  { title: 'Rooftop Confessions', artists: ['Mila Hart'], release: 'Honest Hours', durationSec: 212 },
  { title: 'Static Hearts', artists: ['Violet Static'], release: 'Transmission', durationSec: 224 },
  { title: 'Moonlit Drive', artists: ['Dex Marlowe'], release: 'Late Nights', durationSec: 239 },
  { title: 'Honey & Smoke', artists: ['Cleo Vance'], release: 'Honey & Smoke — Single', durationSec: 203 },
];

/** Детерминированный выбор по запросу: одинаковый запрос всегда даёт одинаковый список. */
export async function searchSongs(query: string, count?: number): Promise<Song[]> {
  let h = 0;
  for (let i = 0; i < query.length; i++) h = (h * 31 + query.charCodeAt(i)) >>> 0;
  const pool = CATALOG.slice();
  const out: Omit<Song, 'id'>[] = [];
  const n = Math.min(count || songsPerReply(), pool.length);
  for (let i = 0; i < n; i++) {
    h = (h * 1103515245 + 12345) >>> 0;
    out.push(pool.splice(h % pool.length, 1)[0]);
  }
  return out.map((song) => ({
    id: 'song_' + song.title.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
    title: song.title,
    artists: song.artists,
    release: song.release,
    durationSec: song.durationSec,
  }));
}
