import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base: './' — относительные пути, чтобы сборку можно было развернуть
// на GitHub Pages / Vercel / Netlify или открыть как статические файлы.
export default defineConfig({
  base: './',
  plugins: [react()],
  // Режим RAVIX (VITE_API_URL=/api в .env.local): /api проксируется на сервер
  // ravix — cookie сессии работает без CORS. Порт берётся из RAVIX_DEV_PORT.
  server: {
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${process.env.RAVIX_DEV_PORT || '8011'}`,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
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
