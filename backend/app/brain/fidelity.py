"""Personality fidelity evaluation.

Measured metrics only where measurement is possible, and explicit nulls where a
human rating is required. Nothing here claims a "scientifically verified
personality reconstruction".

Measured:
  * retrieval accuracy  - leave-one-out probes: take a stored memory, build a
    question from its own content, retrieve, and count whether it comes back in
    the top 1 / top 3. This is a real measurement of the memory engine.
  * style congruence    - generate replies through the live pipeline, then
    compare length/emoji/question-rate against the measured chat statistics.
  * vocabulary overlap  - Jaccard similarity between reply vocabulary and the
    person's own vocabulary pool.
  * grounding rate      - share of replies that assert no fact outside the
    retrieved evidence (checked against the provenance list).
  * voice consistency   - pairwise similarity between voice fingerprints from
    separate recordings (only when two or more exist).
Subjective (returned as null, with instructions): warmth, "feels like them",
humour accuracy.
"""

from __future__ import annotations

import re
from typing import Any

from .. import db
from ..extract.audio import compare_fingerprints
from . import memory, prompt, responder
from .providers import LLMProvider

PROBES = [
    "tell me about yourself",
    "what are you into?",
    "what do you think about the work you do?",
    "where are you from?",
    "what do you remember most clearly?",
]


def _words(text: str) -> set[str]:
    stop = {
        "the", "a", "an", "and", "or", "is", "are", "was", "to", "of", "in", "it", "i",
        "you", "that", "this", "my", "me", "for", "on", "with", "do", "what", "so", "be",
        "not", "have", "at", "as", "but", "if", "we", "they", "he", "she", "there", "then",
    }
    return {w for w in re.findall(r"[a-z']{3,}", text.lower()) if w not in stop}


def _probe_for(memory_text: str) -> str:
    tokens = [t for t in re.findall(r"[A-Za-z']{4,}", memory_text) if t.lower() not in {
        "what", "when", "where", "that", "this", "with", "have", "been", "they", "them",
        "your", "their", "about", "would", "could", "should", "there", "which", "because",
    }]
    if not tokens:
        return "what do you remember?"
    keyword = tokens[min(3, len(tokens) - 1)]
    templates = [
        f"what do you remember about {keyword}?",
        f"you mentioned {keyword} - tell me about that",
        f"what was it like with {keyword}?",
    ]
    return templates[len(memory_text) % len(templates)]


