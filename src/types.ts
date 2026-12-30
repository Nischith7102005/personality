export type PersonStatus = 'draft' | 'ready' | 'processing';

export interface Person {
  id: string;
  name: string;
  first_name: string;
  pronouns: string;
  description: string;
  status: PersonStatus | string;
  avatar_model?: string | null;
  created_at: number;
  updated_at: number;
  assetCount?: number;
  evidenceTotal?: number;
  jobSummary?: JobSummary;
}

export interface Consent {
  id: string;
  kind: string;
  statement: string;
  granted_by: string;
  created_at: number;
}

export interface Asset {
  id: string;
  kind: 'image' | 'audio' | 'video' | 'document' | 'avatar_model';
  filename: string;
  mime: string;
  size: number;
  status: string;
  createdAt: number;
  analysis?: {
    faceFound?: boolean;
    skinHex?: string;
    hairHex?: string;
    cropUrl?: string | null;
  } | null;
  audio?: {
    duration?: number;
    f0Median?: number;
    syllableRate?: number;
    speechRatio?: number;
  } | null;
  style?: boolean;
  transcriptChars?: number;
  warnings?: string[];
  rawUrl?: string;
}

export interface Job {
  id: string;
  person_id: string;
  asset_id?: string | null;
  kind: string;
  label: string;
  status: 'queued' | 'running' | 'done' | 'error';
  progress: number;
  stage: string;
  detail: string;
  error?: string | null;
  attempts: number;
  created_at: number;
  started_at?: number | null;
  finished_at?: number | null;
}

export interface JobSummary {
  counts: Record<string, number>;
  active: { id: string; label: string; stage: string; progress: number } | null;
  pending: number;
  failed: number;
}

export interface Evidence {
  id: string;
  category: string;
  fact: string;
  excerpt: string;
  source_asset?: string | null;
  source_label: string;
  location: string;
  confidence: number;
  basis: 'explicit' | 'inferred';
  occurred_at?: string | null;
  extractor: string;
}

export interface Trait {
  name: string;
  value: number;
  evidenceCount?: number;
  basis?: string;
  method?: string;
}

export interface AppearanceProfile {
  available: boolean;
  reason?: string;
  skin?: string;
  hair?: string;
  eye?: string;
  lip?: string;
  faceAspect?: number;
  jawRatio?: number;
  foreheadRatio?: number;
  confidence?: number;
  photos?: number;
  usablePhotos?: number;
  measurementNote?: string;
  crops?: string[];
  warnings?: string[];
}

export interface VoiceProfile {
  available: boolean;
  reason?: string;
  pitchHz?: number;
  pitchRangeHz?: number[];
  pitchVariabilityHz?: number;
  jitter?: number;
  shimmer?: number;
  syllableRate?: number;
  pauseMeanMs?: number;
  formantsHz?: number[];
  brightness?: string;
  recordings?: number;
  totalSeconds?: number;
  measurementNote?: string;
  prosodyPlan?: { rate: number; pitch: number; style: string };
}

export interface CommunicationStyle {
  measured: boolean;
  reason?: string;
  avgWords?: number;
  medianWords?: number;
  emojiPerMessage?: number;
  questionRate?: number;
  exclamationRate?: number;
  contractionsPer100Words?: number;
  lowercaseStartRate?: number;
  ellipsisRate?: number;
  formality?: string;
  targetResponseLength?: 'short' | 'medium' | 'long';
  topEmoji?: string[];
  characteristicPhrases?: { phrase: string; count: number }[];
  vocabulary?: string[];
  samples?: string[];
}

export interface Profile {
  identity: {
    name: string;
    firstName: string;
    pronouns: string;
    description: string;
    role: string;
    location: string;
    education: string;
    workplace: string;
    facts: Evidence[];
  };
  personality: {
    traits: Trait[];
    values: { value: string; mentions: number }[];
    humour: { styles: { style: string; mentions: number }[]; sarcasmIndex: number; note: string };
    temperament: { label: string; summary: string; energy: number; warmth: number; formality: number };
    socialBehaviour: string;
    selfDescriptions: Evidence[];
  };
  communication: {
    style: CommunicationStyle;
    vocabulary: string[];
    characteristicPhrases: { phrase: string; count: number }[];
    samples: string[];
    interests: { label: string; confidence: number; basis: string; source: string }[];
    opinions: { id: string; fact: string; confidence: number; stance: string; basis: string }[];
    values: { value: string; mentions: number }[];
  };
  relationships: {
    id: string;
    fact: string;
    relation: string;
    personName?: string | null;
    confidence: number;
    basis: string;
  }[];
  memories: Evidence[];
  appearance: AppearanceProfile;
  voice: VoiceProfile;
  avatar: AvatarSpec;
  evidenceSummary: {
    total: number;
    explicit: number;
    inferred: number;
    averageConfidence: number;
    byCategory: Record<string, number>;
  };
  extractors: Record<string, unknown>;
  limitations: string[];
  generatedAt: number | null;
}

export interface AvatarSpec {
  source: 'measured' | 'default' | string;
  confidence?: number;
  colors: { skin: string; hair: string; eye: string; lip: string; accent: string };
  proportions: { faceWidth: number; jawWidth: number; foreheadWidth: number; headHeight: number };
  hairStyle?: string;
  build?: string;
  clothing?: { jacket: string; shirt: string; trim: string };
  measurementNote?: string;
  warnings?: string[];
}

