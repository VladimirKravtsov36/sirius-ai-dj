/**
 * Сайдбар студии: список чатов, поиск, создание, переименование,
 * кнопка справки. На мобильных превращается в выдвижную панель (CSS по
 * body.chats-open), поэтому смена чата закрывает её.
 */

import { memo, useEffect, useMemo, useRef, useState } from 'react';
import { useUI } from '../../context/UIContext';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import type { Chat } from '../../types';
import { IconKebab, IconPlus } from '../ui/icons';

/** Фильтр списка чатов по названию. */
function useMemoChats(chats: Chat[], query: string): Chat[] {
  return useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? chats.filter((c) => c.title.toLowerCase().includes(q)) : chats;
  }, [chats, query]);
}

export const Sidebar = memo(function Sidebar() {
  const state = useChatState();
  const ui = useUI();
  const [query, setQuery] = useState('');

  const activeId = chatStore.getActiveChatId();
  const editingChatId = ui.renamingChatId;

  const chats = useMemoChats(state.chats, query);

  const selectChat = (id: string) => {
    if (id === activeId || editingChatId) return;
    chatStore.selectChat(id);
    if (window.matchMedia('(pointer:fine)').matches) {
      document.getElementById('prompt')?.focus();
    }
    ui.setDrawerOpen(false); // смена чата закрывает мобильную панель
  };

  const startNewChat = () => {
    chatStore.createChat();
    ui.setDrawerOpen(false);
    document.getElementById('prompt')?.focus();
  };

  const openMenu = (chatId: string, anchor: HTMLElement) => {
    ui.openChatMenu(chatId, anchor.getBoundingClientRect());
  };

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-name">RAVIX</span>
      </div>
      <div className="chats">
        <div className="chats-head">
          <div className="nav-label">ЧАТЫ</div>
          <button
            className="new-chat-btn"
            type="button"
            title="Новый чат"
            onClick={startNewChat}
          >
            <IconPlus />
            <span>Новый чат</span>
          </button>
        </div>
        <input
          className="chat-search"
          type="search"
          placeholder="Поиск чатов…"
          aria-label="Поиск чатов"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <ChatList
          chats={chats}
          activeId={activeId}
          pending={ui.pending}
          editingChatId={editingChatId}
          onEdit={ui.startRename}
          onSelect={selectChat}
          onOpenMenu={openMenu}
        />
      </div>
      <div className="side-bottom">
        <button
          type="button"
          className="help-entry"
          aria-haspopup="dialog"
          onClick={() => ui.setHelpOpen(true)}
        >
          <span className="help-entry-q" aria-hidden="true">
            ?
          </span>
          <span className="help-entry-label">
            <b>Помощь</b>
            <small>Как пользоваться RAVIX</small>
          </span>
        </button>
      </div>
    </aside>
  );
});

interface ChatListProps {
  chats: ReturnType<typeof chatStore.getState>['chats'];
  activeId: string | null;
  pending: Record<string, string>;
  editingChatId: string | null;
  onEdit(chatId: string | null): void;
  onSelect(id: string): void;
  onOpenMenu(chatId: string, anchor: HTMLElement): void;
}

const ChatList = memo(function ChatList({
  chats,
  activeId,
  pending,
  editingChatId,
  onEdit,
  onSelect,
  onOpenMenu,
}: ChatListProps) {
  const listRef = useRef<HTMLDivElement>(null);

  // Держим активный чат видимым в списке (как scrollIntoView в исходнике).
  useEffect(() => {
    listRef.current
      ?.querySelector('.chat-item.active')
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [activeId, chats.length]);

  return (
    <div className="chat-list" ref={listRef} role="listbox" aria-label="Список чатов">
      {chats.map((chat) => {
        const busy = !!pending[chat.id];
        if (chat.id === editingChatId) {
          return (
            <ChatRenameRow key={chat.id} chatId={chat.id} title={chat.title} onDone={onEdit} />
          );
        }
        return (
          <div
            key={chat.id}
            className={`chat-item${chat.id === activeId ? ' active' : ''}${busy ? ' busy' : ''}`}
            role="option"
            aria-selected={chat.id === activeId}
            tabIndex={0}
            title={chat.title}
            onClick={(e) => {
              if ((e.target as HTMLElement).closest('.chat-menu-btn')) return;
              onSelect(chat.id);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && e.target === e.currentTarget) onSelect(chat.id);
            }}
          >
            <span className="chat-title">{chat.title}</span>
            <button
              type="button"
              className="chat-menu-btn"
              aria-label="Действия с чатом"
              aria-haspopup="menu"
              onClick={(e) => {
                e.stopPropagation();
                onOpenMenu(chat.id, e.currentTarget);
              }}
            >
              <IconKebab />
            </button>
          </div>
        );
      })}
    </div>
  );
});

/** Inline-переименование: Enter/blur применяет, Escape отменяет. */
function ChatRenameRow({
  chatId,
  title,
  onDone,
}: {
  chatId: string;
  title: string;
  onDone(chatId: string | null): void;
}) {
  const [value, setValue] = useState(title);

  const done = (apply: boolean) => {
    if (apply) chatStore.renameChat(chatId, value);
    onDone(null);
  };

  return (
    <div className="chat-item active">
      <input
        className="chat-rename"
        value={value}
        maxLength={60}
        aria-label="Название чата"
        autoFocus
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            done(true);
          } else if (e.key === 'Escape') {
            e.preventDefault();
            done(false);
          }
        }}
        onBlur={() => done(true)}
      />
    </div>
  );
}
