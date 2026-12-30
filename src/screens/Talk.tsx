import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Brain,
  Expand,
  Loader2,
  Mic,
  MicOff,
  Send,
  Settings2,
  Sparkles,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { api, streamChat } from '../api';
import type { AvatarEngine, AvatarState, Emotion, GestureName, Quality } from '../avatar/engine';
import AvatarStage, { type SpeechCommand } from '../components/AvatarStage';
import SidePanel from '../components/SidePanel';
import { Chip, formatRelative } from '../components/common';
import { SpeechInput } from '../audio/input';
import { VoiceOutput } from '../audio/output';
import type { AvatarSpec, ChatMessage, Person, Profile, SystemInfo, VisemeFrame } from '../types';

// The server reports why it answered; that is what changes the face and the hands.
const EMOTION_BY_INTENT: Record<string, Emotion> = {
  greeting: 'warm',
  thanks: 'warm',
  farewell: 'warm',
  identity: 'warm',
  recall: 'warm',
  feeling: 'warm',
  'about-user': 'curious',
  interests: 'curious',
  'grounded-reflection': 'warm',
  'unknown-answer': 'confused',
  'reality-check': 'serious',
  opinion: 'serious',
  work: 'neutral',
  location: 'neutral',
  'grounded-answer': 'neutral',
  statement: 'neutral',
};

const GESTURE_BY_INTENT: Record<string, GestureName> = {
  greeting: 'wave',
  'unknown-answer': 'shake',
  opinion: 'palms',
  'grounded-answer': 'explain',
  'grounded-reflection': 'explain',
  work: 'explain',
  location: 'explain',
  interests: 'explain',
};

const STATE_LABEL: Record<AvatarState, string> = {
  idle: 'present',
  listening: 'listening',
  thinking: 'thinking',
  speaking: 'speaking',
};

