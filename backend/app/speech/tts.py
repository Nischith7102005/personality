"""Speech synthesis providers.

Three real paths, chosen by what is actually installed:

1. `http`   - POST to any zero-shot cloning server you run (OpenVoice, GPT-SoVITS,
              XTTS-v2, Silencio, ...). The uploaded recordings are sent as the
              reference sample. Real voice cloning, real audio back.
2. `piper`  - local neural TTS via the `piper` binary and a voice model on disk.
              Fast and CPU-friendly, but it is a fixed voice, not a clone of the
              uploaded speaker.
3. `system` - no local TTS: the server returns a *prosody plan* measured from the
              person's recordings (rate/pitch/pause structure) and the browser
              speaks it with the OS voice. Real audio, real measured prosody,
              but explicitly **not** a clone. This is labelled as such.

The returned payload always says which of these actually happened.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .. import config, db
from . import visemes


def _piper_path() -> str | None:
    binary = config.PIPER_BIN or shutil.which("piper")
    if binary and Path(binary).exists() and config.PIPER_MODEL and Path(config.PIPER_MODEL).exists():
        return binary
    return None


def active_provider() -> str:
    if config.TTS_PROVIDER == "system":
        return "system"
    if config.TTS_PROVIDER in {"http", "auto"} and config.TTS_HTTP_URL:
        return "http"
    if config.TTS_PROVIDER in {"piper", "auto"} and _piper_path():
        return "piper"
    return "system"


def capability() -> dict[str, Any]:
    provider = active_provider()
    piper = _piper_path()
    detail = {
        "http": f"Zero-shot clone server configured at {config.TTS_HTTP_URL}.",
        "piper": f"Piper binary and voice model found ({config.PIPER_MODEL}).",
        "system": (
            "No neural TTS is installed, so speech uses the browser's own voice with "
            "prosody (rate/pitch/pauses) measured from the uploaded recordings. That is "
            "not a voice clone and the UI says so."
        ),
    }[provider]
    return {
        "active": provider,
        "piper": {
            "binary": piper,
            "model": config.PIPER_MODEL or None,
            "detail": (
                "Piper is ready." if piper else
                "Install piper (`pipx install piper-tts`) and set PERSONA_PIPER_BIN plus "
                "PERSONA_PIPER_MODEL to a downloaded .onnx voice."
            ),
        },
        "http": {
            "url": config.TTS_HTTP_URL or None,
            "voice": config.TTS_HTTP_VOICE,
            "detail": (
                "Clone server configured." if config.TTS_HTTP_URL else
                "Run a zero-shot cloning server (OpenVoice / GPT-SoVITS / XTTS-v2) and set "
                "PERSONA_TTS_URL. The server must accept POST {text, speaker_wav, language, "
                "emotion} and return audio bytes (or JSON with base64 audio)."
            ),
            "protocol": {
                "method": "POST",
                "body": {"text": "string", "speaker_wav": "path to reference wav",
                         "voice": "string", "language": "en", "emotion": "neutral"},
                "response": "audio/wav bytes, or application/json {audio_base64|audio_url}",
            },
        },
        "system": {"detail": detail},
        "detail": detail,
        "licensing": {
            "XTTS-v2": "Coqui Public Model License - non-commercial.",
            "GPT-SoVITS": "MIT (code); check the model weights you use.",
            "OpenVoice": "MIT (code); V2 checkpoints have their own terms.",
            "Piper": "MIT (code); individual voices carry their own licences.",
        },
        "hardwareNote": (
            "XTTS-v2 zero-shot runs in roughly 2-3 GB VRAM at FP16 (CPU works, slower). "
            "GPT-SoVITS few-shot fine-tuning wants 6-8 GB. Piper runs on CPU in real time."
        ),
    }


def _emotion_hint(emotion: str | None) -> str:
    return {
        "happy": "warm and upbeat",
        "sad": "quiet and low",
        "serious": "measured and serious",
        "curious": "curious, slightly rising",
        "sarcastic": "dry",
        "excited": "energetic",
        "angry": "clipped",
        "neutral": "neutral",
    }.get((emotion or "neutral").lower(), "neutral")


def _clean_for_speech(text: str) -> str:
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = cleaned.replace("—", ", ").replace("–", ", ")
    cleaned = cleaned.replace("...", ", ")
    cleaned = cleaned.replace("*", "").replace("#", "").replace("_", " ")
    cleaned = cleaned.replace("&", " and ")
    return cleaned.strip()


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> tuple[bytes, str]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "audio/wav, application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        body = response.read()
    return body, content_type


def _http_synthesize(text: str, reference: Path | None, emotion: str | None) -> dict[str, Any]:
    payload = {
        "text": text,
        "speaker_wav": str(reference) if reference else None,
        "voice": config.TTS_HTTP_VOICE,
        "language": "en",
        "emotion": _emotion_hint(emotion),
    }
    body, content_type = _post_json(f"{config.TTS_HTTP_URL}/tts", payload, config.TTS_HTTP_TIMEOUT)
    if content_type.startswith("audio/") or body[:4] == b"RIFF":
        mime = content_type.split(";")[0] if content_type.startswith("audio/") else "audio/wav"
        return {"mode": "audio", "provider": "http", "audio": body, "mime": mime}
    try:
        parsed = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        raise RuntimeError("Clone server returned neither audio nor JSON.")
    if parsed.get("audio_base64"):
        return {
            "mode": "audio",
            "provider": "http",
            "audio": base64.b64decode(parsed["audio_base64"]),
            "mime": parsed.get("mime", "audio/wav"),
        }
    if parsed.get("audio_url"):
        with urllib.request.urlopen(parsed["audio_url"], timeout=30) as response:
            return {"mode": "audio", "provider": "http", "audio": response.read(), "mime": "audio/wav"}
    raise RuntimeError(parsed.get("error") or "Clone server response contained no audio.")


def _piper_synthesize(text: str) -> dict[str, Any]:
    binary = _piper_path()
    if not binary:
        raise RuntimeError("Piper is not configured.")
    with tempfile.TemporaryDirectory(prefix="persona-tts-") as tmp:
        out = Path(tmp) / "out.wav"
        proc = subprocess.run(
            [binary, "--model", config.PIPER_MODEL, "--output_file", str(out)],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0 or not out.exists():
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace")[:300] or "Piper failed")
        return {"mode": "audio", "provider": "piper", "audio": out.read_bytes(), "mime": "audio/wav"}


def reference_sample(person_id: str) -> Path | None:
    profile = db.row(
        "SELECT sample_path FROM voice_profiles WHERE person_id = ? AND sample_path IS NOT NULL "
        "ORDER BY created_at DESC LIMIT 1",
        (person_id,),
    )
    if profile and profile["sample_path"]:
        path = Path(profile["sample_path"])
        if path.exists():
            return path
    return None


def voice_stats(person_id: str) -> dict[str, Any]:
    found = db.row(
        "SELECT stats FROM voice_profiles WHERE person_id = ? ORDER BY created_at DESC LIMIT 1",
        (person_id,),
    )
    return db.loads(found["stats"], {}) if found else {}


def synthesize(person_id: str, text: str, emotion: str | None = None,
               speed: float = 1.0) -> dict[str, Any]:
    spoken = _clean_for_speech(text)
    stats = voice_stats(person_id)
    plan = stats.get("prosodyPlan") or {
        "rate": 1.0, "pitch": 1.0, "volume": 1.0, "style": "neutral", "basedOn": {},
    }
    rate = stats.get("syllableRate") or 4.2
    timeline = visemes.timeline(spoken, syllable_rate=rate, speed=speed)
    provider = active_provider()

    script = {
        "rate": round(float(plan.get("rate", 1.0)) * speed, 3),
        "pitch": round(float(plan.get("pitch", 1.0)), 3),
        "volume": float(plan.get("volume", 1.0)),
        "pauses": [],
        "style": _emotion_hint(emotion) if emotion else plan.get("style", "neutral"),
    }

    if provider == "http":
        try:
            result = _http_synthesize(spoken, reference_sample(person_id), emotion)
            return {
                "status": "ok",
                "mode": "audio",
                "provider": "http",
                "audio_base64": base64.b64encode(result["audio"]).decode(),
                "mime": result["mime"],
                "script": script,
                "visemes": timeline,
                "detail": "Synthesised by the configured zero-shot clone server.",
                "clone_similarity_note": "Audio generated from the uploaded reference recording.",
            }
        except Exception as exc:
            fallback_reason = f"Clone server call failed: {exc}"
    elif provider == "piper":
        try:
            result = _piper_synthesize(spoken)
            return {
                "status": "ok",
                "mode": "audio",
                "provider": "piper",
                "audio_base64": base64.b64encode(result["audio"]).decode(),
                "mime": "audio/wav",
                "script": script,
                "visemes": timeline,
                "detail": "Synthesised locally with Piper.",
                "clone_similarity_note": (
                    "Piper uses a fixed downloaded voice; prosody is matched to the measured "
                    "recording but the timbre is not the person's."
                ),
            }
        except Exception as exc:
            fallback_reason = f"Piper failed: {exc}"
    else:
        fallback_reason = (
            "No neural TTS backend is installed. The browser's system voice speaks this line "
            "with the rate and pitch measured from the uploaded recordings."
        )

    return {
        "status": "ok",
        "mode": "script",
        "provider": "system",
        "audio_base64": None,
        "mime": "audio/wav",
        "script": script,
        "visemes": timeline,
        "detail": fallback_reason,
        "clone_similarity_note": (
            "System voice is not a clone of the person's voice. It only reproduces measured "
            "tempo and pitch centre."
        ),
    }
