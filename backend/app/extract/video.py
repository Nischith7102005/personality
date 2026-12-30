"""Video handling: frame sampling for appearance + audio-track extraction for voice."""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .audio import analyse_audio, decode_audio, ffmpeg_binary
from .images import analyze_image


@dataclass
class VideoResult:
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_audio: bool = False
    frames: list[dict[str, Any]] = field(default_factory=list)
    audio: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)


def probe_video(path: Path) -> dict[str, Any]:
    binary = ffmpeg_binary()
    if not binary:
        return {}
    ffprobe = str(Path(binary).with_name(Path(binary).name.replace("ffmpeg", "ffprobe")))
    candidate = ffprobe if Path(ffprobe).exists() else None
    if not candidate:
        return {}
    cmd = [
        candidate, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        return json.loads(out.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def analyse_video(path: Path, derived_dir: Path, max_frames: int = 5) -> VideoResult:
    result = VideoResult()
    binary = ffmpeg_binary()
    if not binary:
        result.warnings.append("ffmpeg is unavailable; video could not be analysed.")
        return result

    with tempfile.TemporaryDirectory(prefix="persona-video-") as tmp:
        tmpdir = Path(tmp)
        frame_pattern = tmpdir / "frame_%03d.jpg"
        cmd = [
            binary, "-v", "error", "-nostdin", "-y", "-i", str(path),
            "-vf", "fps=1/3,scale=720:-1", "-frames:v", str(max_frames), str(frame_pattern),
        ]
        subprocess.run(cmd, capture_output=True, text=True, timeout=240, check=False)
        frames = sorted(tmpdir.glob("frame_*.jpg"))
        derived_dir.mkdir(parents=True, exist_ok=True)
        for index, frame in enumerate(frames):
            target = derived_dir / f"{path.stem}_frame{index}.jpg"
            try:
                target.write_bytes(frame.read_bytes())
                analysis = analyze_image(target, crop_dir=derived_dir, tag=f"{path.stem}_f{index}")
                result.frames.append(analysis.as_dict())
            except OSError as exc:
                result.warnings.append(f"Frame {index} could not be stored: {exc}")

        # Audio track
        audio_path = tmpdir / "audio.wav"
        audio_cmd = [
            binary, "-v", "error", "-nostdin", "-y", "-i", str(path),
            "-vn", "-ac", "1", "-ar", "16000", "-t", "180", str(audio_path),
        ]
        subprocess.run(audio_cmd, capture_output=True, text=True, timeout=240, check=False)
        if audio_path.exists() and audio_path.stat().st_size > 2000:
            decoded = decode_audio(audio_path)
            if decoded.ok:
                result.has_audio = True
                analysis = analyse_audio(decoded.samples, decoded.sample_rate)
                result.audio = analysis.as_dict()
                result.duration = max(result.duration, decoded.duration)
            else:
                result.warnings.append(decoded.error)
        else:
            result.warnings.append("No audio track was found in this video.")

    probe = probe_video(path)
    for stream in probe.get("streams", []):
        if stream.get("codec_type") == "video":
            result.width = int(stream.get("width") or 0)
            result.height = int(stream.get("height") or 0)
            rate = stream.get("avg_frame_rate") or "0/1"
            try:
                num, den = rate.split("/")
                result.fps = round(float(num) / float(den), 2) if float(den) else 0.0
            except (ValueError, ZeroDivisionError):
                result.fps = 0.0
    duration = (probe.get("format") or {}).get("duration")
    if duration:
        try:
            result.duration = max(result.duration, float(duration))
        except ValueError:
            pass
    return result
