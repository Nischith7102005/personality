# Persona

A digital human you build from a real person's material — appearance, voice,
way of writing, memories — and then talk to, in a room, out loud.

Not a chatbot with an avatar bolted on. The person is the interface: they fill
the screen, they listen through your microphone, they answer in their own
cadence with their own memories, and they say *"i don't know that"* when the
material does not contain an answer.

```
   ┌───────────────────────────  one screen, one person  ───────────────────────────┐
   │                      the reconstructed human, 75–85% of view                    │
   │                                                                                 │
   │   name · status · session · voice · panel · fullscreen          (top, quiet)     │
   │                                                                                 │
   │                            subtitles, live                                      │
   │                                                                                 │
   │                     ◉ mic     type…                      ⌗ (bottom dock)        │
   └─────────────────────────────────────────────────────────────────────────────────┘
```

Everything it claims to have measured, it measured on your uploads. Everything it
cannot do yet is reported as missing rather than faked.

---

## 1. Run it

### Windows: double-click `start.bat`

One file does the whole installation and then starts the app. It checks Node and
Python, creates `backend\.venv`, installs the server and web requirements, offers
the optional local models, builds one demo persona on a fresh install, starts
both processes and opens the browser:

```
[1/6] node v22.x
[2/6] creating the Python environment, one time ...
[3/6] installing server requirements ...
[4/6] installing web dependencies ...
[5/6] optional models
      install local speech-to-text, faster-whisper - 150 MB plus a 500 MB model [y/N]
      install neural embeddings, sentence-transformers - about 2 GB with torch [y/N]
      ollama found. download a language model, llama3.2, about 2 GB [y/N]
[6/6] starting the engine and the app ...
      open  http://localhost:5173
```

`start.bat all` answers yes to every optional model and installs the lot
unattended — that is the "give me everything" path.

Nothing in step 5 is required — answer `N` to everything and the app still runs;
its capability panel then states exactly which model is missing. It is
idempotent: run it again and the existing venv, `node_modules` and data are
reused. Ctrl-C stops both processes.

Prerequisites it cannot install for you: **Node.js LTS** (nodejs.org) and
**Python 3.11–3.14** (python.org, "Add python.exe to PATH"; 3.12 recommended).
When several Pythons are installed, `start.bat` prefers `py -3.12`, then 3.13,
then 3.11 — the optional ML wheels lag the newest CPython — and recreates
`backend\.venv` if it was built with a different Python than the one selected.
Python 3.14 works for the core server (the pinned `pydantic`/`numpy`/`pillow`
ship cp314 wheels), but anything newer than 3.14 does not: pip would fall back
to compiling those packages from source. Ollama, Piper and voice-clone servers
are external binaries; `start.bat` points at their install pages instead of
pretending to set them up.

### macOS / Linux: one command

```bash
npm install
python3 -m venv backend/.venv
./backend/.venv/bin/pip install -r backend/requirements.txt

npm start                 # engine + web app + demo persona + browser
# or: npm start -- --seed   to force the demo persona on a fresh data dir
```

`npm start` runs `scripts/start.mjs`: it boots the Python engine on `:8787`,
waits for `/api/health`, generates the synthetic fixtures and seeds one demo
persona if the roster is empty, starts Vite with a same-origin `/api` proxy,
waits for the page to answer, opens the browser, and shuts both processes down
on Ctrl-C. `PERSONA_NO_OPEN=1` suppresses the browser, `PERSONA_API_PORT` /
`PERSONA_WEB_PORT` move the ports. There is no `localhost` reference in browser
code — the app only ever calls relative `/api/*`.

Manual seeding, if you want it:

```bash
./backend/.venv/bin/python scripts/make_fixtures.py   # synthetic journal, chat export, portrait, 6 s recording
./backend/.venv/bin/python scripts/seed_demo.py       # uploads them, runs the real pipeline
```

Otherwise build your own through the 6-step forge: **name & consent → appearance
→ voice → written material → forge → review**.

Other commands:

| command | what it does |
| --- | --- |
| `npm run dev` | web app only (engine must already run: `npm run api`) |
| `npm run api` | engine only, `0.0.0.0:8787`, OpenAPI at `/docs` |
| `npm run build` | typecheck + production bundle into `dist/` |
| `npm start -- --prod` | engine + built bundle via `vite preview` |
| `npm run test:e2e` | 29-step end-to-end test against a running engine |
| `npm run typecheck` | `tsc --noEmit` over `src/` |

