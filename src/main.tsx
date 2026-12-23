import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

// Стили в порядке каскада исходного файла: токены → база → скин → лендинг →
// плеер → коллекция → оверлеи → патч-слои → мелкие дополнения React-версии.
import './styles/variables.css';
import './styles/base.css';
import './styles/skin.css';
import './styles/landing.css';
import './styles/player.css';
import './styles/collection.css';
import './styles/overlays.css';
import './styles/patches.css';
import './styles/app.css';

import App from './App';
import { initTheme } from './services/theme';

initTheme();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