def retrieval_accuracy(person_id: str, sample: int = 12) -> dict[str, Any]:
    rows = db.rows(
        "SELECT id, text FROM memories WHERE person_id = ? ORDER BY importance DESC, created_at DESC LIMIT ?",
        (person_id, sample * 4),
    )
    if not rows:
        return {"measured": False, "reason": "No memories are indexed yet."}
    evaluated = 0
    top1 = 0
    top3 = 0
    misses: list[dict[str, Any]] = []
    step = max(1, len(rows) // sample)
    for row in rows[::step][:sample]:
        query = _probe_for(row["text"])
        results = memory.retrieve(person_id, query, k=4)
        ids = [item["id"] for item in results]
        evaluated += 1
        if ids[:1] == [row["id"]]:
            top1 += 1
        if row["id"] in ids[:3]:
            top3 += 1
        elif len(misses) < 4:
            misses.append({
                "probe": query,
                "expected": row["text"][:120],
                "returned": results[0]["text"][:120] if results else None,
            })
    return {
        "measured": True,
        "evaluated": evaluated,
        "top1": round(top1 / evaluated, 3),
        "top3": round(top3 / evaluated, 3),
        "method": "leave-one-out keyword probes against the live hybrid retriever",
        "misses": misses,
        "sampleProbe": _probe_for(rows[0]["text"]),
    }


def style_congruence(person: dict[str, Any], profile: dict[str, Any],
                     provider: LLMProvider | None, prompts: list[str] | None = None) -> dict[str, Any]:
    style = (profile.get("communication") or {}).get("style") or {}
    if not style.get("measured"):
        return {"measured": False, "reason": "No chat export supplied, so style cannot be measured."}

    replies: list[str] = []
    for query in (prompts or PROBES):
        context = responder.prepare(person, profile, query)
        text = ""
        for event in responder.stream_reply(person, profile, query, [], provider, context=context):
            if event["type"] == "final":
                text = event["text"]
        if text:
            replies.append(text)
    if not replies:
        return {"measured": False, "reason": "No replies could be generated for evaluation."}

    lengths = [len(re.findall(r"[A-Za-z']+", reply)) for reply in replies]
    avg_words = sum(lengths) / len(lengths)
    emoji = sum(1 for reply in replies for _ in re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", reply))
    questions = sum(1 for reply in replies if reply.rstrip().endswith("?"))

    target_words = float(style.get("avgWords") or 0)
    vocab_pool = set(style.get("vocabulary") or [])
    reply_vocab: set[str] = set()
    for reply in replies:
        reply_vocab |= _words(reply)

    overlap = 0.0
    if vocab_pool and reply_vocab:
        intersection = len(vocab_pool & reply_vocab)
        union = len(vocab_pool | reply_vocab)
        overlap = round(intersection / union, 3) if union else 0.0

    length_delta = abs(avg_words - target_words) / max(target_words, 1.0)
    return {
        "measured": True,
        "samples": len(replies),
        "avgReplyWords": round(avg_words, 2),
        "targetAvgWords": target_words,
        "lengthDelta": round(length_delta, 3),
        "lengthScore": round(max(0.0, 1.0 - length_delta), 3),
        "emojiPerReply": round(emoji / len(replies), 3),
        "targetEmojiPerMessage": style.get("emojiPerMessage"),
        "questionRate": round(questions / len(replies), 3),
        "targetQuestionRate": style.get("questionRate"),
        "vocabularyOverlap": overlap,
        "replies": replies[:5],
        "method": "live generation through the active reply pipeline, compared to measured chat statistics",
    }


def grounding_rate(person: dict[str, Any], profile: dict[str, Any],
                   provider: LLMProvider | None) -> dict[str, Any]:
    """Fraction of replies whose content stays inside retrieved evidence."""
    evidence_pool = " ".join(
        row["fact"] for row in db.rows(
            "SELECT fact FROM evidence WHERE person_id = ? ORDER BY confidence DESC LIMIT 400",
            (person["id"],),
        )
    )
    if not evidence_pool:
        return {"measured": False, "reason": "No evidence has been extracted yet."}
    evidence_words = _words(evidence_pool)
    supported = 0
    checked = 0
    unsupported_examples: list[str] = []
    for query in PROBES:
        context = responder.prepare(person, profile, query)
        retrieved = " ".join(item["text"] for item in context["memories"])
        retrieved_words = _words(retrieved)
        final = ""
        for event in responder.stream_reply(person, profile, query, [], provider, context=context):
            if event["type"] == "final":
                final = event["text"]
        if not final:
            continue
        checked += 1
        novel = _words(final) - evidence_words - retrieved_words
        if len(novel) <= 3:  # ordinary connective words are expected
            supported += 1
        elif len(unsupported_examples) < 3:
            unsupported_examples.append(final[:200])
    if not checked:
        return {"measured": False, "reason": "No replies generated."}
    return {
        "measured": True,
        "checked": checked,
        "supported": supported,
        "rate": round(supported / checked, 3),
        "examplesWithNovelTerms": unsupported_examples,
        "method": "reply vocabulary diffed against extracted evidence and the retrieved memories for that turn",
    }


def voice_consistency(person_id: str) -> dict[str, Any]:
    rows = db.rows(
        "SELECT id, stats FROM voice_profiles WHERE person_id = ? ORDER BY created_at DESC",
        (person_id,),
    )
    fingerprints = []
    for row in rows:
        stats = db.loads(row["stats"], {})
        if stats.get("fingerprint"):
            fingerprints.append(stats["fingerprint"])
    if len(fingerprints) < 2:
        return {
            "measured": False,
            "reason": (
                "Need at least two analysed recordings to measure voice consistency."
                if len(fingerprints) == 1 else "No analysed recordings."
            ),
            "recordingsAnalysed": len(fingerprints),
        }
    scores = []
    for index, first in enumerate(fingerprints):
        for second in fingerprints[index + 1:]:
            scores.append(compare_fingerprints(first, second))
    return {
        "measured": True,
        "recordingsAnalysed": len(fingerprints),
        "pairwiseSimilarity": [round(s, 3) for s in scores],
        "meanSimilarity": round(sum(scores) / len(scores), 3) if scores else 0.0,
        "method": "cosine similarity between log-scaled acoustic fingerprints (F0, jitter, shimmer, spectrum, rate, formants)",
        "caveat": "Recording conditions change these values; similarity is not speaker verification.",
    }


def report(person: dict[str, Any], profile: dict[str, Any],
           provider: LLMProvider | None) -> dict[str, Any]:
    evidence_rows = db.rows("SELECT category, basis, confidence, extractor FROM evidence WHERE person_id = ?",
                            (person["id"],))
    by_basis: dict[str, int] = {}
    by_extractor: dict[str, int] = {}
    for row in evidence_rows:
        by_basis[row["basis"]] = by_basis.get(row["basis"], 0) + 1
        by_extractor[row["extractor"].split(":")[0]] = by_extractor.get(row["extractor"].split(":")[0], 0) + 1
    confidences = [float(row["confidence"]) for row in evidence_rows] or [0.0]

    measured = {
        "retrieval": retrieval_accuracy(person["id"]),
        "style": style_congruence(person, profile, provider),
        "grounding": grounding_rate(person, profile, provider),
        "voice": voice_consistency(person["id"]),
        "evidence": {
            "total": len(evidence_rows),
            "byBasis": by_basis,
            "byExtractor": by_extractor,
            "meanConfidence": round(sum(confidences) / len(confidences), 3),
            "explicitShare": round(by_basis.get("explicit", 0) / max(len(evidence_rows), 1), 3),
        },
    }

    scores = [
        measured["retrieval"].get("top3"),
        measured["style"].get("lengthScore"),
        measured["style"].get("vocabularyOverlap"),
        measured["grounding"].get("rate"),
    ]
    numeric = [s for s in scores if isinstance(s, (int, float))]
    composite = round(sum(numeric) / len(numeric), 3) if numeric else None

    return {
        "personId": person["id"],
        "generatedAt": db.now(),
        "composite": composite,
        "compositeLabel": (
            "Measured fidelity index: mean of retrieval top-3, reply-length congruence, "
            "vocabulary overlap and grounding rate. It is a diagnostic, not a personality score."
        ),
        "measured": measured,
        "subjective": {
            "status": "requires human rating",
            "dimensions": [
                {"id": "warmth", "question": "Does this feel like the warmth of the real person?", "score": None},
                {"id": "humour", "question": "Do the jokes land the way theirs did?", "score": None},
                {"id": "recognition", "question": "Would someone who knew them recognise them here?", "score": None},
            ],
            "note": "These need a human rater who knew the person. The app does not guess them.",
        },
        "limitations": [
            "The composite is computed from retrieval, style and grounding measurements on the "
            "material in this database — not from a validated psychometric instrument.",
            "A small dataset (a few documents, a handful of messages) cannot represent a whole person.",
            "Style measurement is only available when a chat export was supplied.",
            "Voice similarity is measured between uploaded recordings, not between a clone and the original; "
            "that requires a TTS backend whose output can be re-analysed.",
        ],
        "provider": provider.id if provider else "grounded",
    }
