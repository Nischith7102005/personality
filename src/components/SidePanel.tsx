import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Brain,
  Cpu,
  Gauge,
  Loader2,
  MemoryStick,
  MessagesSquare,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Volume2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  Conversation,
  Diagnostics,
  FidelityReport,
  Memory,
  Person,
  Profile,
} from '../types';
import { Chip, Empty, Meter, Panel, Tabs, formatRelative, percent } from './common';

type TabId = 'memory' | 'personality' | 'history' | 'diagnostics' | 'fidelity';

export default function SidePanel({
  open,
  onClose,
  person,
  profile,
  conversationId,
  fps,
  audioLabel,
  onRefreshProfile,
}: {
  open: boolean;
  onClose: () => void;
  person: Person;
  profile: Profile;
  conversationId: string | null;
  fps: number;
  audioLabel: string;
  onRefreshProfile: () => void;
}) {
  const [tab, setTab] = useState<TabId>('memory');
  const [memories, setMemories] = useState<Memory[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<Memory[] | null>(null);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | null>(conversationId);
  const [messages, setMessages] = useState<{ id: string; role: string; text: string; createdAt: number }[]>([]);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [fidelity, setFidelity] = useState<FidelityReport | null>(null);
  const [fidelityBusy, setFidelityBusy] = useState(false);

  const loadMemories = async () => {
    try {
      const payload = await api.memories(person.id);
      setMemories(payload.memories);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load memories');
    }
  };

  useEffect(() => {
    if (!open) return;
    if (tab === 'memory') void loadMemories();
    if (tab === 'history') {
      api.conversations(person.id).then((payload) => setConversations(payload.conversations)).catch(() => undefined);
    }
    if (tab === 'fidelity') {
      api.fidelity(person.id).then((payload) => setFidelity(payload.report)).catch(() => undefined);
    }
  }, [open, tab, person.id]);

  useEffect(() => {
    if (!open || tab !== 'diagnostics') return;
    let cancelled = false;
    const load = async () => {
      try {
        const payload = await api.diagnostics();
        if (!cancelled) setDiagnostics(payload);
      } catch {
        /* surfaced by the panel below */
      }
    };
    void load();
    const timer = window.setInterval(load, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [open, tab]);

  useEffect(() => {
    if (!selectedConversation) return;
    api.conversation(selectedConversation).then((payload) => setMessages(payload.messages)).catch(() => undefined);
  }, [selectedConversation]);

  const search = async () => {
    if (!query.trim()) {
      setResults(null);
      return;
    }
    try {
      const payload = await api.searchMemories(person.id, query.trim());
      setResults(payload.results);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed');
    }
  };

  const addMemory = async () => {
    if (!draft.trim()) return;
    setBusy(true);
    try {
      await api.addMemory(person.id, { text: draft.trim(), kind: 'fact', importance: 0.75 });
      setDraft('');
      await loadMemories();
      onRefreshProfile();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not store that memory');
    } finally {
      setBusy(false);
    }
  };

  const removeMemory = async (id: string) => {
    try {
      await api.deleteMemory(id);
      await loadMemories();
      setResults((current) => current?.filter((memory) => memory.id !== id) ?? null);
      onRefreshProfile();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete that memory');
    }
  };

  const runFidelity = async () => {
    setFidelityBusy(true);
    try {
      const payload = await api.runFidelity(person.id);
      setFidelity(payload.report);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Fidelity run failed');
    } finally {
      setFidelityBusy(false);
    }
  };

  const list = results ?? memories;
  const hardware = diagnostics?.hardware;

  return (
    <aside className={`side-panel ${open ? 'side-panel-open' : ''}`} aria-hidden={!open}>
      <header className="side-head">
        <div>
          <span className="eyebrow">INSIDE {person.first_name.toUpperCase()}</span>
          <h2>Their mind, on record</h2>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close panel">
          <X size={16} />
        </button>
      </header>

      <Tabs
        tabs={[
          { id: 'memory', label: 'Memory', badge: memories.length || undefined },
          { id: 'personality', label: 'Character' },
          { id: 'history', label: 'History' },
          { id: 'diagnostics', label: 'System' },
          { id: 'fidelity', label: 'Fidelity' },
        ]}
        active={tab}
        onChange={setTab}
      />

      <div className="side-body">
        {error && (
          <p className="inline-error">
            <AlertTriangle size={13} /> {error}
          </p>
        )}

        {tab === 'memory' && (
          <>
            <div className="memory-search">
              <Search size={14} />
              <input
                className="input"
                value={query}
                placeholder="Ask the index — “cycling”, “amma”, “notebook”"
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') void search();
                }}
              />
              <button type="button" className="btn btn-ghost" onClick={() => void search()}>Search</button>
            </div>
            {results && (
              <p className="side-hint">
                {results.length} match{results.length === 1 ? '' : 'es'} ·
                <button type="button" className="text-btn" onClick={() => { setResults(null); setQuery(''); }}> clear</button>
              </p>
            )}
            <div className="memory-add">
              <input
                className="input"
                value={draft}
                placeholder="Teach them a memory…"
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') void addMemory();
                }}
              />
              <button type="button" className="icon-btn" onClick={() => void addMemory()} disabled={busy || !draft.trim()} aria-label="Add memory">
                {busy ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
              </button>
            </div>
            <ul className="memory-list">
              {list.map((memory) => (
                <li key={memory.id} className="memory-item">
                  <div className="memory-text">
                    <p>{memory.text}</p>
                    <span className="memory-meta">
                      <Chip tone={memory.kind === 'user_fact' ? 'accent' : memory.kind === 'episode' ? 'warm' : 'neutral'}>
                        {memory.kind}
                      </Chip>
                      {memory.score !== undefined && <span>score {memory.score.toFixed(2)}</span>}
                      <span>{memory.source}</span>
                      {memory.created_at && <span>{formatRelative(memory.created_at)}</span>}
                    </span>
                  </div>
                  <button type="button" className="icon-btn subtle" onClick={() => void removeMemory(memory.id)} aria-label="Delete memory">
                    <Trash2 size={13} />
                  </button>
                </li>
              ))}
              {!list.length && <Empty title="No memories yet">Upload material or tell them something in conversation.</Empty>}
            </ul>
          </>
        )}

        {tab === 'personality' && (
          <>
            <Panel title="Character" subtitle={profile.personality.temperament.summary}>
              <div className="meter-stack compact">
                {profile.personality.traits.map((trait) => (
                  <Meter key={trait.name} label={trait.name} value={trait.value} />
                ))}
              </div>
            </Panel>
            <Panel title="Interests">
              <div className="chip-row">
                {profile.communication.interests.map((interest) => (
                  <Chip key={interest.label} tone="accent">{interest.label}</Chip>
                ))}
                {!profile.communication.interests.length && <span className="muted">none extracted</span>}
              </div>
            </Panel>
            <Panel title="Documented opinions">
              <ul className="opinion-list">
                {profile.communication.opinions.slice(0, 8).map((opinion) => (
                  <li key={opinion.id}>
                    <Chip tone={opinion.stance === 'negative' ? 'bad' : opinion.stance === 'positive' ? 'good' : 'neutral'}>
                      {opinion.stance}
                    </Chip>
                    <span>{opinion.fact}</span>
                  </li>
                ))}
                {!profile.communication.opinions.length && <span className="muted">No opinions recorded.</span>}
              </ul>
            </Panel>
            <Panel title="How they talk">
              {profile.communication.style.measured ? (
                <div className="mini-stats">
                  <span>{profile.communication.style.avgWords} words avg</span>
                  <span>{percent(profile.communication.style.questionRate)} questions</span>
                  <span>{profile.communication.style.emojiPerMessage} emoji/msg</span>
                  <span>{profile.communication.style.formality}</span>
                </div>
              ) : (
                <span className="muted">No chat export supplied, so style is not measured.</span>
              )}
              <div className="phrase-cloud">
                {profile.communication.characteristicPhrases.slice(0, 8).map((phrase) => (
                  <span key={phrase.phrase} className="phrase">“{phrase.phrase}”</span>
                ))}
              </div>
            </Panel>
          </>
        )}

        {tab === 'history' && (
          <>
            <Panel title="This session" subtitle={conversationId ? `Active · ${conversationId.slice(-6)}` : 'Not started'}>
              <div className="conversation-list">
                {conversations.map((conversation) => (
                  <button
                    key={conversation.id}
                    type="button"
                    className={`conversation-item ${selectedConversation === conversation.id ? 'active' : ''}`}
                    onClick={() => setSelectedConversation(conversation.id)}
                  >
                    <MessagesSquare size={13} />
                    <span>{conversation.title}</span>
                    <small>{formatRelative(conversation.updated_at)}</small>
                  </button>
                ))}
                {!conversations.length && <Empty title="No conversations yet" />}
              </div>
            </Panel>
            {selectedConversation && (
              <Panel
                title="Transcript"
                actions={
                  <button type="button" className="btn btn-ghost" onClick={() => void api.createConversation(person.id)}>
                    <Sparkles size={12} /> new
                  </button>
                }
              >
                <ul className="transcript">
                  {messages.map((message) => (
                    <li key={message.id} className={`transcript-row ${message.role}`}>
                      <span>{message.role === 'assistant' ? person.first_name : 'you'}</span>
                      <p>{message.text}</p>
                    </li>
                  ))}
                  {!messages.length && <Empty title="Empty transcript" />}
                </ul>
              </Panel>
            )}
          </>
        )}

        {tab === 'diagnostics' && (
          <>
            <Panel title="Hardware" subtitle={hardware?.platform}>
              <div className="diag-grid">
                <div><Cpu size={13} /><span>CPU</span><strong>{hardware?.cpu.slice(0, 34)}{hardware ? ` · ${hardware.cores} threads` : ''}</strong></div>
                <div><MemoryStick size={13} /><span>RAM</span><strong>{hardware ? `${(hardware.ramTotalMb / 1024).toFixed(1)} GB (${(hardware.ramAvailableMb / 1024).toFixed(1)} free)` : '—'}</strong></div>
                <div><Gauge size={13} /><span>GPU</span><strong>{hardware?.gpus.length ? hardware.gpus.map((gpu) => gpu.name).join(', ') : 'none detected'}</strong></div>
                <div><Activity size={13} /><span>VRAM / budget</span><strong>{hardware ? `${hardware.vramMb} MB · budget ${diagnostics?.budgetMb} MB` : '—'}</strong></div>
                <div><Cpu size={13} /><span>Profile</span><strong>{hardware?.profile}</strong></div>
                <div><Activity size={13} /><span>Renderer</span><strong>{fps ? `${fps} fps` : 'measuring…'}</strong></div>
                <div><MemoryStick size={13} /><span>Server RSS</span><strong>{diagnostics ? `${diagnostics.serverRssMb} MB` : '—'}</strong></div>
                <div><Volume2 size={13} /><span>Voice path</span><strong>{audioLabel}</strong></div>
              </div>
              {!!hardware?.reasons.length && (
                <ul className="warning-list">{hardware.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
              )}
            </Panel>
            <Panel title="Models in memory" subtitle={`${diagnostics?.residentMb ?? 0} MB resident`}>
              <ul className="resident-list">
                {diagnostics?.resident.length ? diagnostics.resident.map((model) => (
                  <li key={`${model.provider}-${model.model}`}>
                    <Chip tone="accent">{model.provider}</Chip>
                    <span>{model.model}</span>
                    <small>{model.vramMb} MB · idle {Math.round(model.idleSeconds)}s</small>
                  </li>
                )) : <Empty title="Nothing loaded">No provider is holding a model right now.</Empty>}
              </ul>
              {diagnostics?.activeTask && <p className="side-hint">active task: {diagnostics.activeTask}</p>}
            </Panel>
            <Panel title="Providers" subtitle={`mode: ${diagnostics?.mode ?? 'local'}`}>
              <ul className="provider-list">
                <li>
                  <Chip tone={diagnostics?.llm.mode === 'llm' ? 'good' : 'warn'}>
                    LLM · {diagnostics?.llm.active?.id ?? 'grounded'}
                  </Chip>
                  <span>{diagnostics?.llm.active ? diagnostics.llm.active.model : diagnostics?.llm.fallback?.detail}</span>
                </li>
                <li>
                  <Chip tone={diagnostics?.tts.active === 'system' ? 'warn' : 'good'}>TTS · {diagnostics?.tts.active}</Chip>
                  <span>{diagnostics?.tts.detail}</span>
                </li>
                <li>
                  <Chip tone={diagnostics?.asr.active === 'browser' ? 'warn' : 'good'}>ASR · {diagnostics?.asr.active}</Chip>
                  <span>{diagnostics?.asr.detail}</span>
                </li>
                <li>
                  <Chip tone="neutral">Embedder</Chip>
                  <span>{diagnostics?.embedder.active}</span>
                </li>
              </ul>
            </Panel>
            <Panel title="Latency (24h)">
              <div className="mini-stats">
                {Object.entries(diagnostics?.latency ?? {}).map(([kind, value]) => (
                  <span key={kind}>{kind}: {Math.round(value.avgMs)} ms × {value.count}</span>
                ))}
                {!Object.keys(diagnostics?.latency ?? {}).length && <span className="muted">No calls yet.</span>}
              </div>
            </Panel>
          </>
        )}

        {tab === 'fidelity' && (
          <>
            <Panel
              title="Fidelity report"
              subtitle={fidelity ? `measured · provider ${fidelity.provider}` : 'Not run yet'}
              actions={
                <button type="button" className="btn btn-ghost" onClick={() => void runFidelity()} disabled={fidelityBusy}>
                  {fidelityBusy ? <Loader2 size={13} className="spin" /> : <Brain size={13} />} run
                </button>
              }
            >
              {fidelity ? (
                <>
                  <div className="composite">
                    <strong>{fidelity.composite !== null ? percent(fidelity.composite) : '—'}</strong>
                    <p>{fidelity.compositeLabel}</p>
                  </div>
                  <ul className="metric-list">
                    <li><span>Retrieval top-3</span><strong>{percent(fidelity.measured.retrieval.top3)}</strong></li>
                    <li><span>Reply length match</span><strong>{percent(fidelity.measured.style.lengthScore)}</strong></li>
                    <li><span>Vocabulary overlap</span><strong>{percent(fidelity.measured.style.vocabularyOverlap)}</strong></li>
                    <li><span>Grounding rate</span><strong>{percent(fidelity.measured.grounding.rate)}</strong></li>
                    <li><span>Evidence explicit share</span><strong>{percent(fidelity.measured.evidence.explicitShare)}</strong></li>
                    <li><span>Voice consistency</span><strong>{fidelity.measured.voice.measured ? percent(fidelity.measured.voice.meanSimilarity) : 'needs 2+ recordings'}</strong></li>
                  </ul>
                  {!!fidelity.measured.style.replies?.length && (
                    <div className="sample-block">
                      <span className="eyebrow">GENERATED SAMPLES</span>
                      {fidelity.measured.style.replies.slice(0, 3).map((reply, index) => (
                        <p key={index}>“{reply}”</p>
                      ))}
                    </div>
                  )}
                  <div className="subjective">
                    <span className="eyebrow">SUBJECTIVE — NOT MEASURED</span>
                    <ul>
                      {fidelity.subjective.dimensions.map((dimension) => (
                        <li key={dimension.id}>
                          <span>{dimension.question}</span>
                          <strong>{dimension.score === null ? 'needs a human rater' : dimension.score}</strong>
                        </li>
                      ))}
                    </ul>
                  </div>
                  <details className="limitations">
                    <summary>What this report does not claim</summary>
                    <ul>{fidelity.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
                  </details>
                </>
              ) : (
                <Empty title="No report yet">Run a report to measure retrieval, style and grounding against the uploaded material.</Empty>
              )}
            </Panel>
          </>
        )}
      </div>
    </aside>
  );
}
