/**
 * Окно сообщений: приветствие + история активного чата.
 * Строки обёрнуты в memo и получают примитивные пропсы — при печати
 * перерисовывается только новое сообщение.
 */

import { memo, useEffect, useId, useRef, useState } from 'react';
import { useSyncExternalStore } from 'react';
import { useChatFlow } from '../../context/ChatFlowContext';
import { usePlayerCore } from '../../context/PlayerContext';
import { useUI } from '../../context/UIContext';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import {
  getChatAudioSnapshot,
  subscribeChatAudio,
  toggleChatAudio,
  resolveAudioSrc,
} from '../../services/audioPlayer';
import type { AudioAttachment, ChatMessage, DJStage, Song, MixAction, MixDraft, MixTrack } from '../../types';
import { versionId, versionLyrics } from '../../services/ravix';
import { formatDuration } from '../../utils/format';

const GREETING = 'Привет! Добро пожаловать в RAVIX. 🎧 Скажите, какое звучание ищете, — и сделаем что-нибудь классное.';

export const ChatMessages = memo(function ChatMessages() {
  // Подписка на стор: перерисовка при любом изменении данных.
  useChatState();
  const ui = useUI();
  const activeId = chatStore.getActiveChatId();
  const chat = chatStore.getChat(activeId);
  const stage = chat ? ui.pending[chat.id] : undefined;
  const shownChatId = useRef<string | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);

  // Прокрутка вниз при смене чата, новых сообщениях и смене статуса диджея.
  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const chatSwitched = shownChatId.current !== activeId;
    shownChatId.current = activeId;
    box.scrollTop = box.scrollHeight;
    if (chatSwitched) {
      // При смене чата прокручиваем после вставки длинной истории.
      requestAnimationFrame(() => {
        if (boxRef.current) boxRef.current.scrollTop = boxRef.current.scrollHeight;
      });
    }
  }, [activeId, chat?.messages.length, chat?.context?.mixDraft?.token, stage]);

  return (
    <div className="messages" id="messages" ref={boxRef}>
      <div className="msg bot">
        <div className="bubble">
          <span>{GREETING}</span>
        </div>
      </div>
      {chat?.messages.map((message) => (
        <MessageRow key={message.id} message={message} latest={chat.messages[chat.messages.length - 1] === message} />
      ))}
      {chat?.context?.mixDraft && (
        <TransitionCard chatId={chat.id} data={chat.context.mixDraft} busy={!!stage} />
      )}
      {stage && <DJStatusBubble stage={stage} />}
    </div>
  );
});

/** Статус диджея прямо в чате: «Думаю…» → «Ищу треки…». */
const DJStatusBubble = memo(function DJStatusBubble({ stage }: { stage: DJStage }) {
  return (
    <div className="msg bot">
      <div className="bubble">
        <span className="dj-status" role="status">
          <span className="dj-status-dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          {{ crossfading: 'Свожу записи…', thinking: 'Обдумываю запрос…', mixing: 'Ищу треки…', rendering: 'Создаю новую версию…', uploading: 'Обрабатываю аудио…' }[stage]}
        </span>
      </div>
    </div>
  );
});

const MessageRow = memo(function MessageRow({ message, latest }: { message: ChatMessage; latest: boolean }) {
  const isBot = message.role === 'bot';
  return (
    <div className={`msg ${isBot ? 'bot' : 'user'}`}>
      <div className="bubble">
        {!message.mixId && <span className="bubble-text">{message.text}</span>}
        {message.audio && <AudioCard audio={message.audio} msgId={message.id} />}
        {isBot && message.mixId && <MixChip mixId={message.mixId} />}
        {isBot && message.songs && (latest || !message.songs[0]?.choiceNumber) && <SongList songs={message.songs} />}
      </div>
    </div>
  );
});

