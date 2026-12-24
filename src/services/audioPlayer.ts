/**
 * Единый Audio-объект для прикреплённых аудиофайлов в чате.
 * Живёт вне React, поэтому перерендеры не создают дублирующих аудиопотоков:
 * компоненты подписываются на снимок состояния и отрисовывают иконку/прогресс.
 */

export interface ChatAudioSnapshot {
  /** id сообщения, которое играет сейчас (или играло последним). */
  msgId: string | null;
  playing: boolean;
  /** Прогресс 0..1, обновляется на timeupdate активного файла. */
  progress: number;
}

let audioEl: HTMLAudioElement | null = null;
let activeMsgId: string | null = null;
let progress = 0;

const listeners = new Set<() => void>();
let snapshot: ChatAudioSnapshot = { msgId: null, playing: false, progress: 0 };

function emit() {
  const playing = !!audioEl && !audioEl.paused;
  const next: ChatAudioSnapshot = { msgId: activeMsgId, playing, progress };
  // Новый объект только когда что-то изменилось — лишних рендеров нет.
  if (
    next.msgId !== snapshot.msgId ||
    next.playing !== snapshot.playing ||
    Math.abs(next.progress - snapshot.progress) > 0.001
  ) {
    snapshot = next;
    listeners.forEach((l) => l());
  }
}

function attachEvents(el: HTMLAudioElement) {
  el.addEventListener('timeupdate', () => {
    if (el.duration) progress = Math.min(1, el.currentTime / el.duration);
    emit();
  });
  el.addEventListener('ended', () => {
    progress = 0;
    emit();
  });
  el.addEventListener('pause', emit);
  el.addEventListener('play', emit);
}

/** ObjectURL больших файлов живут только в текущей сессии. */
const objectUrls = new Map<string, string>();

export function rememberAudioUrl(msgId: string, url: string) {
  objectUrls.set(msgId, url);
}

export function getChatAudioSnapshot(): ChatAudioSnapshot {
  return snapshot;
}

export function subscribeChatAudio(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Источник аудио сообщения: сохранённый data URL или сессионный ObjectURL. */
export function resolveAudioSrc(msgId: string, data: string | null): string | null {
  return data || objectUrls.get(msgId) || null;
}

export function toggleChatAudio(msgId: string, src: string | null): void {
  if (!src) return;
  if (activeMsgId === msgId && audioEl) {
    if (audioEl.paused) void audioEl.play().catch(() => {});
    else audioEl.pause();
    emit();
    return;
  }
  if (audioEl) audioEl.pause();
  audioEl = new Audio(src);
  activeMsgId = msgId;
  progress = 0;
  attachEvents(audioEl);
  void audioEl.play().catch(() => {});
  emit();
}

export function isCurrentAudio(msgId: string, snapshotValue: ChatAudioSnapshot): boolean {
  return snapshotValue.msgId === msgId;
}

/**
 * Освобождение аудио удалённого чата: останавливает воспроизведение, если
 * играет вложение из удалённых сообщений, и отзывает ObjectURL, на которые
 * больше не ссылается ни одно сообщение (ссылки копий сохраняются).
 */
export function releaseMessageAudio(msgIds: string[]): void {
  // Играет ли сейчас вложение из удалённых сообщений
  if (audioEl && activeMsgId && msgIds.includes(activeMsgId)) {
    audioEl.pause();
    audioEl = null;
    activeMsgId = null;
    progress = 0;
    emit();
  }

  const releasedUrls = new Set<string>();
  for (const id of msgIds) {
    const url = objectUrls.get(id);
    if (url) releasedUrls.add(url);
    objectUrls.delete(id);
  }
  // URL освобождается, только если ни одно оставшееся сообщение (например,
  // копия чата) больше на него не ссылается.
  const stillUsed = new Set(objectUrls.values());
  for (const url of releasedUrls) {
    if (!stillUsed.has(url)) URL.revokeObjectURL(url);
  }
}
