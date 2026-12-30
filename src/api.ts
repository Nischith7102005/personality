import type {
  Asset,
  AsrCapability,
  ChatDoneEvent,
  Conversation,
  Diagnostics,
  Evidence,
  FidelityReport,
  Job,
  JobSummary,
  Memory,
  Person,
  Profile,
  SpeakPlan,
  SystemInfo,
  VisemeFrame,
} from './types';

const BASE = '/api';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: init?.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : undefined,
    ...init,
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      detail = typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail ?? payload);
    } catch {
      /* keep the status text */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  system: () => request<SystemInfo>('/system'),
  diagnostics: () => request<Diagnostics>('/system/diagnostics'),
  capabilities: () => request<Record<string, unknown>>('/system/capabilities'),
  probe: () => request<Record<string, unknown>>('/system/probe', { method: 'POST' }),

  listPersons: () => request<{ persons: Person[] }>('/persons'),
  createPerson: (body: {
    name: string;
    description?: string;
    pronouns?: string;
    consent_statement?: string;
    consented_by?: string;
  }) => request<{ person: Person; consents: unknown[] }>('/persons', { method: 'POST', body: JSON.stringify(body) }),
  getPerson: (id: string) =>
    request<{
      person: Person;
      consents: { id: string; kind: string; statement: string; granted_by: string; created_at: number }[];
      profile: Profile | null;
      profileVersion: number | null;
      assets: Asset[];
      jobSummary: JobSummary;
      voiceProfiles: {
        id: string;
        status: string;
        createdAt: number;
        hasReference: boolean;
        stats: Record<string, unknown>;
      }[];
      memory: { total: number; byKind: Record<string, number>; recent: Memory[]; userFacts: Memory[] };
      conversationCount: number;
    }>(`/persons/${id}`),
  updatePerson: (id: string, body: Partial<Person>) =>
    request<Person>(`/persons/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deletePerson: (id: string) => request<{ deleted: string }>(`/persons/${id}`, { method: 'DELETE' }),
  addConsent: (id: string, body: { kind: string; statement: string; granted_by: string }) =>
    request<unknown>(`/persons/${id}/consent`, { method: 'POST', body: JSON.stringify(body) }),

  listAssets: (id: string) => request<{ assets: Asset[] }>(`/persons/${id}/assets`),
  deleteAsset: (assetId: string) => request<{ deleted: string }>(`/assets/${assetId}`, { method: 'DELETE' }),

  listJobs: (id: string) => request<{ jobs: Job[]; summary: JobSummary }>(`/persons/${id}/jobs`),
  retryJob: (jobId: string) => request<{ job: Job }>(`/jobs/${jobId}/retry`, { method: 'POST' }),

  profile: (id: string) => request<{ profile: Profile; evidence: Evidence[]; jobs: JobSummary }>(`/persons/${id}/profile`),
  rebuildProfile: (id: string) => request<{ job: Job }>(`/persons/${id}/profile/rebuild`, { method: 'POST' }),
  evidence: (id: string) => request<{ evidence: Evidence[] }>(`/persons/${id}/evidence`),
  addEvidence: (
    id: string,
    body: { category: string; fact: string; confidence?: number; basis?: string; excerpt?: string },
  ) => request<{ created: string[]; evidence: Evidence[] }>(`/persons/${id}/evidence`, { method: 'POST', body: JSON.stringify(body) }),
  patchEvidence: (evidenceId: string, body: Record<string, unknown>) =>
    request<{ evidence: Evidence }>(`/evidence/${evidenceId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteEvidence: (evidenceId: string) => request<{ deleted: string }>(`/evidence/${evidenceId}`, { method: 'DELETE' }),

  memories: (id: string) =>
    request<{ memories: Memory[]; digest: { total: number; byKind: Record<string, number>; userFacts: Memory[] } }>(
      `/persons/${id}/memories`,
    ),
  searchMemories: (id: string, q: string) =>
    request<{ query: string; results: Memory[] }>(`/persons/${id}/memories/search?q=${encodeURIComponent(q)}`),
  addMemory: (id: string, body: { text: string; kind?: string; importance?: number }) =>
    request<{ id: string }>(`/persons/${id}/memories`, { method: 'POST', body: JSON.stringify(body) }),
  patchMemory: (memoryId: string, body: Record<string, unknown>) =>
    request<{ memory: Memory }>(`/memories/${memoryId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteMemory: (memoryId: string) => request<{ deleted: string }>(`/memories/${memoryId}`, { method: 'DELETE' }),

  avatar: (id: string) =>
    request<{ spec: Profile['avatar']; importedModelUrl: string | null; appearance: Profile['appearance'] }>(
      `/persons/${id}/avatar`,
    ),
  rebuildAvatar: (id: string) => request<{ job: Job }>(`/persons/${id}/avatar/rebuild`, { method: 'POST' }),

  greeting: (id: string) => request<{ greeting: string; provider: string }>(`/persons/${id}/greeting`),

  conversations: (id: string) => request<{ conversations: Conversation[] }>(`/persons/${id}/conversations`),
  conversation: (conversationId: string) =>
    request<{ conversation: Conversation; messages: { id: string; role: 'user' | 'assistant'; text: string; createdAt: number }[] }>(
      `/conversations/${conversationId}`,
    ),
  createConversation: (id: string) => request<{ conversation: Conversation }>(`/persons/${id}/conversations`, { method: 'POST' }),
  summarise: (conversationId: string) =>
    request<{ summary: string; memories: number }>(`/conversations/${conversationId}/summarise`, { method: 'POST' }),
  deleteConversation: (conversationId: string) =>
    request<{ deleted: string }>(`/conversations/${conversationId}`, { method: 'DELETE' }),

  speak: (id: string, body: { text: string; emotion?: string }) =>
    request<SpeakPlan & { status: string }>(`/persons/${id}/speak`, { method: 'POST', body: JSON.stringify(body) }),
  voice: (id: string) => request<Record<string, unknown>>(`/persons/${id}/voice`),

  audioCapability: () => request<AsrCapability>('/asr'),
  fidelity: (id: string) => request<{ report: FidelityReport | null; available: boolean }>(`/persons/${id}/fidelity`),
  runFidelity: (id: string) => request<{ report: FidelityReport }>(`/persons/${id}/fidelity`, { method: 'POST' }),
};

export interface UploadResult {
  asset: Asset;
  job: Job | null;
  avatarUrl?: string;
}

export function uploadAsset(
  personId: string,
  file: File,
  onProgress?: (fraction: number) => void,
  kind?: string,
): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append('file', file);
    const query = kind ? `?kind=${encodeURIComponent(kind)}` : '';
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}/persons/${personId}/assets${query}`);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as UploadResult);
        } catch (error) {
          reject(new Error('The server returned an unexpected response.'));
        }
      } else {
        let detail = `Upload failed (${xhr.status})`;
        try {
          const payload = JSON.parse(xhr.responseText);
          if (typeof payload.detail === 'string') detail = payload.detail;
        } catch {
          /* ignore */
        }
        reject(new ApiError(xhr.status, detail));
      }
    };
    xhr.onerror = () => reject(new Error('Network error during upload.'));
    xhr.send(form);
  });
}

