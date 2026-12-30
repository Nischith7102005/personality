"""Embeddings for memory retrieval.

Two real backends:

* `neural`  – sentence-transformers all-MiniLM-L6-v2 (384-d), used when the
  package and model are present on disk.
* `hashing` – a deterministic signed-hashing embedder over words, bigrams and
  character 4-grams projected into 384 dimensions. Always available, no model
  download, and strong enough for local semantic-ish recall when paired with
  the BM25 lexical scorer in `memory.py`.

The active backend is reported everywhere it matters (`/api/system/capabilities`
and the diagnostics panel) so nothing pretends to be the other.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Iterable

import numpy as np

from .. import config

_TOKEN = re.compile(r"[a-z0-9']+")
_STOP = {
    "the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "at", "for",
    "with", "is", "are", "was", "were", "be", "been", "being", "it", "its",
    "this", "that", "these", "those", "i", "you", "he", "she", "they", "we",
    "my", "your", "his", "her", "their", "our", "as", "by", "from", "about",
    "do", "does", "did", "have", "has", "had", "will", "would", "can", "could",
    "not", "no", "yes", "so", "if", "then", "than", "there", "here", "what",
    "which", "who", "when", "where", "how", "why",
}

_neural_model = None
_neural_error: str | None = None
_neural_tried = False


def _try_neural():
    global _neural_model, _neural_error, _neural_tried
    if _neural_tried:
        return _neural_model
    _neural_tried = True
    if config.EMBEDDER in {"hashing", "lexical"}:
        _neural_error = "Disabled by PERSONA_EMBEDDER=hashing."
        return None
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        _neural_model = SentenceTransformer(config.EMBED_MODEL, device="cpu")
    except Exception as exc:  # ImportError, OSError (no model), network failure
        _neural_error = f"{type(exc).__name__}: {exc}"
        _neural_model = None
    return _neural_model


def embedder_id() -> str:
    if _try_neural() is not None:
        return f"neural:{config.EMBED_MODEL}"
    return "hashing:tfidf-384"


def capability() -> dict:
    neural = _try_neural()
    return {
        "active": embedder_id(),
        "backend": "neural" if neural is not None else "hashing",
        "dim": config.EMBED_DIM,
        "model": config.EMBED_MODEL if neural is not None else "signed-hashing-tfidf",
        "neuralAvailable": neural is not None,
        "detail": (
            "sentence-transformers is loaded; embeddings are neural."
            if neural is not None
            else f"Neural embedder unavailable ({_neural_error}). Using deterministic "
            "hashed lexical embeddings; retrieval combines them with BM25."
        ),
    }


def _bucket(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    index = value % dim
    sign = 1.0 if (value >> 63) & 1 else -1.0
    return index, sign


def _hashing_embed(text: str, dim: int) -> np.ndarray:
    vector = np.zeros(dim, dtype=np.float32)
    lowered = text.lower()
    tokens = [t for t in _TOKEN.findall(lowered)]
    if not tokens:
        return vector
    counts: dict[str, float] = {}
    for token in tokens:
        if token in _STOP:
            continue
        counts[token] = counts.get(token, 0.0) + 1.0
    for first, second in zip(tokens, tokens[1:]):
        key = f"{first}_{second}"
        counts[key] = counts.get(key, 0.0) + 0.55
    compact = re.sub(r"\s+", " ", lowered)
    for size in (4, 5):
        for index in range(0, max(0, len(compact) - size + 1), 2):
            key = f"#{compact[index:index + size]}"
            counts[key] = counts.get(key, 0.0) + 0.25
    for key, count in counts.items():
        index, sign = _bucket(key, dim)
        vector[index] += sign * (1.0 + math.log(count))
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm else vector


def embed_texts(texts: Iterable[str]) -> np.ndarray:
    items = [t or "" for t in texts]
    if not items:
        return np.zeros((0, config.EMBED_DIM), dtype=np.float32)
    model = _try_neural()
    if model is not None:
        vectors = model.encode(
            items, batch_size=16, convert_to_numpy=True, normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)
    return np.stack([_hashing_embed(text, config.EMBED_DIM) for text in items])


def embed_text(text: str) -> np.ndarray:
    return embed_texts([text])[0]


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 or b.size == 0:
        return 0.0
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denominator) if denominator else 0.0
