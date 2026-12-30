"""Runtime configuration for the Persona engine.

Every provider is optional. Nothing here silently reaches the network: a
provider only becomes active when its URL / binary / model is configured, and
the capability endpoints report exactly what is missing when it is not.
"""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _path(env: str, default: Path) -> Path:
    raw = os.environ.get(env)
    return Path(raw).expanduser().resolve() if raw else default


DATA_DIR = _path("PERSONA_DATA_DIR", BACKEND_DIR / "data")
UPLOAD_DIR = DATA_DIR / "uploads"
DERIVED_DIR = DATA_DIR / "derived"
GLB_DIR = DATA_DIR / "avatar_models"
DB_PATH = DATA_DIR / "persona.db"
FRONTEND_DIST = PROJECT_ROOT / "dist"

# ---------------------------------------------------------------------------
# LLM. 'auto' probes ollama -> openai-compatible -> llama.cpp and otherwise
# reports "no language model configured" instead of faking an answer.
# ---------------------------------------------------------------------------
LLM_PROVIDER = os.environ.get("PERSONA_LLM_PROVIDER", "auto").strip().lower()
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
OPENAI_BASE_URL = os.environ.get("PERSONA_OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_API_KEY = os.environ.get("PERSONA_OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("PERSONA_OPENAI_MODEL", "gpt-4o-mini")
LLAMACPP_URL = os.environ.get("PERSONA_LLAMACPP_URL", "").rstrip("/")
LLAMACPP_MODEL = os.environ.get("PERSONA_LLAMACPP_MODEL", "local")
LLM_TEMPERATURE = float(os.environ.get("PERSONA_LLM_TEMPERATURE", "0.75"))
LLM_MAX_TOKENS = int(os.environ.get("PERSONA_LLM_MAX_TOKENS", "320"))

# ---------------------------------------------------------------------------
# Speech output. system -> browser SpeechSynthesis (real audio, not cloned).
# http -> any zero-shot cloning server you run (OpenVoice, GPT-SoVITS, XTTS,
# Silencio, ...). piper -> local neural TTS binary.
# ---------------------------------------------------------------------------
TTS_PROVIDER = os.environ.get("PERSONA_TTS_PROVIDER", "auto").strip().lower()
TTS_HTTP_URL = os.environ.get("PERSONA_TTS_URL", "").rstrip("/")
TTS_HTTP_VOICE = os.environ.get("PERSONA_TTS_VOICE", "default")
TTS_HTTP_TIMEOUT = float(os.environ.get("PERSONA_TTS_TIMEOUT", "45"))
PIPER_BIN = os.environ.get("PERSONA_PIPER_BIN", "")
PIPER_MODEL = os.environ.get("PERSONA_PIPER_MODEL", "")

# ---------------------------------------------------------------------------
# Speech input. browser -> Web Speech API in the client. faster-whisper ->
# local model on disk. http -> whisper.cpp / any /inference-compatible server.
# ---------------------------------------------------------------------------
ASR_PROVIDER = os.environ.get("PERSONA_ASR_PROVIDER", "auto").strip().lower()
ASR_HTTP_URL = os.environ.get("PERSONA_ASR_URL", "").rstrip("/")
WHISPER_MODEL = os.environ.get("PERSONA_WHISPER_MODEL", "small")
WHISPER_DIR = os.environ.get("PERSONA_WHISPER_DIR", "")
WHISPER_BIN = os.environ.get("PERSONA_WHISPER_BIN", "")

# ---------------------------------------------------------------------------
# Embeddings. neural -> sentence-transformers all-MiniLM-L6-v2 if installed.
# hashing -> deterministic 384-dim hashed TF-IDF (always available, lexical).
# ---------------------------------------------------------------------------
EMBEDDER = os.environ.get("PERSONA_EMBEDDER", "auto").strip().lower()
EMBED_MODEL = os.environ.get("PERSONA_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBED_DIM = 384

# ---------------------------------------------------------------------------
# Hardware / limits
# ---------------------------------------------------------------------------
HARDWARE_PROFILE = os.environ.get("PERSONA_HARDWARE_PROFILE", "auto").strip().lower()
MAX_UPLOAD_MB = int(os.environ.get("PERSONA_MAX_UPLOAD_MB", "512"))
MAX_CONCURRENT_JOBS = int(os.environ.get("PERSONA_MAX_CONCURRENT_JOBS", "1"))
RETRIEVAL_TOP_K = int(os.environ.get("PERSONA_RETRIEVAL_TOP_K", "6"))

# Optional shared-secret gate for the whole API (recommended when the port is
# reachable from anything other than localhost).
ACCESS_TOKEN = os.environ.get("PERSONA_ACCESS_TOKEN", "").strip()

ALLOWED_IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tif", ".tiff"}
ALLOWED_AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".webm", ".aiff"}
ALLOWED_VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
ALLOWED_DOC = {
    ".txt", ".md", ".markdown", ".json", ".csv", ".tsv", ".pdf", ".docx", ".doc",
    ".eml", ".rtf", ".html", ".htm", ".log", ".vtt", ".srt",
}
ALLOWED_AVATAR = {".glb", ".gltf", ".vrm", ".fbx"}


def ensure_dirs() -> None:
    for path in (DATA_DIR, UPLOAD_DIR, DERIVED_DIR, GLB_DIR):
        path.mkdir(parents=True, exist_ok=True)