export default function Talk({
  personId,
  system,
  onExit,
}: {
  personId: string;
  system: SystemInfo | null;
  onExit: () => void;
}) {
  const [person, setPerson] = useState<Person | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [spec, setSpec] = useState<AvatarSpec | null>(null);
  const [modelUrl, setModelUrl] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [avatarState, setAvatarState] = useState<AvatarState>('idle');
  const [emotion, setEmotion] = useState<Emotion>('neutral');
  const [gesture, setGesture] = useState<{ name: GestureName; token: number } | null>(null);
  const [speech, setSpeech] = useState<SpeechCommand | null>(null);
  const [input, setInput] = useState('');
  const [partial, setPartial] = useState('');
  const [micOn, setMicOn] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [voiceOn, setVoiceOn] = useState(true);
  const [sideOpen, setSideOpen] = useState(false);
  const [fps, setFps] = useState(0);
  const [quality, setQuality] = useState<Quality>('medium');
  const [error, setError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string>('');
  const [providerLabel, setProviderLabel] = useState('grounded');
  const [grounded, setGrounded] = useState<{ id: string; text: string; score: number; source: string }[]>([]);
  const [booting, setBooting] = useState(true);
  const [needsGesture, setNeedsGesture] = useState(true);
  const [voiceNote, setVoiceNote] = useState<string>('');

  const engineRef = useRef<AvatarEngine | null>(null);
  const voiceRef = useRef<VoiceOutput | null>(null);
  const micRef = useRef<SpeechInput | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const tokenRef = useRef(0);
  const conversationRef = useRef<string | null>(null);
  const speakingRef = useRef(false);
  const messagesRef = useRef<ChatMessage[]>([]);
  const bootstrapped = useRef(false);
  const voiceOnRef = useRef(voiceOn);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const greetingSpoken = useRef(false);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);
  useEffect(() => {
    voiceOnRef.current = voiceOn;
  }, [voiceOn]);

  const pushMessage = useCallback((message: ChatMessage) => {
    setMessages((current) => [...current, message]);
  }, []);

  const updateMessage = useCallback((id: string, patch: Partial<ChatMessage>) => {
    setMessages((current) => current.map((message) => (message.id === id ? { ...message, ...patch } : message)));
  }, []);

  // -- bootstrap -----------------------------------------------------------
  useEffect(() => {
    let cancelled = false;
    const boot = async () => {
      try {
        const [detail, avatar] = await Promise.all([api.getPerson(personId), api.avatar(personId)]);
        if (cancelled) return;
        setPerson(detail.person);
        setProfile(detail.profile);
        setSpec(avatar.spec);
        setModelUrl(avatar.importedModelUrl);
        setQuality(
          system?.hardware.profile === 'performance'
            ? 'high'
            : system?.hardware.profile === 'balanced'
              ? 'medium'
              : 'low',
        );
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Could not load this digital human');
      } finally {
        if (!cancelled) setBooting(false);
      }
    };
    void boot();
    return () => {
      cancelled = true;
    };
  }, [personId, system]);

  // -- voice pipeline ------------------------------------------------------
  useEffect(() => {
    const voice = new VoiceOutput({
      onError: (message) => setVoiceNote(message),
    });
    voiceRef.current = voice;
    return () => {
      voice.dispose();
      voiceRef.current = null;
    };
  }, []);

  const speakLine = useCallback(
    async (text: string, lineEmotion?: Emotion) => {
      if (!text.trim()) return;
      const emotionKey = lineEmotion ?? 'neutral';
      setEmotion(emotionKey);
      const token = ++tokenRef.current;
      if (!voiceOnRef.current) {
        // Silent mode: show the line, keep the mouth still, stay available.
        setAvatarState('listening');
        return;
      }
      speakingRef.current = true;
      setAvatarState('speaking');
      try {
        // The server decides whether it can synthesise audio or whether the
        // browser's system voice has to carry the line with measured prosody.
        const plan = await api.speak(personId, { text, emotion: emotionKey });
        if (token !== tokenRef.current) return;
        setStatusNote(plan.detail);
        const voice = voiceRef.current;
        if (!voice) return;
        // Mouth first: the timeline starts with the audio, not after it ends.
        setSpeech({
          token,
          visemes: plan.visemes as VisemeFrame[],
          amplitude: plan.mode === 'audio' ? () => voice.amplitude() : undefined,
        });
        const duration = await voice.speak(plan, text, 1);
        if (token !== tokenRef.current) return;
        setSpeech(null);
        speakingRef.current = false;
        setAvatarState('listening');
        setEmotion('warm');
        if (duration && plan.mode === 'script') {
          setStatusNote(
            VoiceOutput.systemVoiceSupported
              ? 'spoken by the system voice — install a neural clone server for the real timbre'
              : plan.detail,
          );
        }
      } catch (err) {
        speakingRef.current = false;
        setAvatarState('listening');
        setVoiceNote(err instanceof Error ? err.message : 'Voice output failed');
      }
    },
    [personId],
  );

  const interrupt = useCallback(() => {
    tokenRef.current += 1;
    speakingRef.current = false;
    voiceRef.current?.stop();
    engineRef.current?.stopSpeaking();
    abortRef.current?.abort();
    abortRef.current = null;
    setAvatarState('listening');
    setEmotion('curious');
  }, []);

  // -- conversation --------------------------------------------------------
  const sendMessage = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text || !profile) return;
      setError(null);
      setInput('');
      setPartial('');
      setGrounded([]);
      interrupt();
      const userMessage: ChatMessage = { id: `local-${Date.now()}`, role: 'user', text };
      pushMessage(userMessage);
      const assistantId = `stream-${Date.now()}`;
      pushMessage({ id: assistantId, role: 'assistant', text: '', streaming: true });

      setAvatarState('thinking');
      setEmotion('curious');
      setGesture({ name: 'think', token: Date.now() });
      setStatusNote('retrieving memory…');

      const controller = new AbortController();
      abortRef.current = controller;
      let accumulated = '';
      try {
        const done = await streamChat(
          personId,
          { message: text, conversation_id: conversationRef.current, emotion },
          (event) => {
            if (event.type === 'meta') {
              setProviderLabel(String(event.provider ?? 'grounded'));
              setStatusNote('generating…');
              setAvatarState('thinking');
            }
            if (event.type === 'delta') {
              accumulated += String(event.text ?? '');
              updateMessage(assistantId, { text: accumulated });
            }
            if (event.type === 'warning') {
              setStatusNote(String(event.text ?? ''));
            }
          },
          controller.signal,
        );
        if (!done) throw new Error('The conversation stream ended unexpectedly.');
        conversationRef.current = done.conversationId;
        setConversationId(done.conversationId);
        setProviderLabel(done.provider);
        setGrounded(done.memories ?? []);
        updateMessage(assistantId, {
          text: done.text,
          streaming: false,
          provider: done.provider,
          grounding: done.memories,
        });
        const lineEmotion = EMOTION_BY_INTENT[done.intent ?? ''] ?? (done.provider === 'grounded' ? 'warm' : 'neutral');
        const lineGesture = GESTURE_BY_INTENT[done.intent ?? ''];
        if (lineGesture) setGesture({ name: lineGesture, token: Date.now() });
        await speakLine(done.text, lineEmotion);
      } catch (err) {
        if (controller.signal.aborted) {
          updateMessage(assistantId, { streaming: false });
          return;
        }
        setError(err instanceof Error ? err.message : 'The conversation failed.');
        updateMessage(assistantId, {
          text: '…',
          streaming: false,
        });
        setAvatarState('listening');
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [emotion, interrupt, personId, profile, pushMessage, speakLine, updateMessage],
  );

  // Entering the room: one conversation, one greeting, spoken if the browser allows.
  useEffect(() => {
    if (!profile || !person || bootstrapped.current) return;
    bootstrapped.current = true;
    const start = async () => {
      try {
        const conversation = await api.createConversation(personId);
        conversationRef.current = conversation.conversation.id;
        setConversationId(conversation.conversation.id);
        const greeting = await api.greeting(personId);
        pushMessage({ id: `greet-${Date.now()}`, role: 'assistant', text: greeting.greeting });
        setProviderLabel(greeting.provider);
        setGesture({ name: 'wave', token: Date.now() });
        setEmotion('warm');
        if (!needsGesture) {
          greetingSpoken.current = true;
          await speakLine(greeting.greeting, 'warm');
        } else {
          setAvatarState('idle');
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Could not start the conversation');
      }
    };
    void start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile, person, personId]);

  // Browsers block audio until a gesture: capture the first one and greet properly.
  useEffect(() => {
    if (!needsGesture) return;
    const unlock = async () => {
      setNeedsGesture(false);
      if (!greetingSpoken.current && person && profile) {
        const last = messagesRef.current.filter((message) => message.role === 'assistant').slice(-1)[0];
        if (last?.text) {
          greetingSpoken.current = true;
          await speakLine(last.text, 'warm');
        }
      }
    };
    window.addEventListener('pointerdown', unlock, { once: true });
    window.addEventListener('keydown', unlock, { once: true });
    return () => {
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('keydown', unlock);
    };
  }, [needsGesture, person, profile, speakLine]);

  // -- microphone ----------------------------------------------------------
  const stopMic = useCallback(async () => {
    const mic = micRef.current;
    micRef.current = null;
    setMicOn(false);
    setPartial('');
    setMicLevel(0);
    await mic?.stop();
  }, []);

  const startMic = useCallback(async () => {
    if (!profile) return;
    setError(null);
    const mic = new SpeechInput({
      personId,
      onLevel: ({ level }) => setMicLevel(level),
      onPartial: (text) => setPartial(text),
      onSpeechStart: () => {
        if (speakingRef.current) interrupt();
        if (avatarState === 'idle') setAvatarState('listening');
      },
      onSpeechEnd: () => setPartial(''),
      onResult: async ({ text, provider }) => {
        if (provider !== 'browser-speech-api') setStatusNote(`transcribed by ${provider}`);
        await stopMic();
        if (text.trim()) await sendMessage(text);
      },
      onError: (message) => {
        setError(message);
        setStatusNote('');
      },
    });
    try {
      await mic.start();
      micRef.current = mic;
      setMicOn(true);
      setAvatarState('listening');
      setEmotion('warm');
      setStatusNote('speak — it stops automatically when you pause');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Microphone access was refused.');
    }
  }, [avatarState, interrupt, personId, profile, sendMessage, stopMic]);

  const toggleMic = useCallback(async () => {
    if (micOn) {
      await stopMic();
      setStatusNote('');
    } else {
      if (speakingRef.current) interrupt();
      await startMic();
    }
  }, [interrupt, micOn, startMic, stopMic]);

  // -- lifecycle -----------------------------------------------------------
  useEffect(
    () => () => {
      abortRef.current?.abort();
      voiceRef.current?.stop();
      micRef.current?.abort();
    },
    [],
  );

  const endConversation = useCallback(async () => {
    if (conversationId) {
      try {
        // Consolidate the session into long-term memory before leaving.
        await api.summarise(conversationId);
      } catch {
        /* summarising is best-effort; the transcript is already stored */
      }
    }
    await stopMic();
    voiceRef.current?.stop();
    onExit();
  }, [conversationId, onExit, stopMic]);

  const toggleFullscreen = useCallback(async () => {
    try {
      if (!document.fullscreenElement) await stageRef.current?.requestFullscreen();
      else await document.exitFullscreen();
    } catch {
      setError('Fullscreen was refused by the browser.');
    }
  }, []);

  const lastAssistant = useMemo(
    () => [...messages].reverse().find((message) => message.role === 'assistant'),
    [messages],
  );
  const streaming = lastAssistant?.streaming;
  const subtitle = streaming ? lastAssistant?.text ?? '' : lastAssistant?.text ?? '';
  const statusLabel = micOn ? (partial ? 'hearing you' : 'listening') : STATE_LABEL[avatarState];
  const name = profile?.identity.firstName || person?.first_name || 'them';

  return (
    <div className="talk" ref={stageRef}>
      <AvatarStage
        spec={spec}
        modelUrl={modelUrl}
        quality={quality}
        state={avatarState}
        emotion={emotion}
        gesture={gesture}
        speech={speech}
        onReady={(engine) => {
          engineRef.current = engine;
        }}
        onMetrics={(metrics) => setFps(metrics.fps)}
        className="talk-stage"
      />

      <header className="talk-top">
        <button type="button" className="icon-btn glass" onClick={() => void endConversation()} aria-label="Leave the room">
          <ArrowLeft size={16} />
        </button>
        <div className="talk-identity">
          <h1>{person?.name ?? 'Digital human'}</h1>
          <div className="talk-subline">
            <span className={`status-dot ${avatarState === 'speaking' ? 'status-live' : 'status-ready'}`} />
            <span className="talk-status">{statusLabel}</span>
            <span className="dot-sep">·</span>
            <span>digital reconstruction</span>
            <span className="dot-sep">·</span>
            <span>{providerLabel === 'grounded' ? 'grounded mode' : providerLabel}</span>
          </div>
        </div>
        <div className="talk-top-actions">
          <button
            type="button"
            className={`icon-btn glass ${voiceOn ? '' : 'off'}`}
            onClick={() => {
              const next = !voiceOn;
              setVoiceOn(next);
              if (!next) voiceRef.current?.stop();
            }}
            title={voiceOn ? 'Mute their voice' : 'Unmute their voice'}
            aria-pressed={voiceOn}
          >
            {voiceOn ? <Volume2 size={16} /> : <VolumeX size={16} />}
          </button>
          <button type="button" className="icon-btn glass" onClick={() => void toggleFullscreen()} title="Fullscreen">
            <Expand size={15} />
          </button>
          <button
            type="button"
            className={`icon-btn glass ${sideOpen ? 'active' : ''}`}
            onClick={() => setSideOpen((open) => !open)}
            title="Memory, character and system panels"
          >
            <Settings2 size={16} />
          </button>
        </div>
      </header>

      {(error || voiceNote) && (
        <div className="talk-toast" role="status">
          {error ?? voiceNote}
          <button type="button" onClick={() => { setError(null); setVoiceNote(''); }} aria-label="Dismiss">
            <X size={13} />
          </button>
        </div>
      )}

      <div className="talk-subtitles" aria-live="polite">
        {partial && (
          <p className="subtitle-user"><span>you</span>{partial}</p>
        )}
        {subtitle && (
          <p className={`subtitle-line ${streaming ? 'streaming' : ''}`}>
            <span className="subtitle-speaker">{name}</span>
            {subtitle}
          </p>
        )}
        {!!grounded.length && !streaming && (
          <button type="button" className="grounding-chip" onClick={() => setSideOpen(true)}>
            <Brain size={11} /> {grounded.length} memor{grounded.length === 1 ? 'y' : 'ies'} recalled
          </button>
        )}
      </div>

      {needsGesture && (
        <div className="gesture-hint">
          <Sparkles size={13} /> click anywhere to let {name} speak
        </div>
      )}

      <div className="talk-dock">
        <div className="dock-row">
          <button
            type="button"
            className={`mic-btn ${micOn ? 'mic-on' : ''}`}
            onClick={() => void toggleMic()}
            aria-label={micOn ? 'Stop listening' : 'Speak to them'}
            style={{ ['--level' as string]: `${0.35 + micLevel * 0.65}` }}
          >
            <span className="mic-ring" />
            <span className="mic-ring mic-ring-2" />
            {micOn ? <MicOff size={20} /> : <Mic size={20} />}
          </button>

          <form
            className="dock-composer"
            onSubmit={(event) => {
              event.preventDefault();
              if (micOn) void stopMic();
              void sendMessage(input);
            }}
          >
            <textarea
              ref={inputRef}
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  if (micOn) void stopMic();
                  void sendMessage(input);
                }
              }}
              placeholder={avatarState === 'speaking' ? `${name} is talking — type to interrupt…` : `type to ${name}…`}
              rows={1}
              aria-label={`Message ${name}`}
            />
            <button type="submit" className="send-btn" disabled={!input.trim()} aria-label="Send">
              <Send size={15} />
            </button>
          </form>
        </div>

        <div className="dock-meta">
          <span className={`dock-status dock-${avatarState}`}>
            {avatarState === 'thinking' || avatarState === 'speaking' ? <Loader2 size={11} className="spin" /> : null}
            {statusNote || (avatarState === 'speaking' ? 'speak or click the mic to interrupt' : 'ready')}
          </span>
          <span className="dock-sep" />
          <span>{fps ? `${fps} fps` : '—'}</span>
          <span className="dock-sep" />
          <button type="button" className="text-btn" onClick={() => void endConversation()}>
            end conversation
          </button>
        </div>
      </div>

      {sideOpen && <button type="button" className="side-scrim" aria-label="Close panel" onClick={() => setSideOpen(false)} />}
      {profile && person && (
        <SidePanel
          open={sideOpen}
          onClose={() => setSideOpen(false)}
          person={person}
          profile={profile}
          conversationId={conversationId}
          fps={fps}
          audioLabel={system?.tts.active === 'system' ? 'system voice + measured prosody' : system?.tts.active ?? 'unknown'}
          onRefreshProfile={() => {
            void api.profile(personId).then((payload) => setProfile(payload.profile)).catch(() => undefined);
          }}
        />
      )}

      {booting && (
        <div className="talk-boot">
          <Loader2 size={18} className="spin" /> waking {person?.first_name ?? 'them'}…
        </div>
      )}

      {messages.length > 2 && !sideOpen && (
        <div className="session-stamp">
          session {conversationId?.slice(-4)} · {messages.filter((message) => message.role === 'user').length} exchanges
          {lastAssistant?.createdAt ? ` · ${formatRelative(lastAssistant.createdAt)}` : ''}
        </div>
      )}
      {!messages.length && !booting && (
        <div className="talk-empty">
          <p>Say something. They only know what was uploaded — and they will tell you when they do not.</p>
        </div>
      )}
      {profile && (
        <div className="talk-corner">
          <Chip tone="ghost">{quality} quality</Chip>
          <Chip tone="ghost">{profile.evidenceSummary.total} facts</Chip>
          {profile.voice.available ? <Chip tone="ghost">voice measured</Chip> : <Chip tone="warn">no voice sample</Chip>}
        </div>
      )}
    </div>
  );
}
