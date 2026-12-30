"""Audio decoding and voice measurement.

Decoding uses the static ffmpeg that ships with `imageio-ffmpeg`, so MP3, M4A,
OGG, Opus, FLAC and video containers all work without a system ffmpeg.

The analysis is genuine signal processing: energy-based voice activity, an
autocorrelation pitch tracker with parabolic interpolation, jitter/shimmer,
pause statistics, syllable-rate estimation from the energy envelope, spectral
moments and LPC formant estimation. The numbers are stored on the voice profile
and are used to (a) match a synthesised voice against the original speaker and
(b) drive a prosody plan for the browser's system voice when no neural voice
clone is installed.
"""

from __future__ import annotations

import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .. import config

TARGET_SR = 16000


def ffmpeg_binary() -> str | None:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    import shutil

    return shutil.which("ffmpeg")


@dataclass
class DecodedAudio:
    samples: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.float32))
    sample_rate: int = TARGET_SR
    duration: float = 0.0
    channels: int = 1
    source_rate: int = 0
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.samples.size > 0 and not self.error


def decode_audio(path: Path, target_sr: int = TARGET_SR, max_seconds: float = 600.0) -> DecodedAudio:
    """Decode anything ffmpeg understands into mono float32 PCM."""
    binary = ffmpeg_binary()
    if not binary:
        return DecodedAudio(error="ffmpeg is unavailable; cannot decode this audio format.")
    with tempfile.TemporaryDirectory(prefix="persona-audio-") as tmp:
        out = Path(tmp) / "decoded.wav"
        cmd = [
            binary, "-v", "error", "-nostdin", "-y",
            "-i", str(path),
            "-t", str(max_seconds),
            "-ac", "1", "-ar", str(target_sr),
            "-f", "wav", str(out),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            return DecodedAudio(error=f"ffmpeg failed to start: {exc}")
        if proc.returncode != 0 or not out.exists():
            return DecodedAudio(error=(proc.stderr or "ffmpeg could not decode this file").strip()[:400])
        try:
            with wave.open(str(out), "rb") as handle:
                channels = handle.getnchannels()
                width = handle.getsampwidth()
                rate = handle.getframerate()
                frames = handle.readframes(handle.getnframes())
        except (wave.Error, OSError) as exc:
            return DecodedAudio(error=f"Decoded audio could not be read: {exc}")

    if width == 2:
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        return DecodedAudio(error=f"Unsupported PCM width: {width} bytes")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    samples = np.nan_to_num(samples, nan=0.0, posinf=0.0, neginf=0.0)
    return DecodedAudio(
        samples=samples.astype(np.float32),
        sample_rate=rate,
        duration=len(samples) / rate if rate else 0.0,
        channels=channels,
        source_rate=rate,
    )


def _frames(samples: np.ndarray, size: int, hop: int) -> np.ndarray:
    if samples.size < size:
        padded = np.pad(samples, (0, size - samples.size))
        return padded.reshape(1, size)
    count = 1 + (samples.size - size) // hop
    index = np.arange(size)[None, :] + hop * np.arange(count)[:, None]
    return samples[index]


def _envelope_rate(smooth_db: np.ndarray, hop_s: float) -> float:
    """Syllabic rate from the autocorrelation peak of the energy envelope (2-8 Hz)."""
    if smooth_db.size < 8:
        return 0.0
    signal = smooth_db - np.mean(smooth_db)
    if float(np.dot(signal, signal)) <= 1e-9:
        return 0.0
    correlation = np.correlate(signal, signal, mode="full")[len(signal) - 1:]
    correlation = correlation / (correlation[0] + 1e-9)
    min_lag = max(1, int(0.125 / hop_s))  # 8 Hz
    max_lag = min(len(correlation) - 1, int(0.55 / hop_s))  # ~1.8 Hz
    if max_lag <= min_lag + 1:
        return 0.0
    window = correlation[min_lag:max_lag]
    peak_index = int(np.argmax(window))
    if window[peak_index] < 0.18:
        return 0.0
    lag_seconds = (peak_index + min_lag) * hop_s
    return float(1.0 / lag_seconds) if lag_seconds > 0 else 0.0


def _autocorr_pitch(frame: np.ndarray, sr: int, fmin: float = 60.0, fmax: float = 420.0) -> float:
    frame = frame - frame.mean()
    energy = float(np.dot(frame, frame))
    if energy < 1e-7:
        return 0.0
    min_lag = int(sr / fmax)
    max_lag = min(int(sr / fmin), len(frame) - 1)
    if max_lag <= min_lag + 2:
        return 0.0
    corr = np.correlate(frame, frame, mode="full")[len(frame) - 1:]
    window = corr[min_lag:max_lag]
    if window.size == 0:
        return 0.0
    peak = int(np.argmax(window)) + min_lag
    # Reject weak periodicity (unvoiced / noise).
    if corr[peak] < 0.32 * corr[0]:
        return 0.0
    if 1 <= peak < len(corr) - 1:
        alpha, beta, gamma = corr[peak - 1], corr[peak], corr[peak + 1]
        denom = alpha - 2 * beta + gamma
        shift = 0.5 * (alpha - gamma) / denom if abs(denom) > 1e-9 else 0.0
    else:
        shift = 0.0
    lag = peak + shift
    return float(sr / lag) if lag > 0 else 0.0


def _lpc_formants(frame: np.ndarray, sr: int, order: int = 12) -> tuple[float, float]:
    """LPC pole frequencies via Levinson-Durbin + polynomial roots."""
    windowed = frame * np.hamming(len(frame))
    if windowed.size < order + 4:
        return 0.0, 0.0
    autocorr = np.correlate(windowed, windowed, mode="full")[len(windowed) - 1:len(windowed) + order + 1]
    if autocorr[0] <= 0 or len(autocorr) <= order:
        return 0.0, 0.0
    a = np.zeros(order + 1)
    a[0] = 1.0
    error = float(autocorr[0])
    for i in range(1, order + 1):
        acc = float(autocorr[i])
        for j in range(1, i):
            acc += a[j] * float(autocorr[i - j])
        k = -acc / error if error > 1e-12 else 0.0
        previous = a.copy()
        for j in range(1, i):
            a[j] = previous[j] + k * previous[i - j]
        a[i] = k
        error *= max(1e-9, (1.0 - k * k))
    try:
        roots = np.roots(a)
    except (np.linalg.LinAlgError, ValueError):
        return 0.0, 0.0
    formants: list[float] = []
    for root in roots:
        if np.imag(root) <= 0.001:
            continue
        if not (0.6 < abs(root) < 1.02):
            continue
        angle = float(np.arctan2(np.imag(root), np.real(root)))
        frequency = angle * sr / (2 * np.pi)
        if 180.0 < frequency < 4200.0:
            formants.append(frequency)
    formants.sort()
    if len(formants) >= 2:
        return formants[0], formants[1]
    return (formants[0] if formants else 0.0), 0.0


@dataclass
class AudioAnalysis:
    duration: float = 0.0
    sample_rate: int = TARGET_SR
    peak_dbfs: float = -120.0
    rms_dbfs: float = -120.0
    speech_ratio: float = 0.0
    f0_mean: float = 0.0
    f0_median: float = 0.0
    f0_std: float = 0.0
    f0_min: float = 0.0
    f0_max: float = 0.0
    jitter: float = 0.0
    shimmer: float = 0.0
    syllable_rate: float = 0.0
    pause_count: int = 0
    pause_mean_ms: float = 0.0
    pause_max_ms: float = 0.0
    pause_ratio: float = 0.0
    spectral_centroid: float = 0.0
    spectral_rolloff: float = 0.0
    spectral_flatness: float = 0.0
    hnr: float = 0.0
    f1: float = 0.0
    f2: float = 0.0
    fingerprint: list[float] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    voiced_frames: int = 0
    noise_floor_dbfs: float = -90.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "duration": round(self.duration, 3),
            "sampleRate": self.sample_rate,
            "peakDbfs": round(self.peak_dbfs, 2),
            "rmsDbfs": round(self.rms_dbfs, 2),
            "noiseFloorDbfs": round(self.noise_floor_dbfs, 2),
            "speechRatio": round(self.speech_ratio, 3),
            "f0Mean": round(self.f0_mean, 2),
            "f0Median": round(self.f0_median, 2),
            "f0Std": round(self.f0_std, 2),
            "f0Min": round(self.f0_min, 2),
            "f0Max": round(self.f0_max, 2),
            "jitter": round(self.jitter, 4),
            "shimmer": round(self.shimmer, 4),
            "syllableRate": round(self.syllable_rate, 3),
            "pauseCount": self.pause_count,
            "pauseMeanMs": round(self.pause_mean_ms, 1),
            "pauseMaxMs": round(self.pause_max_ms, 1),
            "pauseRatio": round(self.pause_ratio, 3),
            "spectralCentroid": round(self.spectral_centroid, 1),
            "spectralRolloff": round(self.spectral_rolloff, 1),
            "spectralFlatness": round(self.spectral_flatness, 4),
            "hnr": round(self.hnr, 2),
            "f1": round(self.f1, 1),
            "f2": round(self.f2, 1),
            "voicedFrames": self.voiced_frames,
            "fingerprint": [round(v, 5) for v in self.fingerprint],
            "warnings": self.warnings,
        }


