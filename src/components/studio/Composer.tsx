/**
 * Композер чата: поле ввода, скрепка (аудиофайл), отправка.
 *
 * Поле и вложение очищаются ТОЛЬКО после принятия сообщения (sendPrompt вернул
 * true). Пока диджей отвечает, Enter и кнопка не стирают черновик — его можно
 * редактировать и отправить, когда ответ завершится. Занятость показывается
 * стилем кнопки и подсказкой в поле.
 */

import { memo, useRef, useState, type FormEvent } from 'react';
import { useChatFlow } from '../../context/ChatFlowContext';
import { useUI } from '../../context/UIContext';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import { IconPaperclip, IconSend } from '../ui/icons';
import { fmtSize } from '../../utils/format';

export const Composer = memo(function Composer() {
  const { sendPrompt, attachedFile, setAttachedFile } = useChatFlow();
  const ui = useUI();
  // Подписка на стор: занятость активного чата должна пересчитываться вовремя.
  useChatState();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const djBusy = (() => {
    const chatId = chatStore.getActiveChatId();
    return !!(chatId && ui.pending[chatId]);
  })();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const value = text;
    setBusy(true);
    try {
      const accepted = await sendPrompt(value);
      if (accepted) setText(''); // чистим только после принятия сообщения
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
        onChange={(e) => setText(e.target.value)}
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
          setAttachedFile(e.target.files?.[0] || null);
          e.target.value = ''; // один и тот же файл можно выбрать повторно
        }}
      />
      {attachedFile && (
        <div className="attach-chip">
          <span className="attach-ic" aria-hidden="true">
            ♪
          </span>
          <span className="attach-name" title={attachedFile.name}>
            {attachedFile.name}
          </span>
          <span className="attach-size">{fmtSize(attachedFile.size)}</span>
          <button
            type="button"
            className="attach-remove"
            aria-label="Убрать файл"
            onClick={() => setAttachedFile(null)}
          >
            ✕
          </button>
        </div>
      )}
    </form>
  );
});
