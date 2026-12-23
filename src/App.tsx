/** Корень приложения: провайдеры + все разделы и оверлеи. */

import { ChatFlowProvider } from './context/ChatFlowContext';
import { PlayerProvider } from './context/PlayerContext';
import { UIProvider } from './context/UIContext';
import { GlobalNav } from './components/GlobalNav';
import { LandingPage } from './pages/LandingPage';
import { StudioPage } from './pages/StudioPage';
import { BottomNav } from './components/overlays/BottomNav';
import { ChatMenu } from './components/overlays/ChatMenu';
import { ConfirmDialog } from './components/overlays/ConfirmDialog';
import { HelpDialog } from './components/overlays/HelpDialog';
import { Toast } from './components/overlays/Toast';

export default function App() {
  return (
    <UIProvider>
      <PlayerProvider>
        <ChatFlowProvider>
          <GlobalNav />
          {/* Разделы смонтированы постоянно — переключение без перерисовки
              состояния чата и плеера, видимость управляет CSS по page-*. */}
          <LandingPage />
          <StudioPage />
          <ChatMenu />
          <Toast />
          <ConfirmDialog />
          <HelpDialog />
          <BottomNav />
        </ChatFlowProvider>
      </PlayerProvider>
    </UIProvider>
  );
}
