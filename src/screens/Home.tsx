import { ArrowRight, Boxes, Cpu, Mic, Plus, Sparkles, Trash2, Volume2 } from 'lucide-react';
import AvatarStage from '../components/AvatarStage';
import { Chip, formatRelative } from '../components/common';
import type { AvatarSpec, Person, SystemInfo } from '../types';

export default function Home({
  persons,
  system,
  heroSpec,
  onCreate,
  onOpen,
  onDelete,
  busy,
}: {
  persons: Person[];
  system: SystemInfo | null;
  heroSpec: AvatarSpec | null;
  onCreate: () => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
  busy: boolean;
}) {
  const llm = system?.llm;
  const tts = system?.tts;
  const asr = system?.asr;
  const hardware = system?.hardware;

  return (
    <div className="home">
      <div className="home-stage">
        <AvatarStage spec={heroSpec} ambient quality={hardware?.profile === 'performance' ? 'high' : hardware?.profile === 'balanced' ? 'medium' : 'low'} state="idle" emotion="warm" showVignette />
        <div className="home-stage-fade" aria-hidden />
      </div>

      <header className="home-top">
        <div className="brand">
          <span className="brand-mark"><Sparkles size={15} /></span>
          <span className="brand-name">persona</span>
          <span className="brand-sub">engram engine</span>
        </div>
        <div className="home-top-right">
          <span className="micro-label">
            <span className={`status-dot ${llm?.mode === 'llm' ? 'status-live' : 'status-warn'}`} />
            {llm?.mode === 'llm' ? `llm · ${llm.active?.id}` : 'grounded mode'}
          </span>
          {hardware && (
            <span className="micro-label">
              <Cpu size={11} /> {hardware.gpus.length ? `${hardware.vramMb} MB vram` : `${(hardware.ramTotalMb / 1024).toFixed(0)} GB ram`} · {hardware.profile}
            </span>
          )}
        </div>
      </header>

      <main className="home-content">
        <div className="home-hero">
          <p className="eyebrow">A PERSISTENT DIGITAL HUMAN</p>
          <h1>
            Someone you know,
            <br />
            <em>on the other side of the glass.</em>
          </h1>
          <p className="home-lede">
            Load their photographs, their voice, their messages and the things they wrote.
            Persona measures what can be measured, remembers what it is given, and builds a
            person you can sit down and talk to — tonight, and next month.
          </p>
          <div className="home-actions">
            <button type="button" className="btn btn-primary large" onClick={onCreate} disabled={busy}>
              <Plus size={16} /> Forge a digital human
            </button>
            {persons[0] && (
              <button type="button" className="btn btn-ghost large" onClick={() => onOpen(persons[0].id)}>
                Enter {persons[0].first_name}’s room <ArrowRight size={15} />
              </button>
            )}
          </div>
        </div>

        <section className="home-roster">
          <header className="roster-head">
            <h2>Engrams on this machine</h2>
            <span className="micro-label">{persons.length} stored locally</span>
          </header>
          {persons.length === 0 ? (
            <div className="roster-empty">
              <Boxes size={18} />
              <p>No one built yet. Start with a name, a few photographs and a conversation export.</p>
            </div>
          ) : (
            <ul className="roster-list">
              {persons.map((person) => {
                const summary = person.jobSummary;
                const ready = person.status === 'ready';
                return (
                  <li key={person.id} className="roster-card">
                    <button type="button" className="roster-open" onClick={() => onOpen(person.id)}>
                      <span className="roster-initials">{person.name.split(' ').map((part) => part[0]).slice(0, 2).join('')}</span>
                      <span className="roster-info">
                        <span className="roster-name">{person.name}</span>
                        <span className="roster-meta">
                          {person.evidenceTotal ?? 0} facts · {person.assetCount ?? 0} files ·
                          {' '}{formatRelative(person.updated_at)}
                        </span>
                        <span className="roster-tags">
                          <Chip tone={ready ? 'good' : 'warn'}>{ready ? 'ready to speak' : 'draft'}</Chip>
                          {summary && summary.pending > 0 && <Chip tone="accent">processing {summary.pending}</Chip>}
                          {summary && summary.failed > 0 && <Chip tone="bad">{summary.failed} failed</Chip>}
                        </span>
                      </span>
                      <ArrowRight size={16} className="roster-arrow" />
                    </button>
                    <button
                      type="button"
                      className="icon-btn subtle"
                      title="Delete this digital human and all their files"
                      onClick={() => {
                        if (window.confirm(`Delete ${person.name} and every uploaded file? This cannot be undone.`)) {
                          onDelete(person.id);
                        }
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </main>

      <footer className="home-foot">
        <div className="cap-strip">
          <div className="cap">
            <span className="cap-label">Language model</span>
            <strong>{llm?.mode === 'llm' ? `${llm.active?.label}` : 'Grounded responder'}</strong>
            <small>
              {llm?.mode === 'llm'
                ? llm.active?.model
                : 'no LLM reachable — replies composed from retrieved evidence'}
            </small>
          </div>
          <div className="cap">
            <span className="cap-label"><Volume2 size={11} /> Voice out</span>
            <strong>{tts?.active === 'system' ? 'System voice + measured prosody' : tts?.active}</strong>
            <small>{tts?.active === 'system' ? 'not a clone — install a TTS backend for that' : tts?.detail}</small>
          </div>
          <div className="cap">
            <span className="cap-label"><Mic size={11} /> Voice in</span>
            <strong>{asr?.active === 'browser' ? 'Browser speech recognition' : asr?.active}</strong>
            <small>{asr?.active === 'browser' ? 'runs through the browser vendor, not locally' : asr?.detail}</small>
          </div>
          <div className="cap">
            <span className="cap-label">Retrieval</span>
            <strong>{system?.embedder.backend === 'neural' ? 'Neural embeddings' : 'Hashed lexical + BM25'}</strong>
            <small>
              {system
                ? `${system.resources.budgetMb} MB budget · ${system.resources.residentMb} MB resident`
                : 'probing hardware…'}
            </small>
          </div>
        </div>
        <p className="home-disclaimer">
          Persona reconstructs a representation of a person from material you supply. It is not the
          person, it knows only what it was given, and it will say so if you ask.
        </p>
      </footer>
    </div>
  );
}
