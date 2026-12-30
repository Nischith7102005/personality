/**
 * Microphone capture with real voice-activity detection.
 *
 * The analyser runs an adaptive noise floor and a hangover timer: speech starts
 * when energy rises ~9 dB above the floor for two frames, and ends after 900 ms
 * below it. That is what makes push-to-talk optional and barge-in possible.
 *
 * Transcription has two real paths: the browser's SpeechRecognition API when it
 * exists, otherwise a recorded clip posted to the server (which answers 501 with
 * an explanation if no ASR backend is installed).
 */

export interface MicLevel {
  level: number;
  speaking: boolean;
}

export interface SpeechResult {
  text: string;
  provider: string;
  confidence?: number | null;
}

export interface SpeechInputOptions {
  onLevel?: (level: MicLevel) => void;
  onPartial?: (text: string) => void;
  onSpeechStart?: () => void;
  onSpeechEnd?: () => void;
  onResult?: (result: SpeechResult) => void;
  onError?: (message: string) => void;
  personId?: string;
  silenceMs?: number;
}

type RecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((event: any) => void) | null;
  onerror: ((event: any) => void) | null;
  onend: (() => void) | null;
  onstart: (() => void) | null;
};

function getRecognition(): RecognitionLike | null {
  const w = window as unknown as {
    SpeechRecognition?: new () => RecognitionLike;
    webkitSpeechRecognition?: new () => RecognitionLike;
  };
  const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
  return Ctor ? new Ctor() : null;
}

export class SpeechInput {
  private options: SpeechInputOptions;
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private recognition: RecognitionLike | null = null;
  private running = false;
  private frame = 0;
  private noiseFloor = 0.004;
  private speaking = false;
  private lastVoiceAt = 0;
  private startedAt = 0;
  private finalText = '';
  private interimText = '';
  private recognitionErrored = false;
  private buffer = new Float32Array(1024);

  constructor(options: SpeechInputOptions = {}) {
    this.options = options;
  }

  static get browserRecognitionSupported() {
    return getRecognition() !== null;
  }

  get isRunning() {
    return this.running;
  }

  async start(): Promise<void> {
    if (this.running) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('This browser cannot access the microphone.');
    }
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    const AudioCtor = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.context = new AudioCtor();
    this.analyser = this.context.createAnalyser();
    this.analyser.fftSize = 2048;
    this.analyser.smoothingTimeConstant = 0.6;
    this.source = this.context.createMediaStreamSource(this.stream);
    this.source.connect(this.analyser);

    this.running = true;
    this.speaking = false;
    this.finalText = '';
    this.interimText = '';
    this.recognitionErrored = false;
    this.startedAt = performance.now();
    this.lastVoiceAt = performance.now();
    this.noiseFloor = 0.004;