/** Микс в ответе диджея: клик ставит его в общий плеер. */
const MixChip = memo(function MixChip({ mixId }: { mixId: string }) {
  const { playing, currentMix, togglePlayMix, downloadMix } = usePlayerCore();
  const { startMix } = useChatFlow();
  const ui = useUI();
  useChatState();
  const mix = chatStore.getMix(mixId);
  if (!mix) return null;
  const isPlaying = playing && currentMix?.id === mix.id;
  const audioId = versionId(mix.audioUrl);
  const version = chatStore.listMixes().filter(m => m.chatId === mix.chatId && m.audioUrl)
    .findIndex(m => m.id === mix.id) + 1;
  return (
    <div className="chat-track">
      <button type="button" className="chat-track-main" onClick={() => togglePlayMix(mix)}
        aria-label={(isPlaying ? 'Пауза: ' : 'Слушать: ') + mix.name}>
        <span className="chat-play" aria-hidden="true">{isPlaying ? 'Ⅱ' : '▶'}</span>
        <span className="chat-track-info">
          <strong>{mix.name}</strong>
          <small>{version > 0 && 'Версия ' + version + ' · '}{formatDuration(mix.durationSec) || mix.source}</small>
        </span>
      </button>
      {audioId && <VersionLyrics key={audioId} audioId={audioId} version={version} />}
      {mix.audioUrl && mix.chatId && <button type="button" className="track-transition"
        aria-label="Свести с другим треком" title="Свести с другим треком"
        onClick={() => startMix(mix.chatId!, mix.id)}>⇄</button>}
      <button type="button" className="track-save" aria-pressed={mix.saved}
        title={mix.saved ? 'Убрать из коллекции' : 'Сохранить в коллекцию'}
        aria-label={mix.saved ? 'Убрать из коллекции' : 'Сохранить в коллекцию'}
        onClick={() => {
          chatStore.setMixSaved(mix.id, !mix.saved);
          ui.notify(mix.saved ? 'Убрано из коллекции' : 'Сохранено в коллекцию');
        }}>{mix.saved ? '♥' : '♡'}</button>
      {mix.audioUrl && <button type="button" title="Скачать" aria-label="Скачать" onClick={() => downloadMix(mix)}>↓</button>}
    </div>
  );
});

function VersionLyrics({ audioId, version }: { audioId: string; version: number }) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    versionLyrics(audioId, controller.signal).then(
      result => { if (!controller.signal.aborted) setText(result.lyrics); },
      reason => { if (!controller.signal.aborted) setError(reason.message || 'Не удалось загрузить текст'); },
    );
    return () => controller.abort();
  }, [open, audioId]);

  useEffect(() => {
    if (open && (text || error)) panel.current?.scrollIntoView({ block: 'nearest' });
  }, [open, text, error]);

  return (
    <>
      <button type="button" className="track-lyrics" aria-expanded={open} aria-controls={id}
        aria-label={`Текст версии ${version}`}
        onClick={() => { setText(''); setError(''); setOpen(!open); }}>
        Текст
        <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
          <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        </svg>
      </button>
      {open && <div ref={panel} id={id} className="track-words" role="region"
        aria-label={`Слова версии ${version}`} tabIndex={0}>
        {text || <span role="status">{error || 'Загружаю текст…'}</span>}
      </div>}
    </>
  );
}

/** Список рекомендованных песен. После выбора удаляется из сообщения навсегда. */
const SongList = memo(function SongList({ songs }: { songs: Song[] }) {
  const { pickSong } = useChatFlow();
  const ui = useUI();
  return (
    <div className="song-list" role="group" aria-label="Предложенные песни">
      {songs.map((song, i) => {
        const meta = [song.artists.join(', '), song.release, formatDuration(song.durationSec)]
          .filter(Boolean).join(' · ');
        return (
          <button
            key={song.id}
            type="button"
            className="song-row"
            disabled={!!ui.pending[chatStore.getActiveChatId() ?? ""]}
            onClick={() => pickSong(song)}
          >
            <span className="song-num">{song.choiceNumber ?? i + 1}</span>
            <span className="song-body">
              <span className="song-title">{song.title}</span>
              <span className="song-meta">{meta}</span>
            </span>
            <span className="song-pick" aria-hidden="true">
              ▸
            </span>
          </button>
        );
      })}
    </div>
  );
});

/**
 * Карточка прикреплённого аудио. Подписана на единый Audio-сервис,
 * поэтому активный файл всегда один на всё приложение.
 */
