import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Brain,
  Check,
  Ear,
  Eye,
  MessageSquare,
  Plus,
  Quote,
  Trash2,
  Users,
} from 'lucide-react';
import { api } from '../api';
import type { Evidence, Profile } from '../types';
import { Chip, Empty, Meter, Panel, Tabs, percent } from './common';

type TabId = 'identity' | 'personality' | 'communication' | 'memories' | 'relationships' | 'appearance' | 'evidence';

const CATEGORY_LABEL: Record<string, string> = {
  identity: 'Identity',
  personality: 'Character',
  communication: 'Speech habits',
  memory: 'Memory',
  relationship: 'Relationships',
  opinion: 'Opinion',
  interest: 'Interest',
};

function ConfidenceChip({ item }: { item: { confidence: number; basis: string } }) {
  const tone = item.basis === 'inferred' ? 'warn' : item.confidence > 0.75 ? 'good' : 'neutral';
  return (
    <Chip tone={tone} title={`${item.basis} · confidence ${Math.round(item.confidence * 100)}%`}>
      {item.basis === 'inferred' ? 'inferred' : 'stated'} · {Math.round(item.confidence * 100)}%
    </Chip>
  );
}

function FactRow({
  item,
  onDelete,
  onAdjust,
}: {
  item: Evidence;
  onDelete?: (id: string) => void;
  onAdjust?: (id: string, confidence: number) => void;
}) {
  return (
    <li className="fact-row">
      <div className="fact-main">
        <p className="fact-text">{item.fact}</p>
        <div className="fact-meta">
          <ConfidenceChip item={item} />
          {item.location && <span className="fact-source">{item.source_label || 'source'} · {item.location}</span>}
          {item.occurred_at && <span className="fact-source">{item.occurred_at}</span>}
          <span className="fact-extractor">{item.extractor}</span>
        </div>
        {item.excerpt && item.excerpt !== item.fact && (
          <p className="fact-excerpt"><Quote size={11} /> {item.excerpt.slice(0, 220)}</p>
        )}
      </div>
      <div className="fact-actions">
        {onAdjust && (
          <button
            type="button"
            className="icon-btn subtle"
            title="This looks right — raise confidence"
            onClick={() => onAdjust(item.id, Math.min(1, item.confidence + 0.15))}
          >
            <Check size={13} />
          </button>
        )}
        {onDelete && (
          <button type="button" className="icon-btn subtle" title="Delete this fact" onClick={() => onDelete(item.id)}>
            <Trash2 size={13} />
          </button>
        )}
      </div>
    </li>
  );
}

