import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'OLLAMA_');
  // This target is server-side only. The browser calls /api/ollama/... and Vite
  // forwards it to the Ollama serve process, avoiding browser localhost/CORS issues.
  const ollamaTarget = env.OLLAMA_URL || process.env.OLLAMA_URL || 'http://127.0.0.1:11434';
  const ollamaProxy = {
    '/api/ollama': {
      target: ollamaTarget,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api\/ollama/, ''),
    },
  };

  return {
    plugins: [react()],
    server: {
      host: '0.0.0.0',
      // Arena previews are reached through a generated proxy hostname.
      allowedHosts: true,
      proxy: ollamaProxy,
    },
    preview: {
      host: '0.0.0.0',
      allowedHosts: true,
      proxy: ollamaProxy,
    },
  };
});
