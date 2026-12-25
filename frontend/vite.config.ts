import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 18901,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:18900',
        changeOrigin: true,
      },
    },
  },
});
