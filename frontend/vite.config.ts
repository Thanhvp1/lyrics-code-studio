import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:6868',
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: false,
    rollupOptions: {
      input: {
        legacy: path.resolve(__dirname, 'legacy.html'),
        stage_embed: path.resolve(__dirname, 'src/stage_embed.tsx'),
      },
      output: {
        entryFileNames: (chunkInfo) =>
          chunkInfo.name === 'stage_embed' ? 'assets/stage_embed.js' : 'assets/[name]-[hash].js',
      },
    },
  },
});