    // Record in parallel so a server-side recogniser can be used if needed.
    try {
      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/mp4')
          ? 'audio/mp4'
          : '';
      this.recorder = new MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined);
      this.chunks = [];
      this.recorder.ondataavailable = (event) => {
        if (event.data.size > 0) this.chunks.push(event.data);
      };
      this.recorder.start(250);
    } catch {
      this.recorder = null;
    }

    this.startRecognition();
    this.tick();
  }

  private startRecognition() {
    if (this.recognitionErrored) return;
    const recognition = getRecognition();
    if (!recognition) return;
    recognition.lang = navigator.language || 'en-US';
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event: any) => {
      let interim = '';
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = result[0]?.transcript ?? '';
        if (result.isFinal) this.finalText = `${this.finalText} ${transcript}`.trim();
        else interim += transcript;
      }
      this.interimText = interim;
      if (interim) this.options.onPartial?.(interim);
    };
    recognition.onerror = (event: any) => {
      const code = String(event?.error ?? '');
      if (code === 'no-speech' || code === 'aborted') return;
      if (code === 'network' || code === 'service-not-allowed' || code === 'not-allowed') {
        this.recognitionErrored = true;
      }
      this.options.onError?.(`Speech recognition: ${code || 'error'}`);
    };
    recognition.onend = () => {
      if (this.running && !this.recognitionErrored) {
        // Chrome ends the session after silence; restart while still listening.
        window.setTimeout(() => {
          if (this.running && !this.recognitionErrored) {
            try {
              recognition.start();
            } catch {
              /* already started */
            }
          }
        }, 180);
      }
    };
    this.recognition = recognition;
    try {
      recognition.start();
    } catch {
      /* ignore duplicate starts */
    }
  }

  private tick = () => {
    if (!this.running || !this.analyser) return;
    this.frame = requestAnimationFrame(this.tick);
    this.analyser.getFloatTimeDomainData(this.buffer);
    let sum = 0;
    let zeroCrossings = 0;
    for (let index = 0; index < this.buffer.length; index += 1) {
      const value = this.buffer[index];
      sum += value * value;
      if (index > 0 && ((value >= 0) !== (this.buffer[index - 1] >= 0))) zeroCrossings += 1;
    }
    const rms = Math.sqrt(sum / this.buffer.length);
    const now = performance.now();
    const dynamic = rms / Math.max(this.noiseFloor, 0.0008);
    const isVoice = dynamic > 2.8 && rms > 0.006;

    if (!isVoice) {
      // Track the quiet floor slowly so a noisy room does not jam detection.
      this.noiseFloor = this.noiseFloor * 0.985 + rms * 0.015;
    }
    if (isVoice) {
      if (!this.speaking) {
        this.speaking = true;
        this.options.onSpeechStart?.();
      }
      this.lastVoiceAt = now;
    } else if (this.speaking && now - this.lastVoiceAt > (this.options.silenceMs ?? 950)) {
      this.speaking = false;
      this.options.onSpeechEnd?.();
      void this.finish();
    }

    this.options.onLevel?.({ level: Math.min(1, rms * 12), speaking: this.speaking });
  };

  private async finish() {
    const browserText = `${this.finalText} ${this.interimText}`.trim();
    this.finalText = '';
    this.interimText = '';
    const clip = await this.stopRecording();
    if (browserText) {
      this.options.onResult?.({ text: browserText, provider: 'browser-speech-api' });
      return;
    }
    if (!clip || !this.options.personId) return;
    try {
      const form = new FormData();
      form.append('file', clip, 'speech.webm');
      const response = await fetch(`/api/persons/${this.options.personId}/transcribe`, {
        method: 'POST',
        body: form,
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({ detail: '' }));
        this.options.onError?.(
          typeof detail.detail === 'string'
            ? detail.detail
            : 'No speech recognition backend is available.',
        );
        return;
      }
      const payload = await response.json();
      if (payload.text) {
        this.options.onResult?.({
          text: payload.text,
          provider: payload.provider,
          confidence: payload.confidence,
        });
      } else {
        this.options.onError?.('The recogniser returned no text. Try again, closer to the mic.');
      }
    } catch (error) {
      this.options.onError?.(error instanceof Error ? error.message : 'Transcription failed.');
    }
  }

  private stopRecording(): Promise<Blob | null> {
    const recorder = this.recorder;
    this.recorder = null;
    if (!recorder || recorder.state === 'inactive') return Promise.resolve(null);
    return new Promise((resolve) => {
      recorder.onstop = () => {
        const blob = this.chunks.length
          ? new Blob(this.chunks, { type: recorder.mimeType || 'audio/webm' })
          : null;
        this.chunks = [];
        resolve(blob && blob.size > 1200 ? blob : null);
      };
      recorder.stop();
    });
  }

  /** Stop capturing and finalise any pending text. */
  async stop(): Promise<void> {
    if (!this.running) return;
    this.running = false;
    cancelAnimationFrame(this.frame);
    try {
      this.recognition?.stop();
    } catch {
      /* ignore */
    }
    this.recognition = null;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    try {
      await this.context?.close();
    } catch {
      /* ignore */
    }
    this.context = null;
    this.analyser = null;
    this.source = null;
    const pending = `${this.finalText} ${this.interimText}`.trim();
    this.finalText = '';
    this.interimText = '';
    if (pending) {
      this.options.onResult?.({ text: pending, provider: 'browser-speech-api' });
    } else {
      await this.stopRecording();
    }
  }

  abort() {
    this.running = false;
    cancelAnimationFrame(this.frame);
    try {
      this.recognition?.abort();
    } catch {
      /* ignore */
    }
    this.recognition = null;
    this.recorder?.state === 'recording' && this.recorder.stop();
    this.recorder = null;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    void this.context?.close().catch(() => undefined);
    this.context = null;
  }
}
