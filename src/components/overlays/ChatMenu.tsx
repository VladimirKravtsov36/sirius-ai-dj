/**
 * Контекстное меню чата: переименовать / создать копию / удалить.
 * Закрывается по клику мимо меню (кроме кнопки-якоря), Escape и resize.
 */

import { memo, useEffect } from 'react';
import { useChatFlow } from '../../context/ChatFlowContext';
import { useUI } from '../../context/UIContext';
import { chatStore } from '../../hooks/useChatStore';
import { rememberAudioUrl, resolveAudioSrc } from '../../services/audioPlayer';
import { IconCopy, IconRename, IconTrash } from '../ui/icons';

export const ChatMenu = memo(function ChatMenu() {
  const ui = useUI();
  const { deleteChat } = useChatFlow();
  const menu = ui.chatMenu;

  // Клик мимо меню закрывает его; клик по кнопке-якорю обрабатывается отдельно.
  useEffect(() => {
    if (!menu) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as HTMLElement;
      if (!target.closest('#chatMenu,.chat-menu-btn')) ui.closeChatMenu();
    };
    const onResize = () => ui.closeChatMenu();
    document.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('resize', onResize);
    };
  }, [menu, ui]);

  // Escape закрывает меню и отменяет переименование (как в исходнике).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (ui.chatMenu) ui.closeChatMenu();
      if (ui.renamingChatId) ui.startRename(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [ui]);

  if (!menu) return null;

  const chat = chatStore.getChat(menu.chatId);

  const onAction = (action: string) => {
    ui.closeChatMenu();
    if (!chat) return;
    if (action === 'rename') {
      ui.startRename(chat.id);
    } else if (action === 'copy') {
      const copy = chatStore.copyChat(chat.id);
      if (copy) {
        // Большие вложения (ObjectURL живут только в сессии) переезжают на
        // новые id сообщений копии — доступ к ним сохраняется.
        chat.messages.forEach((src, i) => {
          const copiedMessage = copy.messages[i];
          if (src.audio && !src.audio.data && copiedMessage) {
            const url = resolveAudioSrc(src.id, null);
            if (url) rememberAudioUrl(copiedMessage.id, url);
          }
        });
        ui.notify(`Копия создана: «${copy.title}»`);
      }
    } else if (action === 'delete') {
      void ui.confirm(chat.title).then((ok) => {
        if (ok) {
          deleteChat(chat.id); // отменяет отложенный ответ и освобождает аудио чата
          ui.notify('Чат удалён');
        }
      });
    }
  };

  return (
    <div
      className="chat-menu open"
      id="chatMenu"
      role="menu"
      aria-label="Действия с чатом"
      style={{ left: menu.x, top: menu.y }}
    >
      <button type="button" data-action="rename" role="menuitem" onClick={() => onAction('rename')}>
        <IconRename />
        Переименовать
      </button>
      <button type="button" data-action="copy" role="menuitem" onClick={() => onAction('copy')}>
        <IconCopy />
        Создать копию
      </button>
      <button
        type="button"
        data-action="delete"
        role="menuitem"
        className="danger"
        onClick={() => onAction('delete')}
      >
        <IconTrash />
        Удалить
      </button>
    </div>
  );
});
