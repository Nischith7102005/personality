import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Circle,
  FileAudio,
  Image as ImageIcon,
  Info,
  Loader2,
  ShieldCheck,
  Sparkles,
  Wand2,
} from 'lucide-react';
import { api, type UploadResult } from '../api';
import JobsPanel from '../components/JobsPanel';
import ReviewPanel from '../components/ReviewPanel';
import UploadDrop from '../components/UploadDrop';
import { Chip, Field, Panel, formatBytes } from '../components/common';
import { useJobs } from '../hooks/useJobs';
import type { Asset, Evidence, Person, Profile, SystemInfo } from '../types';

const STEPS = [
  { id: 'identity', label: 'Identity', blurb: 'Who are we building?' },
  { id: 'appearance', label: 'Appearance', blurb: 'Photographs and video' },
  { id: 'voice', label: 'Voice', blurb: 'Recordings of them speaking' },
  { id: 'memory', label: 'Memory', blurb: 'Writing, chat exports, documents' },
  { id: 'processing', label: 'Forge', blurb: 'Real extraction pipeline' },
  { id: 'review', label: 'Review', blurb: 'Correct anything before you meet them' },
] as const;

export default function Forge({
  system,
  onBack,
  onEnter,
}: {
  system: SystemInfo | null;
  onBack: () => void;
  onEnter: (personId: string) => void;
}) {
  const [step, setStep] = useState(0);
  const [personId, setPersonId] = useState<string | null>(null);
  const [person, setPerson] = useState<Person | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [evidence, setEvidence] = useState<Evidence[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [createdOnce, setCreatedOnce] = useState(false);
  const lastPending = useRef(0);
  const { jobs, summary, retry } = useJobs(personId);

  const [form, setForm] = useState({
    name: '',
    pronouns: 'they',
    description: '',
    consented_by: '',
    consent_statement:
      'I confirm this is my own material, or that I have the explicit permission of the person represented to build this reconstruction.',
    agreed: false,
  });

  const refresh = useCallback(async () => {
    if (!personId) return;
    try {
      const [detail, profilePayload] = await Promise.all([api.getPerson(personId), api.profile(personId)]);
      setPerson(detail.person);
      setAssets(detail.assets);
      setProfile(profilePayload.profile);
      setEvidence(profilePayload.evidence);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not refresh this digital human');
    }
  }, [personId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // When the engine finishes work, pull the rebuilt profile in.
  useEffect(() => {
    if (summary.pending === 0 && lastPending.current > 0) void refresh();
    lastPending.current = summary.pending;
  }, [summary.pending, refresh]);

  const identityValid = form.name.trim().length > 1 && form.agreed;
  const images = useMemo(() => assets.filter((asset) => asset.kind === 'image' || asset.kind === 'video'), [assets]);
  const audios = useMemo(() => assets.filter((asset) => asset.kind === 'audio'), [assets]);
  const documents = useMemo(() => assets.filter((asset) => asset.kind === 'document'), [assets]);

  const createPerson = async () => {
    if (!identityValid) {
      setError('A name and the consent confirmation are required before anything is processed.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const payload = await api.createPerson({
        name: form.name.trim(),
        description: form.description.trim(),
        pronouns: form.pronouns,
        consent_statement: form.consent_statement.trim(),
        consented_by: form.consented_by.trim() || form.name.trim(),
      });
      setPersonId(payload.person.id);
      setPerson(payload.person);
      setCreatedOnce(true);
      setStep(1);
      setNotice(`${payload.person.first_name} exists now. Add material — everything is processed locally.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create this digital human');
    } finally {
      setBusy(false);
    }
  };

  const onUploaded = (result: UploadResult) => {
    setAssets((current) => [result.asset, ...current]);
    setNotice(
      result.job
        ? `${result.asset.filename} queued · ${result.job.label}`
        : `${result.asset.filename} stored`,
    );
  };

  const removeAsset = async (assetId: string) => {
    try {
      await api.deleteAsset(assetId);
      setAssets((current) => current.filter((asset) => asset.id !== assetId));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not remove that file');
    }
  };

  const goNext = async () => {
    setError(null);
    if (step === 0) {
      await createPerson();
      return;
    }
    if (step === 3) {
      // Entering the forge: make sure the profile reflects everything uploaded.
      if (personId) void api.rebuildProfile(personId).catch(() => undefined);
    }
    setStep((current) => Math.min(STEPS.length - 1, current + 1));
  };

  const goBack = () => {
    setError(null);
    if (step === 0) onBack();
    else setStep((current) => current - 1);
  };

  const stepComplete = (index: number) => {
    if (index === 0) return createdOnce;
    if (index === 1) return images.length > 0;
    if (index === 2) return audios.length > 0;
    if (index === 3) return documents.length > 0;
    if (index === 4) return summary.pending === 0 && (profile?.evidenceSummary.total ?? 0) > 0;
    return (profile?.evidenceSummary.total ?? 0) > 0;
  };

  const canAdvance =
    step === 0 ? identityValid && !busy : step === 4 ? summary.pending === 0 : true;

  return (
    <div className="forge">
      <header className="forge-top">
        <button type="button" className="btn btn-quiet" onClick={onBack}>
          <ArrowLeft size={15} /> home
        </button>
        <div className="forge-title">
          <span className="eyebrow">FORGE A DIGITAL HUMAN</span>
          <h1>{person ? person.name : 'A new engram'}</h1>
        </div>
        <div className="forge-top-right">
          {personId && <Chip tone={person?.status === 'ready' ? 'good' : 'warn'}>{person?.status ?? 'draft'}</Chip>}
          <Chip>{profile?.evidenceSummary.total ?? 0} facts</Chip>
        </div>
      </header>

      <div className="forge-body">
        <nav className="forge-rail" aria-label="Creation steps">
          {STEPS.map((item, index) => {
            const done = stepComplete(index);
            const active = index === step;
            return (
              <button
                key={item.id}
                type="button"
                className={`rail-step ${active ? 'active' : ''} ${done ? 'done' : ''}`}
                onClick={() => {
                  if (index === 0 || personId) setStep(index);
                }}
                disabled={index > 0 && !personId}
              >
                <span className="rail-marker">
                  {done ? <Check size={13} /> : active ? <Circle size={9} /> : <span>{index + 1}</span>}
                </span>
                <span className="rail-text">
                  <strong>{item.label}</strong>
                  <small>{item.blurb}</small>
                </span>
              </button>
            );
          })}
        </nav>

        <main className="forge-main">
          {error && (
            <div className="banner banner-bad">
              <Info size={15} /> {error}
            </div>
          )}
          {notice && !error && (
            <div className="banner banner-info">
              <Sparkles size={15} /> {notice}
              <button type="button" className="text-btn" onClick={() => setNotice(null)}>dismiss</button>
            </div>
          )}

          {step === 0 && (
            <div className="step">
              <Panel
                title="Who is this?"
                subtitle="A name is enough to start. The rest is measured from what you upload, never guessed."
              >
                <div className="form-grid">
                  <Field label="Full name" hint="required">
                    <input
                      className="input"
                      value={form.name}
                      onChange={(event) => setForm({ ...form, name: event.target.value })}
                      placeholder="e.g. Aarav Mehta"
                      autoFocus
                    />
                  </Field>
                  <Field label="Pronouns">
                    <select
                      className="select"
                      value={form.pronouns}
                      onChange={(event) => setForm({ ...form, pronouns: event.target.value })}
                    >
                      <option value="they">they / them</option>
                      <option value="he">he / him</option>
                      <option value="she">she / her</option>
                    </select>
                  </Field>
                </div>
                <Field label="In one or two lines, who are they?" hint="optional context, not a personality source">
                  <textarea
                    className="input textarea"
                    rows={3}
                    value={form.description}
                    onChange={(event) => setForm({ ...form, description: event.target.value })}
                    placeholder="A product designer in Bengaluru who spends weekends on a bicycle."
                  />
                </Field>
              </Panel>

              <Panel
                title="Consent, first"
                subtitle="This engine will clone a voice and reconstruct a person. That requires permission, recorded explicitly."
                tone="warn"
              >
                <div className="consent">
                  <ShieldCheck size={18} />
                  <div>
                    <p>{form.consent_statement}</p>
                    <div className="form-grid">
                      <Field label="Who is granting it?">
                        <input
                          className="input"
                          value={form.consented_by}
                          onChange={(event) => setForm({ ...form, consented_by: event.target.value })}
                          placeholder="The person's name, or your own if it is you"
                        />
                      </Field>
                      <label className="checkbox-row">
                        <input
                          type="checkbox"
                          checked={form.agreed}
                          onChange={(event) => setForm({ ...form, agreed: event.target.checked })}
                        />
                        <span>I have read the above and I am authorised to do this.</span>
                      </label>
                    </div>
                  </div>
                </div>
                <p className="hint-line">
                  The reconstruction is always labelled as a reconstruction. It will not present itself
                  as the living person, and it cannot know anything that was not uploaded.
                </p>
              </Panel>
            </div>
          )}

          {step === 1 && personId && (
            <div className="step">
              <Panel
                title="Appearance"
                subtitle="Front-facing shots work best. Each photograph is measured for skin, hair and eye colour, face proportions and lighting."
              >
                <UploadDrop
                  personId={personId}
                  accept="image/*,video/*"
                  label="Drop photographs or a short video"
                  hint="JPG, PNG, HEIC, WEBP · video: MP4, MOV, WEBM"
                  assets={images}
                  onUploaded={onUploaded}
                  onDelete={removeAsset}
                  showAnalysis
                />
                <p className="hint-line">
                  <Info size={12} /> These are colour and proportion measurements, not photogrammetry. The
                  3D figure is a stylised human built from them — import a captured GLB in the room for a
                  photoreal mesh.
                </p>
              </Panel>
              {profile?.appearance.available && (
                <Panel title="Measured so far">
                  <div className="swatch-row">
                    {([
                      ['skin', profile.appearance.skin],
                      ['hair', profile.appearance.hair],
                      ['eyes', profile.appearance.eye],
                      ['lips', profile.appearance.lip],
                    ] as const).map(([label, value]) => (
                      <div key={label} className="swatch-block">
                        <i style={{ background: value || '#333' }} />
                        <span>{label}</span>
                        <code>{value}</code>
                      </div>
                    ))}
                  </div>
                </Panel>
              )}
            </div>
          )}

          {step === 2 && personId && (
            <div className="step">
              <Panel
                title="Voice"
                subtitle="Two to three minutes of clean speech is plenty. Pitch, rhythm, pauses, formants and timbre are measured from it."
              >
                <UploadDrop
                  personId={personId}
                  accept="audio/*,video/*"
                  label="Drop voice recordings"
                  hint="WAV, MP3, M4A, OGG, FLAC — or a video with speech in it"
                  assets={audios}
                  onUploaded={onUploaded}
                  onDelete={removeAsset}
                />
              </Panel>

              {profile?.voice.available ? (
                <Panel title="Voice identity measured" subtitle={profile.voice.measurementNote}>
                  <div className="stat-grid">
                    <div><span>Pitch</span><strong>{profile.voice.pitchHz} Hz</strong></div>
                    <div><span>Variability</span><strong>{profile.voice.pitchVariabilityHz} Hz</strong></div>
                    <div><span>Syllables</span><strong>{profile.voice.syllableRate}/s</strong></div>
                    <div><span>Pauses</span><strong>{Math.round(profile.voice.pauseMeanMs || 0)} ms</strong></div>
                    <div><span>Jitter</span><strong>{profile.voice.jitter}</strong></div>
                    <div><span>Timbre</span><strong>{profile.voice.brightness}</strong></div>
                  </div>
                </Panel>
              ) : (
                <Panel title="Nothing measured yet" tone="quiet">
                  <p className="hint-line">
                    Upload a recording to measure the voice. Without one the digital human speaks with
                    the system voice and neutral prosody.
                  </p>
                </Panel>
              )}

              <Panel title="Turning measurements into a voice" subtitle="what is actually possible on this machine">
                <ul className="capability-notes">
                  <li>
                    <Chip tone={system?.tts.active === 'system' ? 'warn' : 'good'}>current: {system?.tts.active}</Chip>
                    <span>{system?.tts.detail}</span>
                  </li>
                  <li>
                    <Chip tone={system?.tts.active === 'http' ? 'good' : 'neutral'}>clone server</Chip>
                    <span>{system?.tts.http.detail}</span>
                  </li>
                  <li>
                    <Chip tone="neutral">hardware</Chip>
                    <span>{system?.tts.hardwareNote}</span>
                  </li>
                </ul>
                <p className="hint-line">
                  <Info size={12} /> The recordings you upload are stored locally and used as the
                  reference sample for whichever TTS backend is configured. Nothing is sent anywhere
                  else.
                </p>
              </Panel>
            </div>
          )}

          {step === 3 && personId && (
            <div className="step">
              <Panel
                title="What is in their head"
                subtitle="Journals, chat exports, emails, transcripts, notes. Personality and memories are extracted with source excerpts."
              >
                <UploadDrop
                  personId={personId}
                  accept=".txt,.md,.markdown,.json,.csv,.tsv,.pdf,.docx,.eml,.html,.htm,.vtt,.srt"
                  label="Drop documents or a chat export"
                  hint="WhatsApp .txt exports, JSON chats, PDF, DOCX, CSV, Markdown, email"
                  assets={documents}
                  onUploaded={onUploaded}
                  onDelete={removeAsset}
                />
                <div className="format-grid">
                  <div><FileAudio size={13} /><span>WhatsApp export</span><small>tap the chat → Export chat → without media</small></div>
                  <div><ImageIcon size={13} /><span>Journal / notes</span><small>Markdown or text, in their own words</small></div>
                  <div><Sparkles size={13} /><span>Chat JSON</span><small>any array of {`{author, text}`} messages</small></div>
                </div>
              </Panel>
              <Panel title="How this is processed" tone="quiet">
                <ol className="pipeline-list">
                  <li><strong>Extract</strong> text with page/paragraph/line locations</li>
                  <li><strong>Measure</strong> message length, emoji, contractions, characteristic phrases</li>
                  <li><strong>Find facts</strong> with pattern rules and, if an LLM is reachable, a model pass whose every quote is verified against the source</li>
                  <li><strong>Index</strong> into SQLite with embeddings for retrieval</li>
                </ol>
              </Panel>
            </div>
          )}

          {step === 4 && personId && (
            <div className="step">
              <Panel
                title="Forging"
                subtitle="Every stage below comes from the engine as it runs. Nothing is animated for show."
                actions={
                  <button type="button" className="btn btn-ghost" onClick={() => void refresh()}>
                    refresh
                  </button>
                }
              >
                <JobsPanel jobs={jobs} summary={summary} onRetry={retry} limit={16} />
              </Panel>
              <div className="forge-stats">
                <div><span>Facts</span><strong>{profile?.evidenceSummary.total ?? 0}</strong></div>
                <div><span>Explicit</span><strong>{profile?.evidenceSummary.explicit ?? 0}</strong></div>
                <div><span>Memories</span><strong>{person ? person.assetCount ?? 0 : 0}</strong></div>
                <div><span>Documents</span><strong>{documents.length}</strong></div>
                <div><span>Photos</span><strong>{images.length}</strong></div>
                <div><span>Recordings</span><strong>{audios.length}</strong></div>
              </div>
              <Panel title="Rebuild on demand" tone="quiet">
                <p className="hint-line">
                  Profile synthesis re-reads every stored fact. Use it after corrections, or if an
                  earlier job failed.
                </p>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={async () => {
                    if (!personId) return;
                    try {
                      await api.rebuildProfile(personId);
                      setNotice('Rebuild queued.');
                    } catch (err) {
                      setError(err instanceof Error ? err.message : 'Could not queue a rebuild');
                    }
                  }}
                >
                  <Wand2 size={14} /> Rebuild personality profile
                </button>
              </Panel>
            </div>
          )}

          {step === 5 && personId && profile && (
            <div className="step">
              <ReviewPanel personId={personId} profile={profile} evidence={evidence} onRefresh={refresh} />
              <div className="enter-bar">
                <div>
                  <span className="eyebrow">READY WHEN YOU ARE</span>
                  <p>
                    {profile.evidenceSummary.total} facts · {profile.memories.length} memories ·{' '}
                    {profile.voice.available ? 'voice measured' : 'no voice measured'}
                  </p>
                </div>
                <button type="button" className="btn btn-primary large" onClick={() => onEnter(personId)}>
                  <Sparkles size={16} /> Enter the room
                </button>
              </div>
            </div>
          )}

          {step === 5 && !profile && (
            <div className="step">
              <Panel title="Nothing to review yet">
                <p className="hint-line">Upload at least one document so there is something to reconstruct.</p>
              </Panel>
            </div>
          )}

          <footer className="forge-foot">
            <button type="button" className="btn btn-quiet" onClick={goBack}>
              <ArrowLeft size={15} /> back
            </button>
            <div className="forge-foot-meta">
              {step === 4 && summary.pending > 0 && (
                <span className="micro-label"><Loader2 size={11} className="spin" /> {summary.pending} running</span>
              )}
              {step > 0 && <span className="micro-label">step {step + 1} / {STEPS.length}</span>}
            </div>
            {step < STEPS.length - 1 && (
              <button type="button" className="btn btn-primary" onClick={() => void goNext()} disabled={!canAdvance || busy}>
                {busy ? <Loader2 size={15} className="spin" /> : null}
                {step === 0 ? 'Create and continue' : step === 4 ? 'Review what was built' : 'Continue'}
                <ArrowRight size={15} />
              </button>
            )}
          </footer>
        </main>
      </div>
    </div>
  );
}
