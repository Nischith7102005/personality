"""Persistent memory: indexing, hybrid retrieval and consolidation.

Short-term memory is the live conversation. Long-term memory lives in SQLite as
`memories` rows with an embedding each; retrieval is hybrid (cosine over the
embedding index + BM25 lexical scoring + importance + recency), so a query like
"what helped you clear your head" still finds "cycling around Bengaluru" even
when the words do not overlap.

Nothing is claimed as remembered unless a memory row exists and clears the
relevance threshold — see `responder.py`.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from typing import Any, Iterable

import numpy as np

from .. import db
from ..config import EMBED_DIM, RETRIEVAL_TOP_K
from . import embedding
from .providers import ChatMessage, LLMProvider

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "for", "with", "is",
    "are", "was", "were", "be", "been", "it", "its", "this", "that", "i", "you", "me",
    "my", "your", "do", "does", "did", "what", "when", "where", "who", "how", "why",
    "about", "there", "here", "then", "than", "so", "if", "we", "they", "he", "she",
    "remember", "said", "say", "tell", "told", "know", "think", "just", "can", "could",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9']+", (text or "").lower()) if t not in _STOP and len(t) > 1]


def _vector_to_blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def _blob_to_vector(blob: bytes, dim: int = EMBED_DIM) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32, count=dim)


def index_item(owner_type: str, owner_id: str, person_id: str, text: str) -> None:
    vector = embedding.embed_text(text)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO embeddings (owner_type, owner_id, person_id, model, dim, vector) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(owner_type, owner_id) DO UPDATE SET "
            "model = excluded.model, dim = excluded.dim, vector = excluded.vector",
            (owner_type, owner_id, person_id, embedding.embedder_id(), vector.size, _vector_to_blob(vector)),
        )


def add_memory(
    person_id: str,
    text: str,
    *,
    kind: str = "fact",
    importance: float = 0.6,
    source: str = "document",
    evidence_id: str | None = None,
    conversation_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> str:
    existing = db.row(
        "SELECT id, text FROM memories WHERE person_id = ? AND lower(text) = lower(?) LIMIT 1",
        (person_id, text.strip()),
    )
    if existing:
        return existing["id"]
    memory_id = db.new_id("mem")
    db.insert("memories", {
        "id": memory_id,
        "person_id": person_id,
        "kind": kind,
        "text": text.strip()[:4000],
        "importance": max(0.0, min(1.0, importance)),
        "source": source,
        "evidence_id": evidence_id,
        "conversation_id": conversation_id,
        "meta": meta or {},
        "created_at": db.now(),
    })
    try:
        index_item("memory", memory_id, person_id, text)
    except Exception:
        pass
    return memory_id


def delete_memory(person_id: str, memory_id: str) -> bool:
    found = db.row("SELECT id FROM memories WHERE id = ? AND person_id = ?", (memory_id, person_id))
    if not found:
        return False
    with db.transaction() as conn:
        conn.execute("DELETE FROM embeddings WHERE owner_type = 'memory' AND owner_id = ?", (memory_id,))
        conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    return True


def update_memory(person_id: str, memory_id: str, *, text: str | None = None,
                  importance: float | None = None, kind: str | None = None) -> bool:
    found = db.row("SELECT * FROM memories WHERE id = ? AND person_id = ?", (memory_id, person_id))
    if not found:
        return False
    changes: dict[str, Any] = {}
    if text is not None and text.strip():
        changes["text"] = text.strip()[:4000]
    if importance is not None:
        changes["importance"] = max(0.0, min(1.0, importance))
    if kind is not None:
        changes["kind"] = kind
    if not changes:
        return True
    db.update("memories", memory_id, changes)
    if "text" in changes:
        index_item("memory", memory_id, person_id, changes["text"])
    return True


def load_vectors(person_id: str, owner_type: str = "memory") -> dict[str, np.ndarray]:
    rows = db.rows(
        "SELECT owner_id, vector, dim FROM embeddings WHERE person_id = ? AND owner_type = ?",
        (person_id, owner_type),
    )
    vectors: dict[str, np.ndarray] = {}
    for item in rows:
        try:
            vectors[item["owner_id"]] = _blob_to_vector(item["vector"], item["dim"])
        except (ValueError, TypeError):
            continue
    return vectors


def _bm25(query_tokens: list[str], documents: list[tuple[str, list[str]]], k1: float = 1.4,
          b: float = 0.72) -> dict[str, float]:
    if not query_tokens or not documents:
        return {}
    lengths = [len(tokens) for _, tokens in documents]
    average = sum(lengths) / len(lengths) if lengths else 1.0
    df = Counter()
    for _, tokens in documents:
        for token in set(tokens):
            df[token] += 1
    total = len(documents)
    scores: dict[str, float] = {}
    for (memory_id, tokens), length in zip(documents, lengths):
        counts = Counter(tokens)
        score = 0.0
        for token in query_tokens:
            if token not in counts:
                continue
            idf = math.log(1 + (total - df[token] + 0.5) / (df[token] + 0.5))
            tf = counts[token]
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * length / (average or 1.0)))
        if score:
            scores[memory_id] = score
    return scores


def retrieve(
    person_id: str,
    query: str,
    *,
    k: int = RETRIEVAL_TOP_K,
    kinds: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    rows = db.rows(
        "SELECT * FROM memories WHERE person_id = ? ORDER BY created_at DESC LIMIT 4000", (person_id,)
    )
    if not rows:
        return []
    if kinds:
        allowed = set(kinds)
        rows = [row for row in rows if row["kind"] in allowed]
    if not rows:
        return []

    query_tokens = _tokens(query)
    query_vector = embedding.embed_text(query)
    vectors = load_vectors(person_id)
    documents = [(row["id"], _tokens(row["text"])) for row in rows]
    lexical = _bm25(query_tokens, documents)
    lexical_max = max(lexical.values()) if lexical else 1.0

    token_map = {memory_id: set(tokens) for memory_id, tokens in documents}
    now = time.time()
    scored: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        vector = vectors.get(row["id"])
        semantic = float(np.dot(query_vector, vector)) if vector is not None else 0.0
        lexical_score = lexical.get(row["id"], 0.0) / lexical_max if lexical_max else 0.0
        age_days = max(0.0, (now - row["created_at"]) / 86400.0)
        recency = 1.0 / (1.0 + age_days / 45.0)
        importance = float(row["importance"] or 0.5)
        kind_boost = 0.04 if row["kind"] in {"user_fact", "episode"} else 0.0
        length_penalty = min(0.08, len(row["text"]) / 6000.0)
        score = (
            0.52 * semantic
            + 0.32 * lexical_score
            + 0.09 * importance
            + 0.06 * recency
            + kind_boost
            - length_penalty
        )
        matched = [token for token in query_tokens if token in token_map.get(row["id"], set())]
        scored.append((
            score,
            {
                "id": row["id"],
                "text": row["text"],
                "kind": row["kind"],
                "importance": importance,
                "source": row["source"],
                "evidenceId": row["evidence_id"],
                "conversationId": row["conversation_id"],
                "createdAt": row["created_at"],
                "score": round(score, 4),
                "semantic": round(semantic, 4),
                "lexical": round(lexical_score, 4),
                "matchedTerms": matched[:6],
            },
        ))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    results = [item for _, item in scored[:k]]
    if results:
        with db.transaction() as conn:
            conn.executemany(
                "UPDATE memories SET last_used = ? WHERE id = ?",
                [(now, item["id"]) for item in results],
            )
    return results


def digest(person_id: str) -> dict[str, Any]:
    total = db.row("SELECT COUNT(*) AS n FROM memories WHERE person_id = ?", (person_id,))
    by_kind = db.rows(
        "SELECT kind, COUNT(*) AS n FROM memories WHERE person_id = ? GROUP BY kind ORDER BY n DESC",
        (person_id,),
    )
    recent = db.rows(
        "SELECT id, text, kind, importance, source, created_at FROM memories "
        "WHERE person_id = ? ORDER BY created_at DESC LIMIT 40",
        (person_id,),
    )
    user_facts = db.rows(
        "SELECT id, text, created_at FROM memories WHERE person_id = ? AND kind = 'user_fact' "
        "ORDER BY created_at DESC LIMIT 30",
        (person_id,),
    )
    return {
        "total": total["n"] if total else 0,
        "byKind": {item["kind"]: item["n"] for item in by_kind},
        "recent": [dict(item) for item in recent],
        "userFacts": [dict(item) for item in user_facts],
        "embedder": embedding.embedder_id(),
    }


USER_FACT_PATTERNS = [
    (re.compile(r"\bmy name is\s+([A-Z][\w'’-]+)", re.IGNORECASE), "name"),
    (re.compile(r"\bi(?:'m| am) (?:a|an) ([a-z ]{3,40})", re.IGNORECASE), "role"),
    (re.compile(r"\bi live in ([A-Z][\w ,'-]{2,40})", re.IGNORECASE), "location"),
    (re.compile(r"\bi(?:'m| am) (?:learning|working on|building) ([^.]{3,80})", re.IGNORECASE), "project"),
    (re.compile(r"\bi (?:love|enjoy|like|hate|prefer) ([^.]{3,80})", re.IGNORECASE), "preference"),
    (re.compile(r"\bi work (?:at|as) ([^.]{3,60})", re.IGNORECASE), "work"),
]


def extract_user_facts(message: str) -> list[tuple[str, str]]:
    """Small, honest extraction of facts the *user* shares, for continuity."""
    found: list[tuple[str, str]] = []
    for pattern, kind in USER_FACT_PATTERNS:
        match = pattern.search(message)
        if match:
            value = match.group(1).strip().rstrip(".")
            if len(value) >= 2:
                found.append((kind, f"The user's {kind}: {value}."))
    return found


def consolidate_turn(person_id: str, conversation_id: str, user_message: str,
                     assistant_reply: str) -> list[str]:
    """Store what the user revealed so it survives the session."""
    stored: list[str] = []
    for _, fact in extract_user_facts(user_message):
        memory_id = add_memory(
            person_id,
            fact,
            kind="user_fact",
            importance=0.8,
            source="conversation",
            conversation_id=conversation_id,
        )
        stored.append(memory_id)
    if len(user_message) > 120 and re.search(r"\b(i|my|me)\b", user_message, re.IGNORECASE):
        # A longer personal disclosure is worth keeping as an episode.
        summarised = re.sub(r"\s+", " ", user_message)[:400]
        memory_id = add_memory(
            person_id,
            f"The user told me: {summarised}",
            kind="episode",
            importance=0.55,
            source="conversation",
            conversation_id=conversation_id,
        )
        stored.append(memory_id)
    return stored


def summarise_conversation(conversation_id: str, person_id: str,
                           provider: LLMProvider | None = None) -> str:
    messages = db.rows(
        "SELECT role, text FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
        (conversation_id,),
    )
    if len(messages) < 6:
        return ""
    transcript = "\n".join(f"{m['role']}: {m['text'][:500]}" for m in messages[-40:])
    summary = ""
    if provider is not None:
        try:
            summary = provider.complete([
                ChatMessage("system", "You compress conversations into dense factual notes. No preamble."),
                ChatMessage("user",
                            "Summarise this conversation in at most 4 sentences, keeping concrete facts, "
                            "names, plans and emotional beats. Do not invent anything.\n\n" + transcript),
            ], temperature=0.2, max_tokens=220).strip()
        except Exception:
            summary = ""
    if not summary:
        user_lines = [m["text"] for m in messages if m["role"] == "user"]
        summary = "Conversation covered: " + "; ".join(
            re.sub(r"\s+", " ", line)[:120] for line in user_lines[-4:]
        )[:600]
    with db.transaction() as conn:
        conn.execute("UPDATE conversations SET summary = ?, updated_at = ? WHERE id = ?",
                     (summary, db.now(), conversation_id))
    return summary