---

## 2. What exists

### The room (main screen)

- **Presence, not a portrait.** A Three.js human built from displaced geometry —
  jaw taper, brow ridge, nasal ridge and tip, cheekbones, sockets, chin — with a
  face rig that rebuilds mouth and brow regions per frame. Breathing, blinking
  with saccades, micro-idle, parallax, weight shifts. The palette, hair, build
  and clothing come from the measured photo analysis (`avatar.spec`).
- **States drive animation**: listening, thinking, speaking, plus emotion targets
  (warm, curious, serious, laughing, surprised, sad, confused, explaining) and
  gestures (wave, nod, shake, shrug, think, explain, palms).
- **Lip-sync from real data**: the server returns a viseme timeline for the exact
  reply; in neural-TTS mode the live WebAudio amplitude envelope modulates it.
- **GLB / GLTF / VRM import** with ARKit blendshape matching (`jawOpen`,
  `mouthFunnel`, `mouthPucker`, `viseme_*`, `eyeBlink*`, `browInnerUp`, …). If a
  model has no morph targets, the procedural mouth keeps working.
- **Barge-in.** Talk over them and the sentence dies mid-word: fetch aborted,
  `speechSynthesis.cancel()`, engine speech cleared, mic stays hot.
- **Mic-first.** Adaptive noise-floor VAD (speech at ~2.8× floor, 950 ms
  hangover), browser recognition as the real-time path, server-side
  transcription as the installed path. Typing is the fallback, not the default.
- **Hidden side panel** (system/character icon, top right): memories (search,
  add, delete), full personality profile with evidence, conversation history and
  transcripts, live diagnostics, fidelity report.
- **Session persistence.** Every turn is written to SQLite; leaving the room
  consolidates the session into long-term memory.

### The forge (onboarding)

Six steps, each backed by real work — no progress bars that lie:

1. **Identity & consent** — name, pronouns, one-sentence description, and an
   explicit authored consent statement. No consent, no persona (`403`).
2. **Appearance** — drag-and-drop photographs. Real analysis: skin/hair/eye/lip
   colours from pixel clustering, face box detection, face width-to-height ratio
   → avatar proportions. Runs as a job with per-stage progress.
3. **Voice** — audio or video. Transcription, noise floor, speaker stats (pitch,
   jitter, shimmer, syllable rate, pauses, brightness, formants), speaker
   embedding stored in a separate table, prosody plan for TTS.
4. **Written material** — documents, chat exports (WhatsApp/Telegram/text),
   PDFs, docx, journals, notes.
5. **Forge** — extraction → evidence → profile → memories → avatar spec, with
   the live job list showing each stage, its progress and its error text.
6. **Review** — every extracted fact with source, excerpt, confidence,
   explicit-vs-inferred basis and extractor; edit confidence, add facts, delete
   wrong ones, rebuild.

### The engine

FastAPI + SQLite, entirely local by default. Providers are detected at runtime
and reported honestly in `/api/system`:

| layer | wired up | detected here |
| --- | --- | --- |
| LLM | Ollama, OpenAI-compatible (vLLM/LM Studio/OpenRouter/OpenAI), llama.cpp, or grounded composer | none → grounded |
| TTS | clone server over HTTP (GPT-SoVITS / XTTS-style / OpenVoice server), Piper, browser speech synthesis | system (browser) |
| ASR | faster-whisper (local), HTTP whisper server, browser recognition | browser |
| Embeddings | sentence-transformers, or a deterministic hashing TF-IDF embedder | hashing:tfidf-384 |

The **grounded composer** is not a stub: with no LLM installed it retrieves the
best memories, composes an answer from them in the person's measured style
(target length, formality, phrases, emoji rate, question rate), and refuses
questions the material cannot answer.

---

## 3. Architecture

