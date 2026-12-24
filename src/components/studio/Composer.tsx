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
  const { sendPrompt, draft, setDraftText, setDraftFile } = useChatFlow();
  const ui = useUI();
  // Подписка на стор: занятость и активный чат пересчитываются вовремя.
  useChatState();
  const [busy, setBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const chatId = chatStore.getActiveChatId() ?? '';
  const { text, file } = draft(chatId);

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
        title="Прикрепить аудио"
        aria-label="Прикрепить аудио"
        onClick={() => fileInputRef.current?.click()}
      >
        <IconPaperclip />
      </button>
      <input
        id="prompt"
        autoComplete="off"
        placeholder={djBusy ? 'Диджей отвечает — черновик можно отправить позже…' : 'Опишите, какой микс вы хотите...'}
        aria-label="Опишите свой микс"
        value={text}
        onChange={(e) => setDraftText(chatId, e.target.value)}
      />
      <button
        className={`send${djBusy ? ' is-busy' : ''}`}
        aria-label={djBusy ? 'Диджей отвечает' : 'Отправить'}
        title={djBusy ? 'Диджей отвечает — отправка будет после завершения' : 'Отправить'}
        type="submit"
      >
        <IconSend />
      </button>
      <input
        ref={fileInputRef}
        type="file"
        accept="audio/*,.mp3,.wav,.ogg,.m4a,.flac,.aac"
        hidden
        onChange={(e) => {
          setDraftFile(chatId, e.target.files?.[0] || null);
          e.target.value = ''; // один и тот же файл можно выбрать повторно
        }}
      />
      {file && (
        <div className="attach-chip">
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
            aria-label="Убрать файл"
            onClick={() => setDraftFile(chatId, null)}
          >
            ✕
          </button>
        </div>
      )}
    </form>
  );
});
