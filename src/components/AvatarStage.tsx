import { useEffect, useRef, useState } from 'react';
import { AvatarEngine, type AvatarState, type Emotion, type GestureName, type Quality } from '../avatar/engine';
import type { AvatarSpec, VisemeFrame } from '../types';

export interface SpeechCommand {
  token: number;
  visemes: VisemeFrame[];
  amplitude?: () => number;
  durationMs?: number;
  onComplete?: () => void;
}

export interface AvatarStageProps {
  spec?: AvatarSpec | null;
  modelUrl?: string | null;
  quality?: Quality;
  ambient?: boolean;
  state?: AvatarState;
  emotion?: Emotion;
  gesture?: { name: GestureName; token: number } | null;
  speech?: SpeechCommand | null;
  onMetrics?: (metrics: { fps: number; drawCalls: number; triangles: number; quality: string }) => void;
  onReady?: (engine: AvatarEngine) => void;
  className?: string;
  showVignette?: boolean;
}

/**
 * React wrapper around the imperative Three.js engine. Each prop maps to one
 * engine call; nothing is simulated — if WebGL is unavailable we say so.
 */
export default function AvatarStage({
  spec,
  modelUrl,
  quality = 'medium',
  ambient = false,
  state = 'idle',
  emotion = 'neutral',
  gesture = null,
  speech = null,
  onMetrics,
  onReady,
  className = '',
  showVignette = true,
}: AvatarStageProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<AvatarEngine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const qualityRef = useRef(quality);
  const initial = useRef({ spec, modelUrl, quality, ambient });

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    let engine: AvatarEngine;
    try {
      engine = new AvatarEngine({
        container: mount,
        spec: initial.current.spec,
        quality: initial.current.quality,
        ambient: initial.current.ambient,
        modelUrl: initial.current.modelUrl,
      });
    } catch (err) {
      setError(
        err instanceof Error && /webgl/i.test(err.message)
          ? 'WebGL is not available in this browser, so the 3D human cannot render.'
          : 'The 3D scene could not start.',
      );
      return;
    }
    engineRef.current = engine;
    setReady(true);
    onReady?.(engine);
    return () => {
      engine.dispose();
      engineRef.current = null;
      setReady(false);
    };
    // The engine is created once; prop changes are applied by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    engineRef.current?.setSpec(spec ?? null);
  }, [spec]);

  useEffect(() => {
    if (!ready) return;
    void engineRef.current?.setModel(modelUrl ?? null);
  }, [modelUrl, ready]);

  useEffect(() => {
    if (!ready || qualityRef.current === quality) return;
    qualityRef.current = quality;
    engineRef.current?.setQuality(quality);
  }, [quality, ready]);

  useEffect(() => {
    engineRef.current?.setState(state);
  }, [state, ready]);

  useEffect(() => {
    engineRef.current?.setEmotion(emotion);
  }, [emotion, ready]);

  useEffect(() => {
    if (!gesture) return;
    engineRef.current?.gesture(gesture.name);
  }, [gesture?.token, gesture?.name]);

  useEffect(() => {
    if (!speech || !ready) return;
    engineRef.current?.speak(speech.visemes, {
      amplitude: speech.amplitude,
      durationMs: speech.durationMs,
      onComplete: speech.onComplete,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [speech?.token, ready]);

  useEffect(() => {
    if (!onMetrics) return;
    const timer = window.setInterval(() => {
      const engine = engineRef.current;
      if (engine) onMetrics(engine.getRenderStats());
    }, 2000);
    return () => window.clearInterval(timer);
  }, [onMetrics]);

  return (
    <div className={`avatar-stage ${className}`}>
      <div ref={mountRef} className="avatar-mount" />
      {showVignette && (
        <>
          <div className="stage-vignette" aria-hidden />
          <div className="stage-grain" aria-hidden />
          <div className="stage-scanlines" aria-hidden />
        </>
      )}
      {error && (
        <div className="stage-error">
          <strong>3D unavailable</strong>
          <p>{error}</p>
        </div>
      )}
    </div>
  );
}
