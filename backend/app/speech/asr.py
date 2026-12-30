"""Speech recognition providers.

Order of preference, all real:
  1. faster-whisper  - local CTranslate2 model on disk (best quality/hardware ratio).
  2. HTTP endpoint   - whisper.cpp server or any `/inference` compatible service.
  3. whisper.cpp CLI - if a binary and model path are configured.
  4. browser         - the client uses the Web Speech API; the server is not involved.

If none of 1-3 is available, `capability()` says so and `/api/asr` returns 501 with
that explanation instead of inventing a transcript.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .. import config

_model = None
_model_error: str | None = None


def _faster_whisper():
    global _model, _model_error
    if _model is not None:
        return _model
    if _model_error:
        return None
    if config.ASR_PROVIDER in {"browser", "http", "whispercpp"}:
        _model_error = f"Disabled by PERSONA_ASR_PROVIDER={config.ASR_PROVIDER}."
        return None
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model_dir = config.WHISPER_DIR or config.WHISPER_MODEL
        _model = WhisperModel(model_dir, device="cpu", compute_type="int8")
        return _model
    except Exception as exc:
        _model_error = f"{type(exc).__name__}: {exc}"
        return None


def active_provider() -> str:
    if config.ASR_PROVIDER in {"browser"}:
        return "browser"
    if _faster_whisper() is not None:
        return "faster-whisper"
    if config.ASR_HTTP_URL:
        return "http"
    if config.WHISPER_BIN and config.WHISPER_DIR:
        return "whispercpp"
    return "browser"


def capability() -> dict[str, Any]:
    provider = active_provider()
    return {
        "active": provider,
        "fasterWhisper": {
            "installed": _model is not None,
            "model": config.WHISPER_MODEL,
            "detail": (
                "faster-whisper model loaded."
                if _model is not None
                else f"faster-whisper unavailable: {_model_error}. Install with "
                "`pip install faster-whisper` and download a CTranslate2 model "
                "(for example `Systran/faster-whisper-small`), then set "
                "PERSONA_WHISPER_MODEL or PERSONA_WHISPER_DIR."
            ),
        },
        "http": {
            "url": config.ASR_HTTP_URL or None,
            "detail": (
                "HTTP ASR configured." if config.ASR_HTTP_URL else
                "Set PERSONA_ASR_URL to a whisper.cpp server (`--convert`) or any endpoint "
                "accepting multipart `file` and returning {text, segments}."
            ),
        },
        "whispercpp": {
            "binary": config.WHISPER_BIN or None,
            "detail": (
                "whisper.cpp binary configured." if config.WHISPER_BIN else
                "Set PERSONA_WHISPER_BIN and PERSONA_WHISPER_DIR to use the whisper.cpp CLI."
            ),
        },
        "browser": {
            "detail": (
                "Speech recognition runs in the browser (Web Speech API, Chrome/Edge). "
                "Audio is transcribed by the browser vendor's service, not locally — the UI "
                "tells the user this before it starts."
            ),
        },
        "detail": {
            "faster-whisper": "Local faster-whisper transcription.",
            "http": "Transcription via the configured HTTP server.",
            "whispercpp": "Transcription via the whisper.cpp CLI.",
            "browser": "Browser speech recognition (vendor cloud service).",
        }[provider],
    }


def transcribe(path: Path) -> dict[str, Any]:
    provider = active_provider()
    if provider == "faster-whisper":
        model = _faster_whisper()
        assert model is not None
        segments, info = model.transcribe(str(path), vad_filter=True, beam_size=1)
        parts = []
        pieces = []
        for segment in segments:
            parts.append(segment.text.strip())
            pieces.append({
                "start": round(segment.start, 2),
                "end": round(segment.end, 2),
                "text": segment.text.strip(),
            })
        text = " ".join(p for p in parts if p).strip()
        return {
            "text": text,
            "provider": "faster-whisper",
            "confidence": None,
            "duration_ms": round(getattr(info, "duration", 0.0) * 1000, 1),
            "segments": pieces,
        }
    if provider == "http":
        boundary = f"----persona{uuid.uuid4().hex}"
        body = bytearray()
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'.encode()
        body += b"Content-Type: application/octet-stream\r\n\r\n"
        body += path.read_bytes()
        body += f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(
            f"{config.ASR_HTTP_URL}/inference",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
        return {
            "text": (data.get("text") or "").strip(),
            "provider": "http",
            "confidence": data.get("confidence"),
            "duration_ms": float(data.get("duration_ms") or 0),
            "segments": data.get("segments") or [],
        }
    if provider == "whispercpp":
        binary = config.WHISPER_BIN
        model = config.WHISPER_DIR
        if not binary or not model:
            raise RuntimeError("whisper.cpp is not fully configured.")
        proc = subprocess.run(
            [binary, "-m", model, "-f", str(path), "-nt", "-otxt"],
            capture_output=True, text=True, timeout=600, check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr[-400:] or "whisper.cpp failed")
        txt = Path(f"{path}.txt")
        text = txt.read_text(encoding="utf-8", errors="replace").strip() if txt.exists() else proc.stdout.strip()
        return {"text": text, "provider": "whispercpp", "confidence": None,
                "duration_ms": 0.0, "segments": []}
    raise RuntimeError(
        "No server-side speech recognition backend is configured. Use the microphone in the "
        "browser (Web Speech API) or install faster-whisper / point PERSONA_ASR_URL at a "
        "whisper server."
    )


def binaries_present() -> dict[str, bool]:
    return {
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "whisper": bool(config.WHISPER_BIN and Path(config.WHISPER_BIN).exists()),
    }
