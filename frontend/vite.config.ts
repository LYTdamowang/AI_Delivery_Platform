import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@tanstack/react-query': path.resolve(__dirname, 'src/lib/query.tsx'),
      'react-router-dom': path.resolve(__dirname, 'src/lib/router.tsx'),
      'lucide-react': path.resolve(__dirname, 'src/lib/icons.tsx'),
    },
  },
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