```
src/
  App.tsx            shell + routing (home / forge / room), system state
  screens/Home.tsx   landing: hero stage, roster of people, capability strip
  screens/Forge.tsx  6-step onboarding, uploads, job rail, review, enter
  screens/Talk.tsx   the room: stage, subtitles, mic, dock, side panel
  avatar/
    geometry.ts      procedural head/eyes/hair/body, face rig, textures
    engine.ts        scene, lights, states, emotions, gestures, visemes, GLB
  audio/
    input.ts         VAD + MediaRecorder + recognition + /transcribe fallback
    output.ts        WebAudio playback (amplitude) or system voice (prosody)
  components/        AvatarStage, SidePanel, ReviewPanel, UploadDrop, JobsPanel
  api.ts             typed client, SSE streams, XHR upload progress

backend/app/
  main.py            app factory, CORS, static media, startup self-check
  api.py             every REST route (see §6)
  pipeline.py        job stages: text, chat, audio, video, image, avatar, profile
  extract/           text, chats, audio, images, video readers
  brain/
    responder.py     retrieval → grounded or model reply, barge-in friendly
    prompt.py        system prompt, style rules, banned stock phrases, postprocess
    persona.py       evidence → profile (identity, traits, communication, voice)
    memory.py        short/long term, embeddings, retrieval, summarisation
    embedding.py     sentence-transformers or hashing TF-IDF, 384 dims
    fidelity.py      retrieval / style / grounding / voice scoring
    providers.py     LLM provider detection + streaming
  speech/
    tts.py           provider chain, prosody plan, viseme timeline, audio
    asr.py           whisper / HTTP / browser capability reporting
    visemes.py       text → timed viseme frames
  jobs.py            queue, stages, progress, retries, SSE
  hardware.py        GPU/VRAM/RAM detection, profiles, resource budget
  security.py        consent, tokens, encrypted key storage, private media
  db.py              SQLite schema + helpers
```

Design rules enforced in code:

