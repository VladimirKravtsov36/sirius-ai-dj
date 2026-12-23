/**
 * Окно подтверждения действия (удаление чата / удаление из коллекции).
 * Escape — отмена, Enter — подтверждение, клик по затемнению — отмена,
 * фокус по умолчанию на безопасной кнопке «Отменить».
 */

import { memo, useEffect, useRef, useState } from 'react';
import { useUI } from '../../context/UIContext';
import { IconWarning } from '../ui/icons';

export const ConfirmDialog = memo(function ConfirmDialog() {
  const ui = useUI();
  const state = ui.confirmState;
  const [open, setOpen] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const prevFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!state) return;
    prevFocus.current = document.activeElement as HTMLElement | null;
    const frame = requestAnimationFrame(() => setOpen(true));
    const timer = window.setTimeout(() => cancelRef.current?.focus(), 80);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      setOpen(false);
      prevFocus.current?.focus?.();
    };
  }, [state]);

  useEffect(() => {
    if (!state) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        ui.resolveConfirm(false);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        ui.resolveConfirm(true);
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [state, ui]);

  if (!state) return null;

  return (
    <div
      className={`confirm-overlay${open ? ' open' : ''}`}
      onPointerDown={(e) => {
        if (e.target === e.currentTarget) ui.resolveConfirm(false);
      }}
    >
      <div
        className="confirm-card"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirmTitle"
        aria-describedby="confirmDesc"
      >
        <div className="confirm-icon" aria-hidden="true">
          <IconWarning />
        </div>
        <h3 id="confirmTitle">{state.title || 'Удалить чат?'}</h3>
        <p className="confirm-text" id="confirmDesc">
          {state.intro || 'Чат'} <b className="confirm-name">«{state.name}»</b>{' '}
          {state.outro || 'и вся его переписка будут удалены.'}
        </p>
        <div className="confirm-warn">
          <IconWarning />
          <span>{state.warn || 'После удаления историю нельзя будет восстановить.'}</span>
        </div>
        <div className="confirm-actions">
          <button
            ref={cancelRef}
            type="button"
            className="confirm-cancel"
            onClick={() => ui.resolveConfirm(false)}
          >
            Отменить
          </button>
          <button
            type="button"
            className="confirm-delete"
            onClick={() => ui.resolveConfirm(true)}
          >
            {state.yes || 'Удалить навсегда'}
          </button>
        </div>
      </div>
    </div>
  );
});
