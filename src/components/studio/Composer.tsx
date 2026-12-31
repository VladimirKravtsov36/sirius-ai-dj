/**
 * Композер чата: поле ввода, скрепка (аудиофайл), отправка.
 *
 * Черновик (текст + вложение) хранится по chatId: у каждого чата свой,
 * поэтому переключение чатов не переносит текст и файл между ними.
 * Поле и вложение очищаются ТОЛЬКО после принятия сообщения (sendPrompt
 * вернул true). Пока диджей отвечает, Enter и кнопка не стирают черновик.
 */

import { memo, useRef, useState, type FormEvent } from 'react';
import { useChatFlow } from '../../context/ChatFlowContext';
import { useUI } from '../../context/UIContext';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import { IconPaperclip, IconSend } from '../ui/icons';
import { fmtSize } from '../../utils/format';

export const Composer = memo(function Composer() {
  const { sendPrompt, draft, setDraftText, setDraftFiles } = useChatFlow();
  const ui = useUI();
  // Подписка на стор: занятость и активный чат пересчитываются вовремя.
  useChatState();
  const [busy, setBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const chatId = chatStore.getActiveChatId() ?? '';
  const { text, files } = draft(chatId);
  const mix = chatStore.getChat(chatId)?.context?.mixDraft;
  // Один трек уже мог прийти в предыдущем сообщении или из плеера.
  const pairReady = files.length === 2 ||
    (files.length === 1 && mix?.slot != null && !!mix.tracks[1 - mix.slot]);

  const djBusy = !!(chatId && ui.pending[chatId]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !chatId) return;
    setBusy(true);
    try {
      await sendPrompt(chatId); // черновик чистит контекст при принятии
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="composer" onSubmit={submit}>
      <button
        type="button"
        className="attach"
        title={pairReady ? 'Оба трека выбраны' : 'Прикрепить аудио'}
        disabled={busy || pairReady}
        aria-label="Прикрепить аудио"
        onClick={() => fileInputRef.current?.click()}
      >
        <IconPaperclip />
      </button>
      <input
        id="prompt"
        readOnly={busy && files.length > 0}
        autoComplete="off"
        placeholder={pairReady ? 'Подпись к трекам' : files.length
          ? 'Например: соедини с «Ночная линия»' : djBusy ? 'Напишите следующий запрос…' : 'Опишите, какой микс вы хотите…'}
        aria-label="Опишите свой микс"
        value={text}
        onChange={(e) => setDraftText(chatId, e.target.value)}
      />
      <button
        className={`send${djBusy ? ' is-busy' : ''}`}
        aria-label={djBusy ? 'Диджей отвечает' : 'Отправить'}
        title={djBusy ? 'Диджей отвечает — отправка будет после завершения' : 'Отправить'}
        disabled={busy || djBusy || (!text.trim() && !files.length)}
        type="submit"
      >
        <IconSend />
      </button>
      <input
        id="chat-audio-input"
        ref={fileInputRef}
        type="file"
        multiple
        accept="audio/*,.mp3,.wav,.ogg,.m4a,.flac,.aac"
        hidden
        onChange={(e) => {
          setDraftFiles(chatId, [...files, ...Array.from(e.target.files || [])]);
          e.target.value = ''; // один и тот же файл можно выбрать повторно
        }}
      />
      {files.length > 0 && <div className="draft-audio">
        {files.map((file, index) => (
        <div className="attach-chip" key={index}>
          <span className="attach-ic" aria-hidden="true">
            ♪
          </span>
          <span className="attach-name" title={file.name}>
            {file.name}
          </span>
          <span className="attach-size">{fmtSize(file.size)}</span>
          <button
            type="button"
            className="attach-remove"
            aria-label={"Убрать " + file.name} disabled={busy}
            onClick={() => setDraftFiles(chatId, files.filter((_, n) => n !== index))}
          >
            ✕
          </button>
        </div>
        ))}
        <small role="status">{pairReady
          ? 'Оба трека выбраны. Нажмите «Отправить», чтобы проверить порядок.'
          : 'Добавьте второй файл для сведения'}</small>
      </div>}
    </form>
  );
});