def analyse_audio(samples: np.ndarray, sr: int = TARGET_SR) -> AudioAnalysis:
    analysis = AudioAnalysis(sample_rate=sr, duration=float(len(samples) / sr) if sr else 0.0)
    if samples.size < sr // 4:
        analysis.warnings.append("Recording is shorter than 0.25 s; analysis skipped.")
        return analysis

    frame_size = int(0.025 * sr)
    hop = int(0.010 * sr)
    frames = _frames(samples, frame_size, hop)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    peak = float(np.max(np.abs(samples)))
    analysis.peak_dbfs = float(20 * np.log10(peak + 1e-9))
    analysis.rms_dbfs = float(20 * np.log10(np.sqrt(np.mean(samples.astype(np.float64) ** 2)) + 1e-9))

    noise_floor = float(np.percentile(db, 15))
    speech_threshold = max(noise_floor + 7.0, -55.0)
    voiced_mask = db > speech_threshold
    analysis.noise_floor_dbfs = noise_floor
    analysis.speech_ratio = float(voiced_mask.mean())
    if analysis.speech_ratio < 0.02:
        analysis.warnings.append("Almost no speech energy detected; is this the right file?")
    if analysis.peak_dbfs > -0.5:
        analysis.warnings.append("Recording clips at full scale; the loudest parts may distort.")

    # Pitch track over voiced frames.
    f0_values: list[float] = []
    frame_energy: list[float] = []
    step = 2  # 20 ms pitch hop keeps this fast on 2-core machines
    for index in range(0, len(frames), step):
        if not voiced_mask[index]:
            continue
        value = _autocorr_pitch(frames[index], sr)
        if value > 0:
            f0_values.append(value)
            frame_energy.append(float(rms[index]))
    f0 = np.array(f0_values, dtype=np.float64)
    analysis.voiced_frames = int(f0.size)
    if f0.size >= 4:
        analysis.f0_mean = float(f0.mean())
        analysis.f0_median = float(np.median(f0))
        analysis.f0_std = float(f0.std())
        analysis.f0_min = float(np.percentile(f0, 5))
        analysis.f0_max = float(np.percentile(f0, 95))
        diffs = np.abs(np.diff(f0))
        analysis.jitter = float(diffs.mean() / max(analysis.f0_mean, 1e-6))
        if len(frame_energy) > 3:
            amps = np.array(frame_energy)
            analysis.shimmer = float(np.abs(np.diff(amps)).mean() / max(amps.mean(), 1e-9))
    else:
        analysis.warnings.append("Pitch could not be tracked reliably (very short or whispered speech).")

    # Pauses: silent runs >= 200 ms between speech regions.
    pause_runs: list[float] = []
    run = 0
    hop_s = hop / sr
    for flag in voiced_mask:
        if not flag:
            run += 1
        else:
            if run * hop_s >= 0.2:
                pause_runs.append(run * hop_s)
            run = 0
    if run * hop_s >= 0.2:
        pause_runs.append(run * hop_s)
    analysis.pause_count = len(pause_runs)
    if pause_runs:
        analysis.pause_mean_ms = float(np.mean(pause_runs) * 1000)
        analysis.pause_max_ms = float(np.max(pause_runs) * 1000)
        analysis.pause_ratio = float(sum(pause_runs) / max(analysis.duration, 1e-6))

    # Syllable-rate estimate: peaks in the smoothed energy envelope of voiced regions.
    smooth = np.convolve(db, np.ones(5) / 5.0, mode="same")
    floor_db = float(np.percentile(db, 20))
    min_gap = max(1, int(0.14 / hop_s))  # 140 ms minimum between syllable nuclei
    peaks = 0
    last_peak = -min_gap
    for index in range(2, len(smooth) - 2):
        if not voiced_mask[index]:
            continue
        value = smooth[index]
        if not (value > smooth[index - 1] and value >= smooth[index + 1]):
            continue
        if value - floor_db < 5.0:
            continue
        if index - last_peak < min_gap:
            continue
        peaks += 1
        last_peak = index
    # Autocorrelation of the syllabic envelope is the more robust rate estimate.
    envelope_rate = _envelope_rate(smooth, hop_s)
    speech_seconds = max(analysis.speech_ratio * analysis.duration, 1e-6)
    counted_rate = float(peaks / speech_seconds)
    analysis.syllable_rate = envelope_rate or counted_rate

    # Spectral shape from a median-energy voiced frame.
    if analysis.voiced_frames:
        index = int(np.argmax(voiced_mask))
        frame = frames[index].astype(np.float64) * np.hanning(frame_size)
        spectrum = np.abs(np.fft.rfft(frame))
        freqs = np.fft.rfftfreq(frame_size, 1 / sr)
        total = spectrum.sum() + 1e-12
        analysis.spectral_centroid = float((freqs * spectrum).sum() / total)
        cumulative = np.cumsum(spectrum)
        rolloff_index = int(np.searchsorted(cumulative, 0.85 * cumulative[-1]))
        analysis.spectral_rolloff = float(freqs[min(rolloff_index, len(freqs) - 1)])
        flatness = np.exp(np.mean(np.log(spectrum + 1e-12))) / (np.mean(spectrum) + 1e-12)
        analysis.spectral_flatness = float(flatness)
        harmonic = float(np.sort(spectrum)[-20:].sum())
        analysis.hnr = float(10 * np.log10(max(harmonic, 1e-9) / max(total, 1e-9) + 1e-9))
        # Formants on the loudest voiced frame.
        loudest = int(np.argmax(rms * voiced_mask))
        analysis.f1, analysis.f2 = _lpc_formants(frames[loudest], sr)

    analysis.fingerprint = _fingerprint(analysis)
    return analysis


