/** Всплывающее уведомление внизу экрана. */

import { memo } from 'react';
import { useUI } from '../../context/UIContext';

export const Toast = memo(function Toast() {
  const { toast } = useUI();
  return <div className={`toast${toast ? ' show' : ''}`}>{toast?.text ?? ''}</div>;
});
