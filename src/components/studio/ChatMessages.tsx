/**
 * Окно сообщений: приветствие + история активного чата.
 * Строки обёрнуты в memo и получают примитивные пропсы — при печати
 * перерисовывается только новое сообщение.
 */

import { memo, useEffect, useRef } from 'react';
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
import type { AudioAttachment, ChatMessage, DJStage, Song } from '../../types';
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
  }, [activeId, chat?.messages.length, stage]);

  return (
    <div className="messages" id="messages" ref={boxRef}>
      <div className="msg bot">
        <div className="bubble">
          <span>{GREETING}</span>
        </div>
      </div>
      {chat?.messages.map((message) => (
        <MessageRow key={message.id} message={message} />
      ))}
      {stage && <DJStatusBubble stage={stage} />}
    </div>
  );
});

/** Статус диджея прямо в чате: «Думаю…» → «Ищу треки…». */
const DJStatusBubble = memo(function DJStatusBubble({ stage }: { stage: DJStage }) {
  return (
    <div className="msg bot">
      <div className="bubble">
        <span className="dj-status">
          <span className="dj-status-dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          {stage === 'thinking' ? 'Думаю…' : 'Ищу треки…'}
        </span>
      </div>
    </div>
  );
});

const MessageRow = memo(function MessageRow({ message }: { message: ChatMessage }) {
  const isBot = message.role === 'bot';
  return (
    <div className={`msg ${isBot ? 'bot' : 'user'}`}>
      <div className="bubble">
        <span className="bubble-text">{message.text}</span>
        {message.audio && <AudioCard audio={message.audio} msgId={message.id} />}
        {isBot && message.mixId && <MixChip mixId={message.mixId} />}
        {isBot && message.songs && <SongList songs={message.songs} />}
      </div>
    </div>
  );
});

/** Микс в ответе диджея: клик ставит его в общий плеер. */
const MixChip = memo(function MixChip({ mixId }: { mixId: string }) {
  const { playing, currentMix, playMixFromChat } = usePlayerCore();
  const mix = chatStore.getMix(mixId);
  if (!mix) return null;
  const isPlaying = playing && currentMix?.id === mix.id;
  return (
    <button
      type="button"
      className={`mix-chip${isPlaying ? ' playing' : ''}`}
      title={`Слушать «${mix.name}»`}
      onClick={() => playMixFromChat(mix)}
    >
      ♫ {mix.name}
    </button>
  );
});

/** Список рекомендованных песен. После выбора удаляется из сообщения навсегда. */
const SongList = memo(function SongList({ songs }: { songs: Song[] }) {
  const { pickSong } = useChatFlow();
  return (
    <div className="song-list" role="list" aria-label="Предложенные песни">
      {songs.map((song, i) => {
        const meta = [
          song.artists.length ? 'Исполнитель: ' + song.artists.join(', ') : null,
          song.release ? 'Релиз: ' + song.release : null,
          formatDuration(song.durationSec) ? 'Длительность: ' + formatDuration(song.durationSec) : null,
        ]
          .filter(Boolean)
          .join('  ·  ');
        return (
          <button
            key={song.id}
            type="button"
            className="song-row"
            role="listitem"
            onClick={() => pickSong(song)}
          >
            <span className="song-num">{i + 1}</span>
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
