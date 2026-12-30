/**
 * Voice output.
 *
 * Two real paths, matching what the server actually returned:
 *  - `audio`: a decoded audio buffer from a clone server or Piper, played through
 *    WebAudio so the avatar's mouth can be driven by the live amplitude envelope.
 *  - `script`: no neural TTS installed, so the browser speaks the line with the
 *    rate/pitch measured from the person's recordings. The avatar mouth uses the
 *    viseme timeline, because there is no sample-accurate audio stream to read.
 *
 * `stop()` is what makes barge-in work: it kills playback instantly.
 */

import type { SpeakPlan, VisemeFrame } from '../types';

export interface VoiceOutputOptions {
  onStart?: () => void;
  onEnd?: () => void;
  onError?: (message: string) => void;
}

export class VoiceOutput {
  private context: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private source: AudioBufferSourceNode | null = null;
  private gain: GainNode | null = null;
  private buffer = new Float32Array(512);
  private utterance: SpeechSynthesisUtterance | null = null;
  private speaking = false;
  private options: VoiceOutputOptions;
  private fallbackTimer = 0;
  private scripted = false;
  private endResolver: (() => void) | null = null;

  constructor(options: VoiceOutputOptions = {}) {
    this.options = options;
  }

  static get systemVoiceSupported() {
    return typeof window !== 'undefined' && 'speechSynthesis' in window;
  }

  get isSpeaking() {
    return this.speaking;
  }

  /** 0..1 amplitude of the audio currently playing, for lip-sync. */
  amplitude(): number {
    if (this.scripted) return 0; // viseme timeline drives the mouth instead
    if (!this.analyser) return 0;
    this.analyser.getFloatTimeDomainData(this.buffer);
    let sum = 0;
    for (let index = 0; index < this.buffer.length; index += 1) {
      sum += this.buffer[index] * this.buffer[index];
    }
    const rms = Math.sqrt(sum / this.buffer.length);
    return Math.min(1, rms * 4.2);
  }

  private ensureContext(): AudioContext {
    if (!this.context) {
      const Ctor = window.AudioContext
        || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.context = new Ctor();
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.smoothingTimeConstant = 0.4;
      this.gain = this.context.createGain();
      this.analyser.connect(this.gain);
      this.gain.connect(this.context.destination);
    }
    return this.context;
  }

  setVolume(volume: number) {
    if (this.gain) this.gain.gain.value = Math.max(0, Math.min(1, volume));
  }

  /**
   * Speak a plan returned by /speak. Resolves when playback has actually
   * finished (or was stopped), with the duration the avatar used.
   */
  async speak(plan: SpeakPlan, text: string, volume = 1): Promise<number> {
    this.stop();
    this.speaking = true;
    this.options.onStart?.();
    const ended = new Promise<void>((resolve) => {
      this.endResolver = resolve;
    });
    let duration: number;
    if (plan.mode === 'audio' && plan.audio_base64) {
      duration = await this.playAudio(plan.audio_base64, plan.mime, volume, plan.visemes);
    } else {
      duration = await this.playScript(plan, text, volume);
    }
    await ended;
    return duration;
  }

  /** Single place that marks a line finished, so callers never hang. */
  private finish() {
    if (!this.speaking) return;
    this.speaking = false;
    const resolve = this.endResolver;
    this.endResolver = null;
    resolve?.();
    this.options.onEnd?.();
  }

  private async playAudio(base64: string, mime: string, volume: number, visemes: VisemeFrame[]): Promise<number> {
    const context = this.ensureContext();
    await context.resume().catch(() => undefined);
    this.scripted = false;
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
    let audioBuffer: AudioBuffer;
    try {
      audioBuffer = await context.decodeAudioData(bytes.buffer.slice(0));
    } catch (error) {
      this.options.onError?.('The synthesised audio could not be decoded.');
      this.finish();
      return 0;
    }
    const source = context.createBufferSource();
    source.buffer = audioBuffer;
    if (this.analyser && this.gain) {
      source.connect(this.analyser);
      this.gain.gain.value = Math.max(0, Math.min(1, volume));
    }
    source.onended = () => {
      this.source = null;
      this.finish();
    };
    this.source = source;
    source.start();
    // The live amplitude envelope drives the mouth; the timeline sets the length.
    return audioBuffer.duration * 1000;
  }

  private async playScript(plan: SpeakPlan, text: string, volume: number): Promise<number> {
    if (!VoiceOutput.systemVoiceSupported) {
      this.options.onError?.('This browser has no speech synthesis.');
      this.finish();
      return 0;
    }
    this.scripted = true;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = Math.max(0.6, Math.min(1.6, plan.script?.rate ?? 1));
    utterance.pitch = Math.max(0.5, Math.min(1.8, plan.script?.pitch ?? 1));
    utterance.volume = Math.max(0, Math.min(1, (plan.script?.volume ?? 1) * volume));
    const voices = window.speechSynthesis.getVoices();
    const preferred = voices.find((voice) => /en-(IN|GB|US)/i.test(voice.lang) && /female|male|natural/i.test(voice.name))
      || voices.find((voice) => /en/i.test(voice.lang))
      || voices[0];
    if (preferred) utterance.voice = preferred;
    utterance.onend = () => {
      window.clearTimeout(this.fallbackTimer);
      this.finish();
    };
    utterance.onerror = () => {
      window.clearTimeout(this.fallbackTimer);
      this.finish();
    };
    this.utterance = utterance;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    const estimated = Math.max(900, plan.visemes.reduce((max, frame) => Math.max(max, frame.t + frame.d), 0));
    // Some browsers never fire `end`; keep the avatar honest with a backstop.
    window.clearTimeout(this.fallbackTimer);
    this.fallbackTimer = window.setTimeout(() => {
      if (this.speaking && this.scripted) this.finish();
    }, estimated + 1600);
    return estimated;
  }

  stop() {
    if (this.source) {
      try {
        this.source.onended = null;
        this.source.stop();
      } catch {
        /* already stopped */
      }
      this.source = null;
    }
    if (this.utterance || window.speechSynthesis?.speaking) {
      window.speechSynthesis.cancel();
      this.utterance = null;
    }
    window.clearTimeout(this.fallbackTimer);
    this.finish();
  }

  dispose() {
    this.stop();
    void this.context?.close().catch(() => undefined);
    this.context = null;
  }
}