async function readSse(
  response: Response,
  onEvent: (event: Record<string, unknown>) => void,
): Promise<void> {
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      detail = typeof payload.detail === 'string' ? payload.detail : detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(response.status, detail);
  }
  if (!response.body) throw new Error('Streaming is not supported by this browser.');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part.split('\n').find((row) => row.startsWith('data:'));
      if (!line) continue;
      try {
        onEvent(JSON.parse(line.slice(5).trim()) as Record<string, unknown>);
      } catch {
        /* ignore malformed frame */
      }
    }
  }
}

export async function streamChat(
  personId: string,
  body: { message: string; conversation_id?: string | null; emotion?: string },
  onEvent: (event: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<ChatDoneEvent | null> {
  const response = await fetch(`${BASE}/persons/${personId}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  let final: ChatDoneEvent | null = null;
  await readSse(response, (event) => {
    onEvent(event);
    if (event.type === 'done') final = event as unknown as ChatDoneEvent;
  });
  return final;
}

export async function streamJobs(
  personId: string,
  onEvent: (event: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE}/persons/${personId}/jobs/stream`, { signal });
  await readSse(response, onEvent);
}

export function visemeFallback(text: string, syllableRate = 4.2): VisemeFrame[] {
  const vowels: Record<string, string> = { a: 'aa', e: 'E', i: 'I', o: 'O', u: 'U', y: 'I' };
  const consonants: Record<string, string> = {
    b: 'PP', p: 'PP', m: 'PP', f: 'FF', v: 'FF', t: 'DD', d: 'DD', n: 'nn', l: 'DD',
    k: 'kk', g: 'kk', c: 'kk', q: 'kk', x: 'kk', s: 'SS', z: 'SS', j: 'CH', r: 'RR',
    w: 'U', h: 'sil',
  };
  const digraphs: [string, string][] = [
    ['ch', 'CH'], ['sh', 'CH'], ['th', 'TH'], ['ph', 'FF'], ['ng', 'nn'], ['oo', 'U'],
    ['ou', 'O'], ['ow', 'O'], ['ee', 'E'], ['ea', 'E'], ['ai', 'E'], ['ay', 'E'],
  ];
  const msPerUnit = 1000 / (Math.max(1.6, syllableRate || 4.2) * 1.55);
  const frames: VisemeFrame[] = [];
  let cursor = 0;
  for (const token of text.match(/[A-Za-z']+|[.,;:!?]|\s+/g) ?? []) {
    if (/^\s+$/.test(token)) {
      cursor += 30;
      continue;
    }
    if (/^[.,;:!?]$/.test(token)) {
      const pause = token === '.' ? 260 : token === ',' ? 110 : 200;
      frames.push({ t: Math.round(cursor), d: pause, v: 'sil', s: 0 });
      cursor += pause;
      continue;
    }
    const word = token.toLowerCase().replace(/[^a-z]/g, '');
    let index = 0;
    const shapes: string[] = [];
    while (index < word.length) {
      const pair = digraphs.find(([graph]) => word.startsWith(graph, index));
      if (pair) {
        shapes.push(pair[1]);
        index += pair[0].length;
        continue;
      }
      const char = word[index];
      if (vowels[char]) shapes.push(vowels[char]);
      else if (consonants[char]) shapes.push(consonants[char]);
      index += 1;
    }
    shapes.forEach((shape, position) => {
      if (shape === 'sil') return;
      const duration = msPerUnit * (vowels[word[position]] ? 1.3 : 0.95);
      frames.push({
        t: Math.round(cursor),
        d: Math.round(Math.max(28, duration)),
        v: shape,
        s: position === 0 ? 1 : 0.82,
      });
      cursor += Math.max(28, duration);
    });
    cursor += 24;
  }
  return frames;
}