export interface Memory {
  id: string;
  text: string;
  kind: string;
  importance: number;
  source: string;
  created_at: number;
  score?: number;
  matchedTerms?: string[];
  semantic?: number;
  lexical?: number;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  createdAt?: number;
  meta?: Record<string, unknown>;
  streaming?: boolean;
  provider?: string;
  grounding?: { id: string; text: string; score: number; source: string }[];
}

export interface Conversation {
  id: string;
  person_id: string;
  title: string;
  summary: string;
  started_at: number;
  updated_at: number;
  messageCount?: number;
}

export interface VisemeFrame {
  t: number;
  d: number;
  v: string;
  s: number;
}

export interface SpeakPlan {
  mode: 'audio' | 'script';
  provider: string;
  audio_base64?: string | null;
  mime: string;
  script: { rate: number; pitch: number; volume: number; pauses: number[]; style: string } | null;
  visemes: VisemeFrame[];
  detail: string;
  clone_similarity_note: string;
}

export interface LlmCapability {
  active: { id: string; label: string; model: string } | null;
  mode: 'llm' | 'grounded';
  ollama: { url: string; reachable: boolean; models: string[]; requestedModel: string; detail: string };
  openaiCompatible: { baseUrl: string; model: string; hasKey: boolean; detail: string };
  llamacpp: { url: string | null; model: string; detail: string };
  fallback?: { id: string; label: string; detail: string };
}

export interface TtsCapability {
  active: 'http' | 'piper' | 'system' | string;
  detail: string;
  http: { url: string | null; detail: string; protocol: Record<string, unknown> };
  piper: { binary: string | null; model: string | null; detail: string };
  system: { detail: string };
  licensing: Record<string, string>;
  hardwareNote: string;
}

export interface AsrCapability {
  active: string;
  detail: string;
  fasterWhisper: { installed: boolean; detail: string };
  http: { url: string | null; detail: string };
  browser: { detail: string };
}

export interface SystemInfo {
  hardware: {
    cpu: string;
    cores: number;
    ramTotalMb: number;
    ramAvailableMb: number;
    gpus: { vendor: string; name: string; vramMb: number }[];
    vramMb: number;
    profile: 'performance' | 'balanced' | 'compatibility';
    reasons: string[];
    ffmpeg: string | null;
    platform: string;
  };
  resources: {
    budgetMb: number;
    residentMb: number;
    resident: { provider: string; model: string; vramMb: number; idleSeconds: number }[];
    serverRssMb: number;
    activeTask: string | null;
  };
  llm: LlmCapability;
  tts: TtsCapability;
  asr: AsrCapability;
  embedder: { active: string; backend: string; detail: string };
  privacy: {
    accessTokenRequired: boolean;
    dataDir: string;
    cloudLlmConfigured: boolean;
    cloudTtsConfigured: boolean;
    note: string;
  };
}

export interface Diagnostics {
  hardware: SystemInfo['hardware'];
  budgetMb: number;
  resident: SystemInfo['resources']['resident'];
  residentMb: number;
  serverRssMb: number;
  activeTask: string | null;
  activeProvider: { id: string; model: string };
  mode: string;
  llm: LlmCapability;
  embedder: SystemInfo['embedder'];
  tts: TtsCapability;
  asr: AsrCapability;
  latency: Record<string, { avgMs: number; count: number }>;
  recentActivity: { kind: string; provider: string; ms: number; created_at: number }[];
}

export interface FidelityReport {
  composite: number | null;
  compositeLabel: string;
  measured: {
    retrieval: {
      measured: boolean;
      reason?: string;
      top1?: number;
      top3?: number;
      evaluated?: number;
      method?: string;
      misses?: { probe: string; expected: string; returned: string | null }[];
    };
    style: {
      measured: boolean;
      reason?: string;
      avgReplyWords?: number;
      targetAvgWords?: number;
      lengthScore?: number;
      vocabularyOverlap?: number;
      emojiPerReply?: number;
      questionRate?: number;
      replies?: string[];
      method?: string;
    };
    grounding: { measured: boolean; rate?: number; checked?: number; reason?: string; method?: string };
    voice: { measured: boolean; reason?: string; meanSimilarity?: number; recordingsAnalysed?: number; caveat?: string };
    evidence: {
      total: number;
      byBasis: Record<string, number>;
      byExtractor: Record<string, number>;
      meanConfidence: number;
      explicitShare: number;
    };
  };
  subjective: {
    status: string;
    dimensions: { id: string; question: string; score: number | null }[];
    note: string;
  };
  limitations: string[];
  provider: string;
}

export interface ChatDoneEvent {
  type: 'done';
  text: string;
  messageId: string;
  conversationId: string;
  provider: string;
  model: string;
  memories: { id: string; text: string; score: number; source: string }[];
  intent?: string;
  note?: string;
  visemes: VisemeFrame[];
  style: {
    measured: boolean;
    targetWords?: number;
    targetResponseLength?: string;
    formality?: string;
    emojiPerMessage?: number;
    questionRate?: number;
    characteristicPhrases?: string[];
  };
  latencyMs: number;
}
