# Persona Studio

A local-first prototype for meeting a personality through a 3D avatar and real-time text chat, with an optional Ollama AI backend.

## Run it

```bash
npm install
npm run dev
```

Open the local Vite URL. To make a production build:

```bash
npm run build
npm run preview
```

## Connect Ollama

The app expects an Ollama `serve` process. By default, the Vite server proxies to `http://127.0.0.1:11434`.

1. Start Ollama and pull a model, for example:

   ```bash
   ollama serve
   ollama pull llama3.2
   ```

2. If Ollama is reachable at a different address from the Vite process, set `OLLAMA_URL` in the shell or in `.env`:

   ```bash
   OLLAMA_URL=http://ollama.internal:11434 npm run dev
   ```

   `.env.example` shows the server-side setting. Restart `npm run dev` after changing it.

3. In the chat panel, choose or type the model name and click the refresh button. The status changes to **Connected** when `/api/tags` succeeds.

The browser only calls same-origin paths such as `/api/ollama/api/chat`. Vite rewrites those requests to Ollama's `/api/chat` and `/api/tags` endpoints on the server. This avoids browser `localhost` calls and CORS problems. Ollama chat responses are streamed as NDJSON into the chat and avatar animation.

If Ollama is offline, the UI shows **Offline** and uses the local rule-based demo response instead. An interrupted stream keeps any partial response; a request that fails before producing text falls back to the demo.

## What is included

- A Three.js avatar with blinking, cursor-aware head movement, lip sync, and wave/think/nod reactions.
- A text-first chat composer with streamed responses and suggested prompts. There is no microphone or voice-chat input.
- Optional browser speech output for the avatar; it can be switched off in the chat footer.
- A personality builder that accepts pasted text or `.txt`, `.md`, and `.json` files (up to 2 MB).
- Local extraction of a name, role, location, interests, traits, and memory notes from the supplied text.
- Ollama model discovery, model selection, connection status, streaming chat, and automatic demo fallback.
- Responsive studio, chat, focus mode, and import dialog.

## Privacy and demo limitations

Personality extraction stays in the browser. When Ollama is connected, the system prompt includes the profile context and recent conversation, and those messages are sent to the configured Ollama server through the proxy. When Ollama is offline, responses are simulated locally.

The avatar is a stylized primitive-based character, not a photorealistic reconstruction. The local personality extractor is a small heuristic demo, not a replacement for a curated personality profile or a production data-consent workflow.
