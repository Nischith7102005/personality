import { useEffect, useRef, useState } from 'react';
import type { ChangeEvent, FormEvent, KeyboardEvent } from 'react';
import {
  ArrowUp,
  Brain,
  Check,
  ChevronRight,
  Clock3,
  Expand,
  FileText,
  FolderOpen,
  Info,
  Loader2,
  Lock,
  Menu,
  MessageCircle,
  MousePointer2,
  Plus,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldCheck,
  Smile,
  Sparkles,
  Upload,
  Volume2,
  VolumeX,
  X,
  Zap,
} from 'lucide-react';
import AvatarScene from './components/AvatarScene';
import {
  analyzePersonality,
  createSampleProfile,
  getPersonalityReply,
  samplePersonData,
} from './lib/personality';
import type {
  AvatarGesture,
  AvatarMood,
  ChatMessage,
  PersonalityProfile,
} from './lib/personality';
import {
  DEFAULT_OLLAMA_MODEL,
  fetchOllamaModels,
  streamOllamaReply,
} from './lib/ollama';
import type { BackendStatus } from './lib/ollama';

const suggestions = ['Tell me about yourself', 'What are you into?', 'How’s your day?'];

function makeId(prefix: string) {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

function greetingFor(profile: PersonalityProfile): ChatMessage {
  return { id: makeId('welcome'), role: 'assistant', text: profile.greeting };
}

interface ImportModalProps {
  open: boolean;
  onClose: () => void;
  onImport: (profile: PersonalityProfile) => void;
}

function ImportModal({ open, onClose, onImport }: ImportModalProps) {
  const [text, setText] = useState('');
  const [fileName, setFileName] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    if (open) {
      setError('');
      setIsLoading(false);
    }
  }, [open]);

  if (!open) return null;

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setError('Please choose a text file smaller than 2 MB.');
      return;
    }
    try {
      const content = await file.text();
      setText(content);
      setFileName(file.name);
      setError('');
    } catch {
      setError('That file could not be read. Try a .txt, .md, or .json file.');
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) {
      setError('Add a bio, a few notes, or choose a text file first.');
      return;
    }
    setError('');
    setIsLoading(true);
    window.setTimeout(() => {
      try {
        const nextProfile = analyzePersonality(text, fileName || 'Imported notes');
        onImport(nextProfile);
      } catch {
        setError('We could not read that text. Try a different excerpt.');
        setIsLoading(false);
      }
    }, 650);
  };

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="import-modal" role="dialog" aria-modal="true" aria-labelledby="import-title">
        <div className="modal-header">
          <div className="modal-icon"><Brain size={21} /></div>
          <div>
            <span className="eyebrow">PERSONALITY BUILDER</span>
            <h2 id="import-title">Give your avatar a story.</h2>
          </div>
          <button className="icon-button modal-close" onClick={onClose} aria-label="Close import dialog"><X size={19} /></button>
        </div>
        <p className="modal-description">
          Paste a bio, journal excerpt, or a few notes about someone. Persona will turn the signals into a local demo personality.
        </p>
        <form onSubmit={handleSubmit}>
          <div className="import-field-heading">
            <label htmlFor="personality-data">Person’s data</label>
            <span>TXT, MD or JSON · up to 2 MB</span>
          </div>
          <div className="file-drop">
            <FolderOpen size={20} />
            <div>
              <label htmlFor="data-file">Upload a text file</label>
              <p>or paste your notes below</p>
            </div>
            <input id="data-file" type="file" accept=".txt,.md,.json,text/*" onChange={handleFile} />
            <label className="file-button" htmlFor="data-file">Browse</label>
          </div>
          {fileName && <div className="selected-file"><FileText size={14} /><span>{fileName}</span><Check size={14} /></div>}
          <textarea
            id="personality-data"
            className="data-textarea"
            value={text}
            onChange={(event) => { setText(event.target.value); setError(''); }}
            placeholder={'Example:\nMy name is… I am a… I enjoy… I care about…'}
            rows={7}
          />
          <div className="textarea-meta">
            <span>{text.trim() ? `${text.trim().split(/\s+/).length} words` : 'A few sentences is enough to begin'}</span>
            <button type="button" onClick={() => { setText(samplePersonData); setFileName('sample-personality.txt'); setError(''); }}>
              <Sparkles size={13} /> Use sample text
            </button>
          </div>
          {error && <div className="form-error"><Info size={15} />{error}</div>}
          <div className="local-notice"><Lock size={15} /><span><strong>Local extraction.</strong> Notes are processed in this browser. Chat context goes only to your configured Ollama server when connected.</span></div>
          <div className="modal-actions">
            <button type="button" className="button secondary" onClick={onClose}>Cancel</button>
            <button type="submit" className="button primary" disabled={isLoading}>
              {isLoading ? <Loader2 className="spin" size={16} /> : <Sparkles size={16} />}
              {isLoading ? 'Building personality…' : 'Create my avatar'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default function App() {
  const [profile, setProfile] = useState<PersonalityProfile>(() => createSampleProfile());
  const [messages, setMessages] = useState<ChatMessage[]>(() => [greetingFor(createSampleProfile())]);
  const [input, setInput] = useState('');
  const [isThinking, setIsThinking] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [activeReply, setActiveReply] = useState('');
  const [mood, setMood] = useState<AvatarMood>('warm');
  const [gesture, setGesture] = useState<AvatarGesture>('idle');
  const [showImport, setShowImport] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [stageFocus, setStageFocus] = useState(false);
  const [avatarVoice, setAvatarVoice] = useState(false);
  const [toast, setToast] = useState('');
  const [backendStatus, setBackendStatus] = useState<BackendStatus>('checking');
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState(DEFAULT_OLLAMA_MODEL);
  const messageCountRef = useRef(0);
  const generationRef = useRef(0);
  const ollamaControllerRef = useRef<AbortController | null>(null);
  const timersRef = useRef<number[]>([]);
  const toastTimerRef = useRef<number | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const clearScheduled = () => {
    timersRef.current.forEach((timer) => {
      window.clearTimeout(timer);
      window.clearInterval(timer);
    });
    timersRef.current = [];
  };

  const cancelOllama = () => {
    generationRef.current += 1;
    ollamaControllerRef.current?.abort();
    ollamaControllerRef.current = null;
  };

  const refreshOllama = async () => {
    setBackendStatus('checking');
    try {
      const models = await fetchOllamaModels();
      setOllamaModels(models);
      setSelectedModel((current) => models.includes(current) ? current : models[0] || current);
      setBackendStatus('connected');
    } catch {
      setOllamaModels([]);
      setBackendStatus('offline');
    }
  };

  const notify = (message: string) => {
    setToast(message);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(''), 3200);
  };

  const speak = (text: string) => {
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.04;
    utterance.pitch = 1.06;
    window.speechSynthesis.speak(utterance);
  };

  const resetConversation = (nextProfile: PersonalityProfile) => {
    clearScheduled();
    cancelOllama();
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    messageCountRef.current = 0;
    setMessages([greetingFor(nextProfile)]);
    setInput('');
    setIsThinking(false);
    setIsSpeaking(false);
    setActiveReply('');
    setMood('warm');
    setGesture('idle');
  };

  useEffect(() => {
    void refreshOllama();
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [messages, isThinking]);

  useEffect(() => () => {
    clearScheduled();
    cancelOllama();
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  }, []);

  const startLocalReply = (reply: string, assistantId: string) => {
    setIsThinking(true);
    const startTimer = window.setTimeout(() => {
      setMessages((current) => {
        const exists = current.some((message) => message.id === assistantId);
        if (exists) {
          return current.map((message) => message.id === assistantId ? { ...message, text: '' } : message);
        }
        return [...current, { id: assistantId, role: 'assistant' as const, text: '' }];
      });
      setIsThinking(false);
      setIsSpeaking(true);
      setActiveReply(reply);
      if (avatarVoice) speak(reply);

      let cursor = 0;
      const streamTimer = window.setInterval(() => {
        cursor = Math.min(reply.length, cursor + 3);
        const partial = reply.slice(0, cursor);
        setMessages((current) => current.map((message) => message.id === assistantId ? { ...message, text: partial } : message));
        setActiveReply(partial);
        if (cursor >= reply.length) {
          window.clearInterval(streamTimer);
          setIsSpeaking(false);
          setActiveReply('');
          setMood('warm');
          setGesture('idle');
        }
      }, 32);
      timersRef.current.push(streamTimer);
    }, 480);
    timersRef.current.push(startTimer);
  };

  const sendWithOllama = async (text: string, userMessage: ChatMessage, assistantId: string) => {
    const requestId = ++generationRef.current;
    const controller = new AbortController();
    ollamaControllerRef.current?.abort();
    ollamaControllerRef.current = controller;
    let hasChunk = false;

    const updateChunk = (completeText: string) => {
      if (requestId !== generationRef.current) return;
      hasChunk = true;
      setMessages((current) => {
        const exists = current.some((message) => message.id === assistantId);
        if (exists) {
          return current.map((message) => message.id === assistantId ? { ...message, text: completeText } : message);
        }
        return [...current, { id: assistantId, role: 'assistant' as const, text: completeText }];
      });
      setIsThinking(false);
      setIsSpeaking(true);
      setActiveReply(completeText);
    };

    try {
      const reply = await streamOllamaReply({
        model: selectedModel.trim(),
        profile,
        messages: [...messages, userMessage],
        onChunk: updateChunk,
        signal: controller.signal,
      });
      if (requestId !== generationRef.current) return;
      if (!hasChunk) updateChunk(reply);
      if (avatarVoice) speak(reply);
      setIsSpeaking(false);
      setActiveReply('');
      setMood('warm');
      setGesture('idle');
    } catch {
      if (requestId !== generationRef.current || controller.signal.aborted) return;
      setBackendStatus('error');
      if (hasChunk) {
        setIsSpeaking(false);
        setActiveReply('');
        setMood('warm');
        setGesture('idle');
        notify('Ollama stream interrupted. The partial response was kept.');
      } else {
        notify('Ollama is unavailable. Using the local demo instead.');
        startLocalReply(getPersonalityReply(text, profile, messageCountRef.current - 1), assistantId);
      }
    } finally {
      if (requestId === generationRef.current) ollamaControllerRef.current = null;
    }
  };

  const sendMessage = (rawMessage = input) => {
    const text = rawMessage.trim();
    if (!text || isThinking || isSpeaking) return;

    const userMessage: ChatMessage = { id: makeId('user'), role: 'user', text };
    const assistantId = makeId('assistant');
    const localReply = getPersonalityReply(text, profile, messageCountRef.current);
    messageCountRef.current += 1;
    setMessages((current) => [...current, userMessage]);
    setInput('');
    setIsThinking(true);
    setMood('curious');
    setGesture('nod');

    const gestureTimer = window.setTimeout(() => setGesture('idle'), 1000);
    timersRef.current.push(gestureTimer);

    if (backendStatus === 'connected' && selectedModel.trim()) {
      void sendWithOllama(text, userMessage, assistantId);
    } else {
      startLocalReply(localReply, assistantId);
    }
  };

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  };

  const handleImport = (nextProfile: PersonalityProfile) => {
    setProfile(nextProfile);
    resetConversation(nextProfile);
    setShowImport(false);
    setSidebarOpen(false);
    notify(`${nextProfile.firstName}’s personality is ready to meet you.`);
  };

  const handleNewSession = () => {
    resetConversation(profile);
    notify('Fresh conversation started.');
  };

  const handleReaction = (type: 'wave' | 'think' | 'nod') => {
    if (isThinking || isSpeaking) return;
    setGesture(type === 'think' ? 'think' : type);
    setMood(type === 'wave' ? 'playful' : type === 'think' ? 'thoughtful' : 'warm');
    const reactionText = type === 'wave' ? 'Hey! Great to see you.' : type === 'think' ? 'Let me think about that for a moment…' : 'Yes — I’m listening.';
    setActiveReply(reactionText);
    setIsSpeaking(true);
    const reactionTimer = window.setTimeout(() => {
      setGesture('idle');
      setIsSpeaking(false);
      setActiveReply('');
      setMood('warm');
    }, 1900);
    timersRef.current.push(reactionTimer);
    if (avatarVoice) speak(reactionText);
  };

  const toggleAvatarVoice = () => {
    const nextValue = !avatarVoice;
    setAvatarVoice(nextValue);
    if (!nextValue && 'speechSynthesis' in window) window.speechSynthesis.cancel();
    if (nextValue && activeReply) speak(activeReply);
    notify(nextValue ? 'Avatar voice on. You can still chat entirely by text.' : 'Avatar voice off.');
  };

  const statusLabel = isSpeaking ? 'speaking' : isThinking ? 'thinking' : 'listening';
  const currentInitials = profile.initials;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <button className="mobile-menu icon-button" onClick={() => setSidebarOpen((open) => !open)} aria-label="Toggle sidebar"><Menu size={19} /></button>
          <div className="brand-mark"><Sparkles size={17} /></div>
          <span className="brand-name">persona</span>
          <span className="brand-tag">STUDIO</span>
        </div>
        <div className="topbar-project">
          <span className="project-dot" />
          <span>{profile.firstName}’s digital twin</span>
          <span className="topbar-divider" />
          <span className="save-status"><Check size={13} /> Local session</span>
        </div>
        <div className="topbar-actions">
          <button className="button ghost new-session-button" onClick={handleNewSession}><RotateCcw size={15} /><span>New session</span></button>
          <button className="button primary import-button" onClick={() => setShowImport(true)}><Upload size={15} /><span>Add personality data</span></button>
          <div className="topbar-avatar" title={profile.name}>{currentInitials}</div>
        </div>
      </header>

      <div className={`workspace ${stageFocus ? 'stage-focus' : ''}`}>
        {sidebarOpen && <button className="sidebar-scrim" onClick={() => setSidebarOpen(false)} aria-label="Close sidebar" />}
        <aside className={`sidebar ${sidebarOpen ? 'sidebar-open' : ''}`}>
          <div className="side-section profile-summary">
            <div className="eyebrow">CURRENT PERSONALITY</div>
            <div className="profile-identity">
              <div className="profile-avatar">{currentInitials}<span /></div>
              <div><h2>{profile.name}</h2><p>{profile.role}</p></div>
            </div>
            <div className="location-line"><span className="status-dot" />{profile.location}<span className="sync-label">Ready</span></div>
          </div>

          <div className="side-section traits-section">
            <div className="section-heading"><span>PERSONALITY TRAITS</span><span className="tiny-label">0–100</span></div>
            <div className="traits-list">
              {profile.traits.map((trait) => (
                <div className="trait-row" key={trait.name}>
                  <div className="trait-label"><span>{trait.name}</span><strong>{trait.value}</strong></div>
                  <div className="trait-track"><div className="trait-fill" style={{ width: `${trait.value}%` }} /></div>
                </div>
              ))}
            </div>
          </div>

          <div className="side-section interests-section">
            <div className="section-heading"><span>IN THEIR WORLD</span><Sparkles size={13} /></div>
            <div className="interest-tags">
              {profile.interests.slice(0, 4).map((interest) => <span key={interest}>{interest}</span>)}
            </div>
          </div>

          <div className="side-section memory-section">
            <div className="section-heading"><span>MEMORY</span><button onClick={() => setShowImport(true)} aria-label="Add memory"><Plus size={14} /></button></div>
            <div className="memory-list">
              {profile.facts.slice(0, 3).map((fact) => (
                <div className="memory-item" key={fact.id}><Clock3 size={13} /><p>{fact.text}</p></div>
              ))}
            </div>
          </div>

          <div className="sidebar-footer">
            <div className="privacy-note"><ShieldCheck size={16} /><span>{backendStatus === 'connected' ? 'Ollama connected' : 'Local & private'}</span></div>
            <p>{backendStatus === 'connected' ? 'Chat context is sent only to your configured Ollama server through the local proxy.' : 'Your personality data stays in this browser in this demo.'}</p>
          </div>
        </aside>

        <main className="stage-column">
          <section className="stage">
            <div className="stage-topline">
              <div className="stage-heading"><span className="live-pill"><span /> LIVE AVATAR</span><span className="stage-title">{profile.firstName}’s space</span></div>
              <button className="icon-button stage-expand" onClick={() => setStageFocus((focused) => !focused)} aria-label={stageFocus ? 'Exit focus mode' : 'Enter focus mode'}>{stageFocus ? <X size={17} /> : <Expand size={17} />}</button>
            </div>
            <div className={`avatar-canvas-wrap ${isSpeaking ? 'is-speaking' : ''}`}>
              <AvatarScene profile={profile} speaking={isSpeaking} mood={mood} gesture={gesture} />
              <div className="avatar-glow" />
              <div className="avatar-nameplate"><span className="avatar-presence" />{profile.firstName}<span>· {statusLabel}</span></div>
              {activeReply && <div className="avatar-caption"><span className="caption-mark">“</span><span>{activeReply}</span></div>}
              <div className="avatar-hint"><MousePointer2 size={13} /> Move your cursor — {profile.firstName} is watching</div>
            </div>
            <div className="stage-bottom">
              <div className="chat-mode"><MessageCircle size={15} /><span>Text chat</span><span className="mode-badge">No voice chat</span></div>
              <div className="reaction-controls"><span>Reaction</span><button onClick={() => handleReaction('wave')} disabled={isThinking || isSpeaking}><Smile size={14} />Wave</button><button onClick={() => handleReaction('think')} disabled={isThinking || isSpeaking}><Brain size={14} />Think</button><button onClick={() => handleReaction('nod')} disabled={isThinking || isSpeaking}><Zap size={14} />Nod</button></div>
            </div>
          </section>
        </main>

        <aside className="chat-panel">
          <div className="chat-header">
            <div className="chat-title-group"><div className="chat-avatar">{currentInitials}<span /></div><div><span className="eyebrow">REAL-TIME TEXT</span><h2>Chat with {profile.firstName}</h2></div></div>
            <button className="icon-button" onClick={handleNewSession} aria-label="Start a new conversation"><RotateCcw size={16} /></button>
          </div>
          <div className="chat-context"><Sparkles size={14} /><span>Using {profile.firstName}’s personality</span><span className="demo-badge">{backendStatus === 'connected' ? 'OLLAMA' : backendStatus === 'checking' ? 'CONNECTING' : 'DEMO FALLBACK'}</span></div>
          <div className="backend-strip">
            <div className="backend-label"><Server size={13} /><span>Ollama</span><span className={`backend-status ${backendStatus}`}><span />{backendStatus === 'connected' ? 'Connected' : backendStatus === 'checking' ? 'Checking' : backendStatus === 'error' ? 'Error' : 'Offline'}</span></div>
            <input
              className="model-input"
              list="ollama-model-options"
              value={selectedModel}
              onChange={(event) => setSelectedModel(event.target.value)}
              placeholder="model name"
              aria-label="Ollama model"
              title="Ollama model, for example llama3.2"
              disabled={isThinking || isSpeaking}
            />
            <datalist id="ollama-model-options">{ollamaModels.map((model) => <option value={model} key={model} />)}</datalist>
            <button className="icon-button refresh-backend" onClick={() => void refreshOllama()} disabled={backendStatus === 'checking'} aria-label="Refresh Ollama connection" title="Start ollama serve, then refresh models"><RefreshCw size={14} /></button>
          </div>
          <div className="messages" aria-live="polite">
            <div className="conversation-day"><span>Today</span></div>
            {messages.map((message) => (
              <div className={`message-row ${message.role}`} key={message.id}>
                {message.role === 'assistant' && <div className="message-avatar">{currentInitials}</div>}
                <div className="message-bubble-wrap">
                  <div className="message-meta"><span>{message.role === 'assistant' ? profile.firstName : 'You'}</span><span>now</span></div>
                  <div className="message-bubble">
                    {message.text ? message.text : <span className="message-loading"><span /><span /><span /></span>}
                  </div>
                </div>
              </div>
            ))}
            {isThinking && <div className="message-row assistant thinking-row"><div className="message-avatar">{currentInitials}</div><div className="message-bubble typing-bubble"><span /><span /><span /></div></div>}
            <div ref={messagesEndRef} />
          </div>
          <div className="suggestions">
            <span className="suggestions-label">TRY ASKING</span>
            <div className="suggestion-list">
              {suggestions.map((suggestion) => <button key={suggestion} onClick={() => sendMessage(suggestion)} disabled={isThinking || isSpeaking}>{suggestion}<ChevronRight size={13} /></button>)}
            </div>
          </div>
          <form className="composer" onSubmit={(event) => { event.preventDefault(); sendMessage(); }}>
            <textarea
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleComposerKeyDown}
              placeholder={isThinking || isSpeaking ? `${profile.firstName} is responding…` : `Message ${profile.firstName}…`}
              rows={2}
              aria-label={`Message ${profile.firstName}`}
            />
            <div className="composer-bottom"><span>Enter to send · Shift + Enter for a new line</span><button className="send-button" type="submit" disabled={!input.trim() || isThinking || isSpeaking} aria-label="Send message"><ArrowUp size={18} /></button></div>
          </form>
          <div className="chat-footer"><Lock size={12} /><span>{backendStatus === 'connected' ? 'Ollama · streamed through the local proxy' : 'Local demo · responses are simulated'}</span><button onClick={toggleAvatarVoice} className={`voice-toggle ${avatarVoice ? 'active' : ''}`} aria-pressed={avatarVoice}>{avatarVoice ? <Volume2 size={13} /> : <VolumeX size={13} />}{avatarVoice ? 'Voice on' : 'Voice off'}</button></div>
        </aside>
      </div>

      <ImportModal open={showImport} onClose={() => setShowImport(false)} onImport={handleImport} />
      {toast && <div className="toast"><span><Check size={15} /></span>{toast}<button onClick={() => setToast('')} aria-label="Dismiss notification"><X size={14} /></button></div>}
    </div>
  );
}