export default function ReviewPanel({
  personId,
  profile,
  evidence,
  onRefresh,
}: {
  personId: string;
  profile: Profile;
  evidence: Evidence[];
  onRefresh: () => Promise<void> | void;
}) {
  const [tab, setTab] = useState<TabId>('identity');
  const [category, setCategory] = useState<string>('all');
  const [draft, setDraft] = useState('');
  const [draftCategory, setDraftCategory] = useState('memory');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const style = profile.communication.style;
  const filtered = useMemo(
    () => (category === 'all' ? evidence : evidence.filter((item) => item.category === category)),
    [evidence, category],
  );

  const remove = async (id: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.deleteEvidence(id);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete that fact');
    } finally {
      setBusy(false);
    }
  };

  const adjust = async (id: string, confidence: number) => {
    try {
      await api.patchEvidence(id, { confidence });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update confidence');
    }
  };

  const addFact = async () => {
    if (!draft.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.addEvidence(personId, {
        category: draftCategory,
        fact: draft.trim(),
        confidence: 1,
        basis: 'explicit',
      });
      setDraft('');
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not add that fact');
    } finally {
      setBusy(false);
    }
  };

  const tabs: { id: TabId; label: string; badge?: number }[] = [
    { id: 'identity', label: 'Identity' },
    { id: 'personality', label: 'Personality' },
    { id: 'communication', label: 'Voice & style' },
    { id: 'memories', label: 'Memories', badge: profile.memories.length },
    { id: 'relationships', label: 'People', badge: profile.relationships.length },
    { id: 'appearance', label: 'Body' },
    { id: 'evidence', label: 'All facts', badge: evidence.length },
  ];

  return (
    <div className="review">
      <Tabs tabs={tabs} active={tab} onChange={setTab} />

      {error && (
        <p className="inline-error">
          <AlertTriangle size={14} /> {error}
        </p>
      )}

      {tab === 'identity' && (
        <div className="review-grid">
          <Panel title="Who they are" subtitle="Identity claims extracted from the material">
            <dl className="identity-grid">
              <div><dt>Name</dt><dd>{profile.identity.name}</dd></div>
              <div><dt>Goes by</dt><dd>{profile.identity.firstName}</dd></div>
              <div><dt>Pronouns</dt><dd>{profile.identity.pronouns}</dd></div>
              <div><dt>Work</dt><dd>{profile.identity.role || <em>not found</em>}</dd></div>
              <div><dt>Based in</dt><dd>{profile.identity.location || <em>not found</em>}</dd></div>
              <div><dt>Education</dt><dd>{profile.identity.education || <em>not found</em>}</dd></div>
            </dl>
            {profile.identity.description && <p className="review-description">{profile.identity.description}</p>}
            <div className="review-summary">
              <Chip tone="good">{profile.evidenceSummary.explicit} stated</Chip>
              <Chip tone="warn">{profile.evidenceSummary.inferred} inferred</Chip>
              <Chip>mean confidence {percent(profile.evidenceSummary.averageConfidence)}</Chip>
            </div>
          </Panel>
          <Panel title="Identity facts" subtitle="Delete anything that is wrong; the profile rebuilds immediately">
            <ul className="fact-list">
              {profile.identity.facts.map((fact) => (
                <FactRow key={fact.id} item={fact} onDelete={remove} onAdjust={adjust} />
              ))}
              {!profile.identity.facts.length && <Empty title="Nothing yet">Upload a bio, journal or chat export.</Empty>}
            </ul>
          </Panel>
        </div>
      )}

      {tab === 'personality' && (
        <div className="review-grid">
          <Panel title="Temperament" subtitle={profile.personality.temperament.summary}>
            <div className="meter-stack">
              {profile.personality.traits.map((trait) => (
                <Meter
                  key={trait.name}
                  label={trait.name}
                  value={trait.value}
                  caption={trait.basis === 'measured' ? 'measured from chat statistics' : trait.method}
                />
              ))}
            </div>
          </Panel>
          <div className="review-column">
            <Panel title="Values & humour">
              <div className="chip-row">
                {profile.personality.values.map((value) => (
                  <Chip key={value.value} tone="accent">{value.value} · {value.mentions}</Chip>
                ))}
                {!profile.personality.values.length && <span className="muted">No recurring values detected.</span>}
              </div>
              <p className="review-note">{profile.personality.humour.note}</p>
              <div className="chip-row">
                {profile.personality.humour.styles.map((styleItem) => (
                  <Chip key={styleItem.style} tone="warm">{styleItem.style} · {styleItem.mentions}</Chip>
                ))}
              </div>
            </Panel>
            <Panel title="Self-descriptions">
              <ul className="fact-list">
                {profile.personality.selfDescriptions.map((fact) => (
                  <FactRow key={fact.id} item={fact} onDelete={remove} onAdjust={adjust} />
                ))}
                {!profile.personality.selfDescriptions.length && <Empty title="None found" />}
              </ul>
            </Panel>
          </div>
        </div>
      )}

      {tab === 'communication' && (
        <div className="review-grid">
          <Panel
            title="Measured speech habits"
            subtitle={style.measured ? `From ${style.samples?.length ?? 0} sample messages` : 'No chat export supplied'}
          >
            {style.measured ? (
              <div className="stat-grid">
                <div><span>Avg message</span><strong>{style.avgWords} words</strong></div>
                <div><span>Median</span><strong>{style.medianWords} words</strong></div>
                <div><span>Questions</span><strong>{percent(style.questionRate)}</strong></div>
                <div><span>Emoji / msg</span><strong>{style.emojiPerMessage}</strong></div>
                <div><span>Contractions</span><strong>{style.contractionsPer100Words} / 100w</strong></div>
                <div><span>Register</span><strong>{style.formality}</strong></div>
                <div><span>Sarcasm markers</span><strong>{percent((style as unknown as { sarcasmMarkersPer100Messages?: number }).sarcasmMarkersPer100Messages ?? 0)}</strong></div>
                <div><span>Reply length</span><strong>{style.targetResponseLength}</strong></div>
              </div>
            ) : (
              <Empty title="Style not measured">
                Upload a WhatsApp or JSON chat export to measure how this person actually writes.
              </Empty>
            )}
            {!!style.characteristicPhrases?.length && (
              <div className="phrase-cloud">
                {style.characteristicPhrases.slice(0, 10).map((phrase) => (
                  <span key={phrase.phrase} className="phrase">“{phrase.phrase}”</span>
                ))}
              </div>
            )}
            {!!style.samples?.length && (
              <ul className="sample-list">
                {style.samples.slice(0, 5).map((sample, index) => (
                  <li key={index}><MessageSquare size={12} /> {sample}</li>
                ))}
              </ul>
            )}
          </Panel>
          <div className="review-column">
            <Panel title="Interests" subtitle="Only what the material supports">
              <ul className="tag-list">
                {profile.communication.interests.map((interest) => (
                  <li key={interest.label}>
                    <span>{interest.label}</span>
                    <Chip tone={interest.basis === 'explicit' ? 'good' : 'warn'}>{Math.round(interest.confidence * 100)}%</Chip>
                  </li>
                ))}
                {!profile.communication.interests.length && <Empty title="No interests detected" />}
              </ul>
            </Panel>
            <Panel title="Opinions">
              <ul className="fact-list">
                {profile.communication.opinions.map((opinion) => (
                  <li key={opinion.id} className="fact-row">
                    <div className="fact-main">
                      <p className="fact-text">{opinion.fact}</p>
                      <div className="fact-meta">
                        <Chip tone={opinion.stance === 'negative' ? 'bad' : opinion.stance === 'positive' ? 'good' : 'neutral'}>
                          {opinion.stance}
                        </Chip>
                        <ConfidenceChip item={opinion} />
                      </div>
                    </div>
                    <button type="button" className="icon-btn subtle" onClick={() => remove(opinion.id)} title="Delete">
                      <Trash2 size={13} />
                    </button>
                  </li>
                ))}
                {!profile.communication.opinions.length && <Empty title="No opinions recorded" />}
              </ul>
            </Panel>
          </div>
        </div>
      )}

      {tab === 'memories' && (
        <Panel
          title="Stored memories"
          subtitle="Every memory is traceable to a source. Delete anything they would not want remembered."
        >
          <ul className="fact-list">
            {profile.memories.map((memory) => (
              <FactRow key={memory.id} item={memory} onDelete={remove} onAdjust={adjust} />
            ))}
            {!profile.memories.length && (
              <Empty title="No memories yet">Stories, journals and chat messages become memories.</Empty>
            )}
          </ul>
        </Panel>
      )}

      {tab === 'relationships' && (
        <Panel title="People in their life" subtitle="Extracted only where the material names a relationship">
          <div className="relationship-grid">
            {profile.relationships.map((relationship) => (
              <article key={relationship.id} className="relationship-card">
                <header>
                  <Users size={14} />
                  <strong>{relationship.personName || relationship.relation}</strong>
                  <ConfidenceChip item={relationship} />
                </header>
                <p>{relationship.fact}</p>
                <button type="button" className="text-btn" onClick={() => remove(relationship.id)}>
                  <Trash2 size={12} /> remove
                </button>
              </article>
            ))}
            {!profile.relationships.length && <Empty title="No relationships found" />}
          </div>
        </Panel>
      )}

      {tab === 'appearance' && (
        <div className="review-grid">
          <Panel title="Appearance measurements" subtitle={profile.appearance.measurementNote || 'No photographs measured'}>
            {profile.appearance.available ? (
              <>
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
                      <code>{value || '—'}</code>
                    </div>
                  ))}
                </div>
                <div className="stat-grid">
                  <div><span>Photos used</span><strong>{profile.appearance.usablePhotos}/{profile.appearance.photos}</strong></div>
                  <div><span>Face ratio</span><strong>{profile.appearance.faceAspect?.toFixed(2)}</strong></div>
                  <div><span>Jaw ratio</span><strong>{profile.appearance.jawRatio?.toFixed(2)}</strong></div>
                  <div><span>Confidence</span><strong>{percent(profile.appearance.confidence)}</strong></div>
                </div>
                {!!profile.appearance.warnings?.length && (
                  <ul className="warning-list">
                    {profile.appearance.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                  </ul>
                )}
              </>
            ) : (
              <Empty title="No face measured">{profile.appearance.reason}</Empty>
            )}
          </Panel>
          <Panel title="Voice measurements" subtitle={profile.voice.measurementNote || 'No recordings analysed'}>
            {profile.voice.available ? (
              <div className="stat-grid">
                <div><span>Pitch</span><strong>{profile.voice.pitchHz} Hz</strong></div>
                <div><span>Range</span><strong>{profile.voice.pitchRangeHz?.join('–')} Hz</strong></div>
                <div><span>Variability</span><strong>{profile.voice.pitchVariabilityHz} Hz</strong></div>
                <div><span>Syllable rate</span><strong>{profile.voice.syllableRate}/s</strong></div>
                <div><span>Pauses</span><strong>{Math.round(profile.voice.pauseMeanMs || 0)} ms</strong></div>
                <div><span>Formants</span><strong>{profile.voice.formantsHz?.map((f) => Math.round(f)).join(' / ')}</strong></div>
                <div><span>Jitter</span><strong>{profile.voice.jitter}</strong></div>
                <div><span>Timbre</span><strong>{profile.voice.brightness}</strong></div>
              </div>
            ) : (
              <Empty title="No voice measured">{profile.voice.reason}</Empty>
            )}
            <div className="review-summary">
              <Chip tone={profile.avatar.source === 'measured' ? 'good' : 'warn'}>
                avatar: {profile.avatar.source}
              </Chip>
              <Chip><Eye size={11} /> {profile.appearance.faceAspect ? 'procedural mesh' : 'default mesh'}</Chip>
              <Chip><Ear size={11} /> {profile.voice.available ? 'prosody matched' : 'system voice'}</Chip>
            </div>
          </Panel>
        </div>
      )}

      {tab === 'evidence' && (
        <Panel
          title="Every extracted fact"
          subtitle={`${evidence.length} facts with provenance, confidence and stated/inferred basis`}
          actions={
            <select className="select" value={category} onChange={(event) => setCategory(event.target.value)}>
              <option value="all">All categories</option>
              {Object.entries(CATEGORY_LABEL).map(([id, label]) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </select>
          }
        >
          <div className="add-fact">
            <select className="select" value={draftCategory} onChange={(event) => setDraftCategory(event.target.value)}>
              {Object.entries(CATEGORY_LABEL).map(([id, label]) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </select>
            <input
              className="input"
              value={draft}
              placeholder="Add something you know is true, in their voice"
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') void addFact();
              }}
            />
            <button type="button" className="btn btn-ghost" onClick={() => void addFact()} disabled={busy || !draft.trim()}>
              <Plus size={14} /> Add
            </button>
          </div>
          <ul className="fact-list">
            {filtered.map((item) => (
              <FactRow key={item.id} item={item} onDelete={remove} onAdjust={adjust} />
            ))}
            {!filtered.length && <Empty title="No facts in this category" />}
          </ul>
        </Panel>
      )}

      <div className="review-limitations">
        <header><Brain size={14} /> What this model does not claim</header>
        <ul>
          {profile.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}
        </ul>
      </div>
    </div>
  );
}
