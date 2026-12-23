/**
 * Логика ИИ-диджея: локальные ответы по контексту одного чата,
 * обращение к бэкенду (если задан VITE_AI_URL) и подготовка вложений.
 */

import type { ChatContextData, DJReply, PreparedAudio, Song } from '../types';
import { aiUrl } from './config';
import { searchSongs } from './songSource';
import { songLabel } from '../utils/format';

/** Длительность демо-микса в секундах. */
export const MIX_DURATION = 154;

let mixCount = 0;

function titleFor(): string {
  const names = [
    'Неоновое послесвечение',
    'Ночь в движении',
    'Бархатная частота',
    'Электрическая грёза',
    'Золотой час в лупе',
    'Огни города и эхо',
  ];
  return names[mixCount++ % names.length];
}

export function normalizeSongs(list: unknown): Song[] {
  return (Array.isArray(list) ? list : [])
    .filter(
      (s): s is Song =>
        !!s &&
        typeof s === 'object' &&
        typeof (s as Song).id === 'string' &&
        !!(s as Song).id &&
        typeof (s as Song).title === 'string' &&
        !!(s as Song).title.trim(),
    )
    .slice(0, 5)
    .map((s) => ({
      id: s.id,
      title: s.title.trim(),
      artists: Array.isArray(s.artists) ? s.artists.filter((a) => typeof a === 'string' && !!a) : [],
      release: typeof s.release === 'string' && s.release ? s.release : null,
      durationSec: Number.isFinite(s.durationSec) ? s.durationSec : null,
    }));
}

interface DJContext {
  messages: { role: 'user' | 'bot'; text: string; audio?: { name: string } }[];
  context: ChatContextData;
}

/** Локальный (демо) ответ диджея строго по контексту одного чата. */
export function composeReply(ctx: DJContext): DJReply {
  const users = ctx.messages.filter((m) => m.role === 'user');
  const lastMsg = ctx.messages[ctx.messages.length - 1];
  const last = lastMsg && lastMsg.role === 'user' ? lastMsg.text : users.length ? users[users.length - 1].text : '';
  const pickedList = ctx.context?.pickedSongs || [];
  const picked = pickedList.length ? pickedList[pickedList.length - 1] : null;
  const lastIsPick = /^Выбрал\(а\) песню:/.test(last);
  // прислали своё аудио — диджей берёт его в работу
  const lastAudio = lastMsg && lastMsg.role === 'user' && lastMsg.audio && /^Аудио:/.test(last);

  if (lastAudio && lastMsg.audio) {
    const base = lastMsg.audio.name.replace(/\.[^.]+$/, '');
    return {
      text: `Послушал ваше аудио «${lastMsg.audio.name}»! 🎧 Скажите, что с ним сделать: изменить темп, добавить бас, сделать клубную версию или ремикс.`,
      mixName: 'Ремикс: ' + base,
      source: 'Ваше аудио: ' + lastMsg.audio.name,
      offerSongs: false,
    };
  }

  // пользователь просит подобрать музыку → диджей предлагает песни; иначе — делает микс по описанию
  const wantsPick =
    !lastIsPick && /песн|трек|посовет|подбери|вариант|выбрат|найди|что послушать|послушать/i.test(last);

  if (lastIsPick && picked) {
    return {
      text: `Работаю с «${picked.title}»${picked.artists.length ? ' — ' + picked.artists.join(', ') : ''}. 🎧 Скажите, что сделать дальше: изменить звучание, добавить другую песню или сделать ремикс.`,
      mixName: 'Ремикс: ' + picked.title,
      source: songLabel(picked),
      offerSongs: false,
    };
  }

  return {
    text: wantsPick
      ? 'Вот несколько песен по вашему запросу. Выберите одну — и я соберу из неё микс.'
      : 'Микс готов! 🎶 Прослушайте его, сохраните или скажите, что бы вы хотели изменить.',
    mixName: titleFor(),
    source: last,
    offerSongs: wantsPick,
  };
}

/** Запрос к бэкенду. Ошибки не перехватываются здесь — вызывающий код падает на локальную логику. */
export async function askBackend(ctx: DJContext): Promise<DJReply> {
  if (!aiUrl) throw new Error('AI backend URL is not configured');
  const res = await fetch(aiUrl, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat: ctx }),
  });
  if (!res.ok) throw new Error('Ошибка сервера: ' + res.status);
  return (await res.json()) as DJReply;
}

/**
 * Подбирает список песен для ответа: из бэкенда либо из каталога по последнему
 * запросу этого чата. Ошибка источника песен не ломает ответ диджея.
 */
export async function resolveSongs(
  reply: DJReply,
  fromBackend: boolean,
  lastUserText: string,
): Promise<Song[]> {
  const needSongs = fromBackend ? Array.isArray(reply.songs) : reply.offerSongs;
  if (!needSongs) return [];
  if (fromBackend) return normalizeSongs(reply.songs);
  try {
    return await searchSongs(lastUserText);
  } catch {
    return [];
  }
}

/**
 * Читает выбранный файл: длительность из метаданных; файлы до 600 КБ
 * сохраняются в переписке целиком (data URL), большие — только метаданные.
 */
export function prepareAudioFile(file: File): Promise<PreparedAudio> {
  const url = URL.createObjectURL(file);

  const durationPromise = new Promise<number | null>((resolve) => {
    const a = new Audio();
    a.preload = 'metadata';
    const timer = setTimeout(() => resolve(null), 4000);
    a.onloadedmetadata = () => {
      clearTimeout(timer);
      resolve(a.duration);
    };
    a.onerror = () => {
      clearTimeout(timer);
      resolve(null);
    };
    a.src = url;
  });

  const dataPromise =
    file.size <= 600 * 1024
      ? new Promise<string | null>((resolve) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result as string);
          reader.onerror = () => resolve(null);
          reader.readAsDataURL(file);
        })
      : Promise.resolve(null);

  return Promise.all([durationPromise, dataPromise]).then(([dur, data]) => ({
    name: file.name,
    size: file.size,
    mime: file.type || 'audio',
    dur: Number.isFinite(dur) ? Math.round(dur as number) : null,
    data,
    url,
  }));
}