const AudioCard = memo(function AudioCard({ audio, msgId }: { audio: AudioAttachment; msgId: string }) {
  const snapshot = useSyncExternalStore(subscribeChatAudio, getChatAudioSnapshot);
  const src = resolveAudioSrc(msgId, audio.data);
  const isCurrent = snapshot.msgId === msgId && !!src;
  const isPlaying = isCurrent && snapshot.playing;

  if (!src) {
    return (
      <div className="audio-card">
        <button type="button" className="audio-play" disabled aria-label={`Воспроизвести ${audio.name}`}>
          ▶
        </button>
        <div className="audio-body">
          <span className="audio-name" title={audio.name}>
            {audio.name}
          </span>
          <span className="audio-meta">файл не сохранён</span>
        </div>
      </div>
    );
  }

  return (
    <div className={`audio-card${isPlaying ? ' is-playing' : ''}`}>
      <button
        type="button"
        className="audio-play"
        aria-label={(isPlaying ? 'Пауза' : 'Воспроизвести') + ' ' + audio.name}
        onClick={() => toggleChatAudio(msgId, src)}
      >
        {isPlaying ? 'Ⅱ' : '▶'}
      </button>
      <div className="audio-body">
        <span className="audio-name" title={audio.name}>
          {audio.name}
        </span>
        <span className="audio-meta">
          <span>{formatDuration(audio.dur) || '–:––'}</span>
          <span className="audio-bar">
            <i style={{ width: isCurrent ? `${Math.round(snapshot.progress * 100)}%` : '0%' }} />
          </span>
        </span>
      </div>
    </div>
  );
});

function trackMeta(track: MixTrack) {
  return [track.version ? 'Версия ' + track.version : null, formatDuration(track.durationSec), track.chat]
    .filter(Boolean).join(' · ');
}

function TransitionCard({ chatId, data, busy }: { chatId: string; data: MixDraft; busy: boolean }) {
  const { mixAction, draft } = useChatFlow();
  const { files } = draft(chatId);
  const hasFiles = files.length > 0;
  const act = (kind: MixAction['kind'], label: string, index?: number) =>
    mixAction(chatId, { token: data.token, kind, index }, label);
  const ready = data.slot === null && !hasFiles;
  return (
    <div className="msg bot">
      <section className="transition-card" aria-label="Сведение двух треков" aria-busy={busy}>
        <header><strong>Сведение</strong>
          <button type="button" disabled={busy} onClick={() => act('cancel', 'Отмена')}
            aria-label="Отменить сведение" title="Отменить сведение">×</button>
        </header>
        {data.tracks.map((track, i) => {
          const file = files.length === 2 ? files[i] : data.slot === i ? files[0] : undefined;
          if (file) {
            return (
              <div className="transition-track" key={i}>
                <span className="transition-index">{i + 1}</span>
                <span><strong>{file.name}</strong><small>К отправке</small></span>
                <span aria-hidden="true">✓</span>
              </div>
            );
          }
          return (
            <button type="button" key={i} className="transition-track" disabled={busy || hasFiles}
              onClick={() => track
                ? act('replace', i === 0 ? 'Заменить первый трек' : 'Заменить второй трек', i)
                : document.getElementById('chat-audio-input')?.click()}
              aria-label={(track ? 'Заменить' : 'Прикрепить') + (i ? ' второй трек' : ' первый трек')}>
              <span className="transition-index">{i + 1}</span>
              <span><strong>{track?.title || (i ? 'Второй трек' : 'Первый трек')}</strong>
                <small>{track ? trackMeta(track) : 'Прикрепить аудио'}</small>
              </span>
              <span aria-hidden="true">{track ? '↺' : '+'}</span>
            </button>
          );
        })}
        {!hasFiles && <p aria-live="polite">{data.hint}</p>}
        {!hasFiles && data.options.map((option, i) => (
          <button type="button" className="transition-track" key={i} disabled={busy}
            onClick={() => act('pick', option.title + ' · ' + trackMeta(option), i)}>
            <span className="transition-index">{i + 1}</span>
            <span><strong>{option.title}</strong><small>{trackMeta(option)}</small></span>
            <span aria-hidden="true">›</span>
          </button>
        ))}
        <footer>
          {!hasFiles && data.offer && <>
            <button type="button" disabled={busy} onClick={() => act('cancel', 'Оставить как есть')}>Оставить как есть</button>
            <button type="button" className="transition-submit" disabled={busy}
              onClick={() => act('add', 'Добавить второй трек')}>Добавить второй</button>
          </>}
          {ready && <>
            <button type="button" disabled={busy} onClick={() => act('swap', 'Поменять местами')}>⇅ Поменять местами</button>
            <button type="button" className="transition-submit" disabled={busy}
              onClick={() => act('confirm', 'Свести')}>Свести</button>
          </>}
        </footer>
      </section>
    </div>
  );
}
