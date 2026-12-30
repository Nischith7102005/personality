import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  // The browser only ever talks to same-origin /api/*; Vite forwards it to the
  // Python engine so there are no CORS or localhost issues in preview proxies.
  const apiTarget = env.PERSONA_API_URL || process.env.PERSONA_API_URL || 'http://127.0.0.1:8787';

  return {
    plugins: [react()],
    server: {
      host: '0.0.0.0',
      port: 5173,
      // Arena previews are reached through a generated proxy hostname.
      allowedHosts: true,
      proxy: {
        '/api': {
          target: apiTarget,
          changeOrigin: true,
          // Personality ingestion can take a while; do not cut the socket.
          timeout: 0,
          proxyTimeout: 0,
        },
      },
    },
    preview: {
      host: '0.0.0.0',
      allowedHosts: true,
      proxy: {
        '/api': { target: apiTarget, changeOrigin: true },
      },
    },
    build: {
      target: 'es2020',
      chunkSizeWarningLimit: 1400,
    },
  };
});
