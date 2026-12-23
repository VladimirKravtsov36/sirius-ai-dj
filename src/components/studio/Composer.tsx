/**
 * Композер чата: поле ввода, скрепка (аудиофайл), отправка.
 * Выбранный файл живёт в ChatFlowContext — чип отображается над полем.
 */

import { memo, useRef, useState, type FormEvent } from 'react';
import { useChatFlow } from '../../context/ChatFlowContext';
import { IconPaperclip, IconSend } from '../ui/icons';
import { fmtSize } from '../../utils/format';

export const Composer = memo(function Composer() {
  const { sendPrompt, attachedFile, setAttachedFile } = useChatFlow();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const value = text;
    setBusy(true);
    try {
      await sendPrompt(value);
      // Поле очищается только после успешной отправки; если диджей занят,
      // текст остаётся (как поведение исходника для файла).
      setText('');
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
        placeholder="Опишите, какой микс вы хотите..."
        aria-label="Опишите свой микс"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <button className="send" aria-label="Отправить" type="submit" disabled={busy}>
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