- **RAG, never the whole corpus.** Retrieval is top-k over memory vectors plus
  lexical scoring; only those memories enter the prompt. `prompt.py` carries the
  grounding contract and the banned-phrase list ("as an AI", "I'm just a
  language model", "How can I assist you today", …).
- **No invented autobiography.** The composer only states memories it retrieved;
  below the claim threshold it refuses. `fidelity.grounding_rate` measures this.
- **Ingestion never blocks conversation.** Jobs run in a worker with
  `MAX_CONCURRENT_JOBS=1`; chat is on the request path.
- **One heavy model at a time.** `hardware.py` reports a resident set and a
  budget; the diagnostics panel shows `residentMb / budgetMb` and the active task.

---

## 4. Voice: what was benchmarked, what was not

The brief asked for a GPT-SoVITS / OpenVoice / Phonon / Silencio-2 comparison.
**No benchmark was run here** — this container has no GPU, no CUDA, 2 vCPU and
3.9 GB RAM, and none of those projects is installed. Numbers below are from
their published documentation and common reports, and are marked as such.

| engine | clone quality | VRAM | latency | licence | verdict for this project |
| --- | --- | --- | --- | --- | --- |
| **GPT-SoVITS** | best zero/few-shot similarity of the four; 1 min fine-tune gets very close | 4–8 GB with 1 min reference; <4 GB only tiny configs | ~0.5–2 s for a sentence on a modern GPU, slower on CPU | MIT (check vendored model weights) | **default recommendation** when a GPU is available: nearest timbre match, tolerable latency |
| **OpenVoice** | good timbre transfer, tone colour cloning; prosody less faithful | 4–6 GB | ~0.3–1 s | MIT (V2) | best fallback when VRAM is tight; wire through the same HTTP contract |
| **Phonon** | strong for Indian-English / multilingual; limited public weights | 6–8 GB | ~1 s+ | commercial / research terms | interesting for the accent work, licence needs review before shipping |
| **Silencio-2** | voice conversion rather than TTS-first; needs a source recording | 4–8 GB | real-time-ish streaming | research licence | wrong shape for a reply engine unless paired with a TTS front end |
| **Piper** | fixed downloaded voice — *not a clone* | CPU | ~50–200 ms | MIT / per-model | shipped as the local option: honest, fast, wrong timbre |
| **Browser speechSynthesis** | no clone at all | 0 | ~instant | n/a | what actually runs here: measured rate/pitch only |

What the app does about that: the engine treats any OpenAI-style `/tts` server
as `PERSONA_TTS_URL` (GPT-SoVITS, XTTS, OpenVoice wrappers all expose this
shape), uses `PERSONA_PIPER_BIN/MODEL` for Piper, and otherwise falls back to the
system voice **and says so** — in the API (`mode: "script"`), in the caption,
and in the diagnostics panel. It never claims the browser voice is the person.

Voice pipeline that *is* implemented: noise-floor estimation, silence trimming,
segmentation, transcription, speaker stats, prosody plan (rate/pitch/volume per
phrase), emotion styles, viseme timeline, streaming chunked playback, instant
interruption, and consent gating on every voice profile.

---

## 5. Memory model

- **Short term** — the active conversation's turns, verbatim, used for
  continuity ("we were talking about that").
- **Long term** — memory rows (`episode`, `preference`, `relationship`, `fact`,
  `document`, `user_fact`, `summary`) with importance, source, embedding,
  created/last-used timestamps and access counts.
- **Consolidation** — leaving a conversation summarises it into one memory;
  related memories are deduplicated by similarity.
- **Retrieval** — hybrid: cosine over embeddings + lexical overlap + importance +
  recency, deduplicated, top-k into the prompt.
- **Control** — every memory is inspectable, searchable, editable and deletable
  from the side panel; deleting a memory removes its vector too.

Recall is only claimed when retrieval crosses `MEMORY_CLAIM_THRESHOLD`; otherwise
the line is *"i don't know that. you haven't told me."*

---

## 6. API

38 routes under `/api`. The ones that matter:

```
GET    /system                     hardware, capabilities, profiles
GET    /system/diagnostics         VRAM, RAM, resident models, latencies, RSS
GET    /asr                        which transcription backend is live

POST   /persons                    create (consent statement required)
GET    /persons                    roster
GET    /persons/{id}               person + profile + assets + memory digest
DELETE /persons/{id}               delete person, media, memories, voice

POST   /persons/{id}/assets        upload (text/audio/video/image/model)
GET    /persons/{id}/jobs          job list + counts + active stage
POST   /jobs/{id}/retry            retry a failed stage
GET    /persons/{id}/jobs/stream   SSE job progress

GET    /persons/{id}/profile       profile + evidence + versions
POST   /persons/{id}/profile/rebuild
POST   /persons/{id}/evidence      add a fact manually
PATCH  /evidence/{id}              fix confidence / text
DELETE /evidence/{id}

GET    /persons/{id}/memories      list     (+ /search?q=)
POST   /persons/{id}/memories      add      (+ PATCH/DELETE by id)

GET    /persons/{id}/avatar        measured spec + imported model URL
POST   /persons/{id}/conversations
GET    /persons/{id}/greeting      opening line in their style
POST   /persons/{id}/chat/stream   SSE: meta → delta… → done
POST   /persons/{id}/speak         audio (base64) or script + visemes
POST   /persons/{id}/transcribe    server-side ASR (501 with instructions if absent)
GET    /persons/{id}/fidelity      measured report
POST   /persons/{id}/fidelity      run it now
```

SSE `done` frame: `text`, `conversationId`, `provider`, `model`, `intent`,
`memories` (the exact memories used), `visemes`, `style`, `latencyMs`.

---

## 7. Hardware

`auto` picks a profile from detected VRAM/RAM; override with
`PERSONA_HARDWARE_PROFILE=performance|balanced|compatibility`.

| profile | target | behaviour |
| --- | --- | --- |
| PERFORMANCE | 8 GB VRAM / 16 GB RAM | high-quality geometry, imported GLB, neural TTS + LLM permitted |
| BALANCED | 4–8 GB VRAM | medium geometry, one heavy model resident at a time |
| COMPATIBILITY | no GPU / <4 GB VRAM | low geometry, browser or Piper TTS, grounded replies, no vision models |

Measured on the machine this was built and tested on (2 vCPU Xeon @2.60 GHz,
3939 MB RAM, 0 MB VRAM — the *worst* case, deliberately):

- engine startup → ready: **~2.5 s**; server RSS **86 MB**
- grounded chat reply, server-side: **1.8–4.2 ms** (retrieval + compose; an LLM
  adds hundreds of ms to seconds — that latency is reported per turn, not hidden)
- `/speak` plan + 19-frame viseme timeline: **~2.5 ms**
- production bundle: 867 kB JS (236 kB gzip), 42 kB CSS, build ~3.6 s
- ingestion: 4 assets (journal, chat export, 6 s wav, jpg) → 19 evidence facts,
  24 memories, voice stats, avatar spec — ~9 s end to end
- fidelity composite on that data: **0.488** (retrieval top-3 0.917, style length
  0.205, vocabulary 0.23, grounding 0.6)

The low style numbers are real and left visible: six seconds of speech and a few
hundred words of chat are not enough to reproduce someone's cadence. The drawing
of the avatar is likewise *not* a photoreal reconstruction — see §9.

---

## 8. Fidelity testing

`backend/app/brain/fidelity.py` scores what can be measured:

| metric | how |
| --- | --- |
| retrieval top-3 | probe questions generated from stored memories; is the right memory in the top 3 |
| style length | reply length vs measured target words |
| vocabulary | overlap with the person's characteristic vocabulary |
| grounding | share of factual claims traceable to evidence |
| voice consistency | distance between the request prosody plan and the measured stats |
| composite | weighted mean of the above |

Everything subjective — *does it sound like them*, *is the face right* — is
returned as `"requires human rating"` with an empty form. The panel says so
rather than printing a number nobody measured.

---

## 9. Limits, stated plainly

- **One photograph is not a person.** The pipeline measures colour and
  proportions and builds a stylised 3D human. It is a reconstruction, not a
  scan. Import a GLB/VRM (with blendshapes) for a real likeness.
- **Voice cloning needs an external model.** Nothing in this repo clones a voice
  locally. Without `PERSONA_TTS_URL` or Piper you get the system voice with
  measured rate/pitch — labelled as such everywhere.
- **No local ASR installed here.** Real-time speech goes through the browser's
  recognizer (vendor cloud in most browsers — the UI says "browser speech
  recognition", never "local"). Install `faster-whisper` or set `PERSONA_ASR_URL`
  for on-device transcription.
- **No LLM installed here.** Replies come from the grounded composer. Install
  Ollama (`ollama pull llama3.2`) or point `PERSONA_OPENAI_BASE_URL` at a local
  server for fluent generation; the style contract and refusal rules apply either
  way.
- **Small data is small data.** 19 facts and 6 seconds of audio produce a thin
  persona; fidelity numbers show it instead of hiding it.
- **Cloud mode is opt-in only.** The only paths that leave the machine are an
  explicitly configured OpenAI-compatible endpoint and the browser's own speech
  APIs; both are named in the UI. Nothing uploads silently.
- **Not benchmarked here**: GPT-SoVITS / OpenVoice / Phonon / Silencio-2 (§4),
  and no GPU was available to measure VRAM behaviour under load.
- **Not persona-verified by a human yet.** The measured metrics pass; the
  "would their friends recognise them" test needs people, and the report says so.

---

## 10. Consent, privacy, security

- Creating a persona requires a consent statement and the consenting party's
  name; it is stored with a timestamp and shown on the person.
- Voice profiles additionally require `consent: true` on the request (`403`
  otherwise).
- Uploads live in a private data dir (`backend/data/`, git-ignored), served only
  through authenticated API routes — never as static files.
- API keys are encrypted at rest (`security.py`, machine-derived key) and never
  returned by any endpoint; `hasKey` is a boolean.
- Optional bearer token / `X-Persona-Token` for network exposure; TLS terminates
  at your proxy.
- Deleting a person deletes assets, derived media, memories, evidence, voice
  profiles, conversations and embeddings. Individual media and memories are
  deletable separately.
- The UI states in the room and on every persona that it is an AI reconstruction
  of a real person, built from uploaded material.

---

## 11. Testing

```bash
npm run test:e2e     # 29 checks
```

Creates a person, uploads four fixtures, waits for the real jobs, then asserts:
health, capabilities, consent, job completion, evidence extraction, memory
retrieval, greeting, chat streaming, refusal on unknown recall, speech plan and
viseme count, memory persistence, deletion, and the fidelity report.

Current result on this machine: **29 passed, 0 failed**. Fidelity composite
0.488; unknown-recall reply *"i don't know that. you haven't told me."*

The UI was typechecked (`tsc --noEmit`), built, and served through the Vite
proxy on this machine; every endpoint it calls was exercised against the live
engine. **Pixel-level rendering was not verified here** — this container has no
browser and no GPU, so the Three.js output and the layout have not been seen by
a human yet. Open the preview and judge it.

---

## 12. Assets & licence

All avatars, environments, icons and textures are generated in code
(procedural geometry, canvas textures, CSS) or come from `lucide-react` (ISC).
No Cyberpunk 2077 characters, voices, logos or assets are reproduced; that
reference is mood only. Fixtures are synthetic and labelled as such.

Code in this repository: MIT.
