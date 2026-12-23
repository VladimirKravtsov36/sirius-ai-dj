/** Центральная панель студии: шапка с заголовком чата, сообщения, композер. */

import { memo } from 'react';
import { chatStore, useChatState } from '../../hooks/useChatStore';
import { ChatMessages } from './ChatMessages';
import { Composer } from './Composer';

export const ChatPanel = memo(function ChatPanel() {
  // Подписка на стор: заголовок обновляется при инициализации и переименованиях.
  useChatState();
  const chat = chatStore.getChat(chatStore.getActiveChatId());

  return (
    <section className="panel chat">
      <div className="panel-head ws-head">
        <div>
          <div className="ws-kicker">ЧАТ С ИИ-ДИДЖЕЕМ</div>
          <h2 className="ws-chat-title">{chat ? chat.title : 'RAVIX'}</h2>
        </div>
      </div>
      <ChatMessages />
      <Composer />
    </section>
  );
});
