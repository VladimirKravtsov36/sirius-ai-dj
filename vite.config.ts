import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base: './' — относительные пути, чтобы сборку можно было развернуть
// на GitHub Pages / Vercel / Netlify или открыть как статические файлы.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    // react/react-dom выделяются в отдельный вендорный чанк:
    // код приложения меняется часто, вендор кэшируется браузером.
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom'],
        },
      },
    },
  },
});