_FP11 = (
    "f0_median", "f0_std", "jitter", "shimmer", "spectral_centroid",
    "spectral_rolloff", "spectral_flatness", "syllable_rate", "pause_ratio",
    "f1", "f2",
)


def _fingerprint(analysis: AudioAnalysis) -> list[float]:
    raw = [float(getattr(analysis, key)) for key in _FP11]
    return raw


def compare_fingerprints(a: list[float], b: list[float]) -> float:
    """Similarity of two voice fingerprints, 0..1 (log-scaled per-dimension)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    x = np.log1p(np.abs(np.asarray(a, dtype=float)))
    y = np.log1p(np.abs(np.asarray(b, dtype=float)))
    nx = np.linalg.norm(x)
    ny = np.linalg.norm(y)
    if nx == 0 or ny == 0:
        return 0.0
    cosine = float(np.dot(x, y) / (nx * ny))
    return float(np.clip((cosine - 0.5) * 2, 0.0, 1.0))


def prosody_plan(analysis: AudioAnalysis) -> dict[str, Any]:
    """Map measured voice characteristics onto system-voice controls."""
    rate = float(np.clip((analysis.syllable_rate or 4.0) / 4.2, 0.72, 1.32))
    pitch = float(np.clip((analysis.f0_mean or 160.0) / 165.0, 0.6, 1.65))
    style = "neutral"
    if analysis.f0_std > 45:
        style = "animated"
    elif analysis.f0_std < 22:
        style = "measured"
    if (analysis.syllable_rate or 0) > 5.2:
        style = "brisk"
    return {
        "rate": round(rate, 3),
        "pitch": round(pitch, 3),
        "volume": 1.0,
        "style": style,
        "basedOn": {
            "syllableRate": round(analysis.syllable_rate, 2),
            "f0Mean": round(analysis.f0_mean, 1),
            "f0Std": round(analysis.f0_std, 1),
            "pauseMeanMs": round(analysis.pause_mean_ms, 1),
        },
    }


def aggregate_voice(analyses: list[dict[str, Any]]) -> dict[str, Any]:
    usable = [a for a in analyses if a.get("f0Median") and a.get("duration", 0) > 1.0]
    if not usable:
        return {
            "available": False,
            "reason": "No recording long enough (≥1 s of voiced speech) was analysed.",
            "recordings": len(analyses),
        }

    def med(key: str) -> float:
        values = [float(a[key]) for a in usable if a.get(key) is not None]
        return float(np.median(values)) if values else 0.0

    fingerprints = [a["fingerprint"] for a in usable if a.get("fingerprint")]
    centroid_fp = (
        np.median(np.array(fingerprints, dtype=float), axis=0).tolist() if fingerprints else []
    )
    total_seconds = sum(float(a.get("duration", 0)) for a in usable)
    return {
        "available": True,
        "recordings": len(analyses),
        "usableRecordings": len(usable),
        "totalSeconds": round(total_seconds, 2),
        "pitchHz": round(med("f0Median"), 1),
        "pitchRangeHz": [round(med("f0Min"), 1), round(med("f0Max"), 1)],
        "pitchVariabilityHz": round(med("f0Std"), 1),
        "jitter": round(med("jitter"), 4),
        "shimmer": round(med("shimmer"), 4),
        "syllableRate": round(med("syllableRate"), 2),
        "pauseMeanMs": round(med("pauseMeanMs"), 1),
        "pauseRatio": round(med("pauseRatio"), 3),
        "spectralCentroidHz": round(med("spectralCentroid"), 1),
        "brightness": "bright" if med("spectralCentroid") > 2200 else "warm",
        "formantsHz": [round(med("f1"), 1), round(med("f2"), 1)],
        "fingerprint": [round(v, 5) for v in centroid_fp],
        "prosodyPlan": {
            "rate": round(float(np.clip((med("syllableRate") or 4.0) / 4.2, 0.72, 1.32)), 3),
            "pitch": round(float(np.clip((med("f0Median") or 160.0) / 165.0, 0.6, 1.65)), 3),
            "volume": 1.0,
            "style": "animated" if med("f0Std") > 45 else "measured" if med("f0Std") < 22 else "neutral",
            "basedOn": {
                "syllableRate": round(med("syllableRate"), 2),
                "f0Mean": round(med("f0Median"), 1),
                "f0Std": round(med("f0Std"), 1),
                "pauseMeanMs": round(med("pauseMeanMs"), 1),
            },
        },
        "measurementNote": (
            "Acoustic measurements (F0, jitter, shimmer, pause structure, syllable rate, "
            "spectral shape, LPC formants) taken from the uploaded recordings. A neural "
            "voice clone needs a TTS backend; the measured values are what drive the "
            "system-voice prosody match when none is installed."
        ),
        "warnings": sorted({w for a in usable for w in a.get("warnings", [])}),
    }


def write_wav(path: Path, samples: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm.tobytes())


def decode_for_playback(path: Path) -> tuple[bytes, str] | None:
    """Return a browser-friendly wav of an uploaded recording."""
    decoded = decode_audio(path, target_sr=22050)
    if not decoded.ok:
        return None
    with tempfile.TemporaryDirectory(prefix="persona-wav-") as tmp:
        out = Path(tmp) / "play.wav"
        write_wav(out, decoded.samples, decoded.sample_rate)
        return out.read_bytes(), "audio/wav"
