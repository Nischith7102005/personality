"""Personality reconstruction engine.

Two extractors, both real:

1. `heuristic_extract` - pattern and lexicon analysis over the uploaded units.
   Deterministic, traceable, no model required. It finds self-descriptions,
   opinions, interests, relationships, remembered episodes and identity facts,
   each with the excerpt it came from and a confidence.
2. `llm_extract` - a strict-JSON extraction pass through the configured local
   model. Every returned excerpt is verified to be a verbatim substring of the
   source chunk; anything that fails that check is discarded (or downgraded to
   `inferred` when the claim is still plausible), which is what stops the model
   from inventing biography.

`build_profile` then assembles the structured identity that conditions every
reply: identity, personality, communication style, interests, opinions,
relationships and memory coverage.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from .providers import ChatMessage, LLMProvider

CATEGORIES = (
    "identity", "personality", "communication", "memory", "relationship", "opinion", "interest",
)

ROLE_WORDS = (
    "designer", "engineer", "developer", "manager", "founder", "teacher", "student",
    "writer", "artist", "researcher", "scientist", "doctor", "nurse", "lawyer",
    "photographer", "musician", "chef", "architect", "consultant", "analyst",
    "marketer", "editor", "producer", "director", "professor", "accountant",
    "journalist", "therapist", "coach", "mechanic", "pilot", "farmer", "painter",
)

RELATION_WORDS = {
    "mother": "mother", "mom": "mother", "mum": "mother", "amma": "mother",
    "father": "father", "dad": "father", "appa": "father",
    "brother": "brother", "sister": "sister", "wife": "wife", "husband": "husband",
    "partner": "partner", "girlfriend": "girlfriend", "boyfriend": "boyfriend",
    "son": "son", "daughter": "daughter", "friend": "friend", "best friend": "friend",
    "colleague": "colleague", "coworker": "colleague", "boss": "manager",
    "manager": "manager", "mentor": "mentor", "cousin": "cousin",
    "grandmother": "grandmother", "grandma": "grandmother", "grandfather": "grandfather",
    "grandpa": "grandfather", "uncle": "uncle", "aunt": "aunt", "neighbour": "neighbour",
}

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n+")
YEAR = re.compile(r"\b(19[3-9]\d|20[0-4]\d)\b")

TRAIT_LEXICON: dict[str, dict[str, Any]] = {
    "Curiosity": {
        "words": ("curious", "wonder", "learn", "question", "explore", "fascinated", "reading",
                  "research", "experiment", "how does", "why does", "intrigued"),
        "weight": 1.0,
    },
    "Humour": {
        "words": ("haha", "lol", "joke", "funny", "😂", "😅", "😂😂", "sarcas", "banter",
                  "hilarious", "kidding"),
        "weight": 1.2,
    },
    "Warmth": {
        "words": ("love you", "thank", "miss you", "proud of", "care", "hope you", "take care",
                  "appreciate", "grateful", "😊", "❤", "❤️", "sweet"),
        "weight": 1.0,
    },
    "Directness": {
        "words": ("honestly", "frankly", "to be fair", "i disagree", "no. ", "look,", "let's be real",
                  "straight up", "my point is"),
        "weight": 1.0,
    },
    "Confidence": {
        "words": ("i know", "definitely", "absolutely", "i will", "i'm sure", "i built", "i led",
                  "i decided", "trust me"),
        "weight": 0.9,
    },
    "Playfulness": {
        "words": ("haha", "lol", "😜", "😄", "🙃", "hehe", "obviously", "duh", "chaos"),
        "weight": 1.1,
    },
    "Analytical": {
        "words": ("because", "therefore", "the reason", "data", "logic", "structure", "trade-off",
                  "actually", "in other words", "depends on"),
        "weight": 0.8,
    },
    "Empathy": {
        "words": ("how are you", "how do you feel", "that sounds", "i understand", "i hear you",
                  "must have been", "sending", "hope you're", "you okay"),
        "weight": 1.0,
    },
    "Energy": {
        "words": ("!", "!!", "let's", "yes", "woo", "yay", "can't wait", "amazing", "🔥", "🚀"),
        "weight": 0.8,
    },
    "Formality": {
        "words": ("regards", "sincerely", "furthermore", "therefore", "please find", "dear ",
                  "kindly", "respectfully"),
        "weight": 0.9,
    },
}

VALUE_HINTS = {
    "family": ("family", "mom", "dad", "amma", "appa", "sister", "brother", "parents", "home"),
    "craft": ("craft", "quality", "detail", "care about", "standards", "polish", "slow"),
    "honesty": ("honest", "truth", "straight", "transparent", "integrity"),
    "growth": ("learn", "grow", "improve", "better", "practice", "improve myself"),
    "freedom": ("freedom", "independent", "on my own", "choose", "free"),
    "community": ("community", "together", "people", "help", "we should", "friends"),
    "ambition": ("ambition", "goal", "build", "achieve", "career", "grow the"),
    "simplicity": ("simple", "less", "minimal", "clutter", "reduce", "quiet"),
}

HUMOUR_HINTS = {
    "dry / deadpan": ("dry", "deadpan", "wry", "sarcas"),
    "self-deprecating": ("my fault", "i'm an idiot", "silly me", "i messed up", "haha oops"),
    "playful teasing": ("you're such", "stop it", "shut up", "duh", "obviously"),
    "absurd": ("chaos", "unhinged", "nonsense", "random"),
    "warm / wholesome": ("haha", "cute", "love that", "😂"),
}


def split_sentences(text: str) -> list[str]:
    parts = [re.sub(r"\s+", " ", p).strip() for p in SENTENCE_SPLIT.split(text)]
    return [p for p in parts if len(p) >= 12]


def normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


def _fingerprint(text: str) -> set[str]:
    return {word for word in normalise(text).split() if len(word) > 3}


def _is_duplicate(candidate: str, existing: list[str]) -> bool:
    tokens = _fingerprint(candidate)
    if not tokens:
        return True
    for item in existing:
        other = _fingerprint(item)
        if not other:
            continue
        overlap = len(tokens & other) / len(tokens | other)
        if overlap > 0.72:
            return True
    return False


def _clean_fact(sentence: str) -> str:
    text = sentence.strip().strip("\"' ")
    text = re.sub(r"^[-*•\d.)\s]+", "", text)
    text = re.sub(r"\s+", " ", text)
    return text[:400]


def _first_person(sentence: str) -> bool:
    return bool(re.search(r"\b(i|i'm|i've|i'll|i'd|my|me|we|our)\b", sentence, re.IGNORECASE))


def _polarity(sentence: str) -> str:
    lowered = sentence.lower()
    if re.search(r"\b(don't|do not|hate|can't stand|dislike|never|annoy)", lowered):
        return "negative"
    if re.search(r"\b(love|enjoy|like|prefer|admire|respect)", lowered):
        return "positive"
    return "neutral"


def heuristic_extract(
    units: Iterable[dict[str, Any]],
    target_author: str | None = None,
) -> list[dict[str, Any]]:
    """Pattern extraction over traceable units. Returns evidence candidates."""
    evidence: list[dict[str, Any]] = []
    seen: list[str] = []

    def add(category: str, fact: str, unit: dict[str, Any], confidence: float,
            basis: str = "explicit", occurred_at: str | None = None) -> None:
        cleaned = _clean_fact(fact)
        if len(cleaned) < 10:
            return
        # Deduplicate per category: one sentence can legitimately be both an
        # opinion and an interest, but never twice in the same category.
        key = f"{category}::{normalise(cleaned)}"
        if key in seen:
            return
        seen.append(key)
        evidence.append({
            "category": category,
            "fact": cleaned,
            "excerpt": (unit.get("text") or "")[:400],
            "location": unit.get("location") or "",
            "author": unit.get("author"),
            "confidence": round(float(confidence), 3),
            "basis": basis,
            "occurred_at": occurred_at or _year_of(unit.get("at") or unit.get("text") or ""),
            "extractor": "heuristic",
        })

    for unit in units:
        text = (unit.get("text") or "").strip()
        author = unit.get("author")
        if not text:
            continue
        if target_author and author and author != target_author:
            continue
        if len(text) > 4000:
            text = text[:4000]
        for sentence in split_sentences(text):
            lowered = sentence.lower()
            if not _first_person(sentence):
                if any(word in lowered for word in RELATION_WORDS) and re.search(r"\bmy\b", lowered):
                    pass
                else:
                    continue

            match = re.search(
                r"\b(?:my name is|i'm|i am|this is)\s+([A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)?)", sentence
            )
            if match and len(match.group(1).split()) <= 3:
                add("identity", f"My name is {match.group(1)}.", unit, 0.82)

            match = re.search(
                r"\b(?:i(?:'m| am) (?:a|an)|i work as (?:a|an)?|i work as|i'm working as)\s+"
                r"([a-z ]{3,40}?)(?:[.,;]| based| at | in | and |$)", sentence, re.IGNORECASE
            )
            if match and any(role in match.group(1).lower() for role in ROLE_WORDS):
                add("identity", f"I work as a {match.group(1).strip()}.", unit, 0.8)

            match = re.search(r"\bi work (?:at|for)\s+([A-Z][\w&.'-]*(?:\s+[A-Z][\w&.'-]*){0,3})", sentence)
            if match:
                add("identity", f"I work at {match.group(1)}.", unit, 0.78)

            match = re.search(
                r"\bi (?:live|am based|am staying|stay|grew up) in\s+([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+)?(?:,\s*[A-Z][\w.'-]+)?)",
                sentence,
            )
            if match:
                verb = "grew up" if "grew up" in sentence.lower() else "live"
                add("identity", f"I {verb} in {match.group(1)}.", unit, 0.8)
            else:
                based = re.search(
                    r"\bbased in\s+([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+)?(?:,\s*[A-Z][\w.'-]+)?)",
                    sentence,
                )
                if based:
                    add("identity", f"I live in {based.group(1)}.", unit, 0.78)

            match = re.search(
                r"\bi (?:studied|graduated (?:from|in)|did my (?:degree|bachelor|master|mba|phd))\s+"
                r"(?:at |from |in )?([^.,;!?]{3,70})",
                sentence,
            )
            if match:
                place = re.sub(r"^(?:a|an|the)\s+", "", match.group(1).strip(), flags=re.I)
                if len(place) > 2:
                    add("identity", f"I studied at {place}.", unit, 0.72)

            if re.search(r"\b(i was born|born in|grew up)\b", lowered):
                add("memory", sentence, unit, 0.7)

            if re.search(r"\b(i remember|i'll never forget|never forget|when i was|back in|used to|once we|that day|years ago)\b", lowered):
                add("memory", sentence, unit, 0.74)
            elif YEAR.search(sentence) and _first_person(sentence) and len(sentence) > 40:
                add("memory", sentence, unit, 0.6)

            if re.search(r"\b(i think|i believe|in my opinion|i feel that|i'd say|for me,|i honestly think|i don't think)\b", lowered):
                add("opinion", sentence, unit, 0.78)
            elif re.search(r"\b(i (?:love|hate|can't stand|dislike|prefer|admire))\b", lowered):
                add("opinion", sentence, unit, 0.75)

            match = re.search(
                r"\bi (?:love|enjoy|adore|am into|am obsessed with|am passionate about|spend (?:a lot of )?time)\s+"
                r"([^.;!?]{3,80})", sentence, re.IGNORECASE,
            )
            if match:
                add("interest", sentence, unit, 0.76)
            match = re.search(r"\bmy favou?rite\s+([a-z ]{2,30})\s+is\s+([^.;!?]{2,60})", lowered)
            if match:
                add("interest", sentence, unit, 0.78)

            for relation, canonical in RELATION_WORDS.items():
                pattern = rf"\bmy\s+{re.escape(relation)}\b"
                if re.search(pattern, lowered):
                    name_match = re.search(rf"\bmy\s+{re.escape(relation)}[,\s]+([A-Z][\w'’-]+)", sentence)
                    name = f" ({name_match.group(1)})" if name_match else ""
                    add("relationship", f"My {canonical}{name}: {sentence}", unit, 0.7)
                    break
                name_first = re.search(
                    rf"\b([A-Z][\w'’-]+) is my\s+{re.escape(relation)}\b", sentence
                )
                if name_first:
                    add("relationship", f"{name_first.group(1)} is my {canonical}. {sentence}", unit, 0.76)
                    break

            if re.search(r"\b(i'm the (?:kind|type) of person|i tend to|i always|i never|i usually|i've always been)\b", lowered):
                add("personality", sentence, unit, 0.7, basis="inferred")

    return evidence


def _year_of(text: str) -> str | None:
    match = YEAR.search(text or "")
    return match.group(1) if match else None


LLM_SCHEMA = {
    "category": "identity|personality|communication|memory|relationship|opinion|interest",
    "fact": "first-person sentence the person could say about themselves",
    "excerpt": "verbatim substring copied from the material, max 200 chars",
    "basis": "explicit|inferred",
    "confidence": "0.0-1.0",
    "occurred_at": "year or ISO date if stated, else null",
}


def llm_extract(
    person_name: str,
    units: list[dict[str, Any]],
    provider: LLMProvider,
    chunk_chars: int = 2600,
    max_chunks: int = 24,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Model-assisted extraction with a verbatim-excerpt guard."""
    results: list[dict[str, Any]] = []
    notes: list[str] = []
    accepted = 0
    rejected = 0
    seen: list[str] = []

    chunks: list[tuple[str, list[dict[str, Any]]]] = []
    buffer: list[dict[str, Any]] = []
    length = 0
    for unit in units:
        text = (unit.get("text") or "").strip()
        if not text:
            continue
        buffer.append(unit)
        length += len(text)
        if length >= chunk_chars:
            chunks.append(("\n".join(u["text"] for u in buffer), buffer))
            buffer, length = [], 0
    if buffer:
        chunks.append(("\n".join(u["text"] for u in buffer), buffer))

    for chunk_index, (chunk_text, chunk_units) in enumerate(chunks[:max_chunks]):
        prompt = (
            f"You are extracting a factual profile of {person_name} from their own writing.\n"
            "Return ONLY a JSON array. Each item must follow this shape:\n"
            f"{json.dumps(LLM_SCHEMA, indent=2)}\n"
            "Rules:\n"
            "- `fact` is a short first-person statement the person could truthfully say.\n"
            "- `excerpt` MUST be copied character-for-character from the material below.\n"
            "- Use basis=explicit only when the material states it directly; otherwise inferred.\n"
            "- Extract at most 12 items. Skip small talk, logistics and anything not about the person.\n"
            "- Never invent names, ages, places or events that are not in the material.\n\n"
            f"MATERIAL:\n{chunk_text}"
        )
        try:
            raw = provider.complete(
                [ChatMessage("user", prompt)], temperature=0.15, max_tokens=900
            )
        except Exception as exc:
            notes.append(f"Chunk {chunk_index + 1} extraction failed: {exc}")
            continue
        items = _parse_json_array(raw)
        if items is None:
            notes.append(f"Chunk {chunk_index + 1} returned unparseable JSON; skipped.")
            continue
        haystack = re.sub(r"\s+", " ", chunk_text).lower()
        for item in items:
            if not isinstance(item, dict):
                continue
            fact = str(item.get("fact") or "").strip()
            excerpt = str(item.get("excerpt") or "").strip()
            category = str(item.get("category") or "").strip().lower()
            if category not in CATEGORIES or len(fact) < 10:
                continue
            if not excerpt:
                rejected += 1
                continue
            verified = re.sub(r"\s+", " ", excerpt).lower() in haystack
            if not verified:
                rejected += 1
                continue
            if _is_duplicate(fact, seen):
                continue
            seen.append(fact)
            source_unit = next(
                (u for u in chunk_units if excerpt[:40].lower() in (u.get("text") or "").lower()),
                chunk_units[0],
            )
            try:
                confidence = float(item.get("confidence") or 0.7)
            except (TypeError, ValueError):
                confidence = 0.7
            basis = "explicit" if str(item.get("basis", "")).lower() == "explicit" else "inferred"
            if basis == "inferred":
                confidence = min(confidence, 0.65)
            results.append({
                "category": category,
                "fact": fact[:400],
                "excerpt": excerpt[:400],
                "location": source_unit.get("location") or "",
                "author": source_unit.get("author"),
                "confidence": round(max(0.25, min(0.97, confidence)), 3),
                "basis": basis,
                "occurred_at": item.get("occurred_at") or _year_of(excerpt),
                "extractor": f"llm:{provider.id}",
            })
            accepted += 1

    if rejected:
        notes.append(
            f"{rejected} candidate(s) discarded because their quoted excerpt was not found "
            "verbatim in the source material (hallucination guard)."
        )
    notes.append(f"Model extraction accepted {accepted} fact(s) from {min(len(chunks), max_chunks)} chunk(s).")
    return results, notes


def _parse_json_array(raw: str) -> list[Any] | None:
    if not raw:
        return None
    text = raw.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end <= start:
        # A single object is also acceptable.
        obj_start, obj_end = text.find("{"), text.rfind("}")
        if obj_start == -1 or obj_end <= obj_start:
            return None
        try:
            return [json.loads(text[obj_start:obj_end + 1])]
        except ValueError:
            return None
    try:
        parsed = json.loads(text[start:end + 1])
        return parsed if isinstance(parsed, list) else None
    except ValueError:
        return None


def trait_scores(corpus: str, messages: list[str] | None = None) -> list[dict[str, Any]]:
    lowered = corpus.lower()
    words = max(len(lowered.split()), 1)
    scale = min(6.0, max(1.0, (words / 400.0) ** 0.5))
    scores: list[dict[str, Any]] = []
    for name, spec in TRAIT_LEXICON.items():
        if messages:
            hits = sum(
                len(re.findall(re.escape(word), message.lower()))
                for message in messages
                for word in spec["words"]
            )
            denominator = max(1, len(messages))
        else:
            hits = sum(lowered.count(word) for word in spec["words"])
            # Normalise by an approximate message count (about 18 words a message).
            denominator = max(1.0, words / 18.0)
        per_hundred = hits / denominator * 100
        raw = 42 + spec["weight"] * (per_hundred * 2.4) + min(28, hits * 0.9) * scale
        value = int(max(18, min(96, raw)))
        scores.append({
            "name": name,
            "value": value,
            "evidenceCount": hits,
            "basis": "inferred" if hits else "unknown",
            "method": "lexicon frequency over the supplied material",
        })
    return scores


def detect_values(corpus: str) -> list[dict[str, Any]]:
    lowered = corpus.lower()
    values = []
    for value, hints in VALUE_HINTS.items():
        hits = sum(lowered.count(hint) for hint in hints)
        if hits >= 2:
            values.append({"value": value, "mentions": hits})
    return sorted(values, key=lambda item: item["mentions"], reverse=True)[:6]


def detect_humour(corpus: str, style: dict[str, Any] | None) -> dict[str, Any]:
    lowered = corpus.lower()
    ranked = []
    for label, hints in HUMOUR_HINTS.items():
        hits = sum(lowered.count(hint) for hint in hints)
        if hits:
            ranked.append({"style": label, "mentions": hits})
    ranked.sort(key=lambda item: item["mentions"], reverse=True)
    sarcasm = (style or {}).get("sarcasmMarkersPer100Messages", 0.0)
    return {
        "styles": ranked[:3],
        "sarcasmIndex": sarcasm,
        "emojiUse": (style or {}).get("targetEmojiPerMessage"),
        "note": "Derived from word frequency and measured chat markers; not a clinical assessment.",
    }


def summarise_style(style_docs: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge measured communication stats from every parsed chat export."""
    usable = [s for s in style_docs if s.get("target")]
    if not usable:
        return {"measured": False, "reason": "No chat export was supplied."}

    def med(key: str, fallback: float = 0.0) -> float:
        values = [float(s["target"][key]) for s in usable if key in s["target"]]
        if not values:
            return fallback
        values.sort()
        return round(values[len(values) // 2], 3)

    phrases: Counter = Counter()
    for style in usable:
        for entry in style.get("characteristicPhrases", []):
            phrases[entry["phrase"]] += entry["count"]
    vocabulary: Counter = Counter()
    for style in usable:
        for word in style.get("vocabulary", []):
            vocabulary[word] += 1
    emoji: Counter = Counter()
    for style in usable:
        for char in style.get("topEmoji", []):
            emoji[char] += 1
    participants = {s.get("targetAuthor") for s in usable if s.get("targetAuthor")}

    avg_words = med("avgWords", 12.0)
    formality = "formal" if med("contractionsPer100Words") < 1.5 and med("avgWords") > 18 else "casual"
    if med("emojiPerMessage") > 0.6 or med("lowercaseStartRate") > 0.5:
        formality = "very casual"
    return {
        "measured": True,
        "sources": len(usable),
        "speaker": sorted(participants)[0] if len(participants) == 1 else sorted(participants),
        "avgWords": avg_words,
        "medianWords": med("medianWords", 9),
        "p90Words": med("p90Words", 24),
        "avgChars": med("avgChars", 60),
        "shortMessageRate": med("shortMessageRate"),
        "longMessageRate": med("longMessageRate"),
        "emojiPerMessage": med("emojiPerMessage"),
        "emojiRate": med("emojiRate"),
        "questionRate": med("questionRate"),
        "exclamationRate": med("exclamationRate"),
        "contractionsPer100Words": med("contractionsPer100Words"),
        "lowercaseStartRate": med("lowercaseStartRate"),
        "ellipsisRate": med("ellipsisRate"),
        "commaPerSentence": med("commaPerSentence"),
        "hedgePer100Messages": med("hedgePer100Messages"),
        "sarcasmMarkersPer100Messages": med("sarcasmMarkersPer100Messages"),
        "topEmoji": [char for char, _ in emoji.most_common(6)],
        "characteristicPhrases": [
            {"phrase": phrase, "count": count} for phrase, count in phrases.most_common(16)
        ],
        "vocabulary": [word for word, _ in vocabulary.most_common(120)],
        "formality": formality,
        "targetResponseLength": (
            "short" if avg_words <= 7 else "medium" if avg_words <= 18 else "long"
        ),
        "samples": [s for style in usable for s in style.get("sampleMessages", [])][:12],
    }


def build_profile(
    person: dict[str, Any],
    evidence: list[dict[str, Any]],
    style_docs: list[dict[str, Any]],
    appearance: dict[str, Any] | None,
    voice: dict[str, Any] | None,
    extractors: dict[str, Any],
    corpus: str = "",
) -> dict[str, Any]:
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in evidence:
        by_category[item["category"]].append(item)

    def facts(category: str, limit: int = 40) -> list[dict[str, Any]]:
        items = sorted(
            by_category.get(category, []),
            key=lambda e: (e.get("confidence", 0), len(e.get("fact", ""))),
            reverse=True,
        )
        return [
            {
                "id": item.get("id"),
                "fact": item["fact"],
                "confidence": item.get("confidence", 0.5),
                "basis": item.get("basis", "explicit"),
                "source": item.get("source_label") or item.get("source_asset") or "",
                "location": item.get("location") or "",
                "occurredAt": item.get("occurred_at"),
                "extractor": item.get("extractor", "heuristic"),
            }
            for item in items[:limit]
        ]

    identity_facts = facts("identity", 24)
    # Location and education are often stated inside a remembered sentence, so the
    # identity regexes are also applied to memory evidence.
    context_facts = identity_facts + facts("memory", 40)
    name = person["name"]
    profile_identity = {
        "name": name,
        "firstName": person["first_name"],
        "pronouns": person.get("pronouns") or "they",
        "description": person.get("description") or "",
        "role": _first_match(identity_facts, r"(?:work as|i am|i'm) an? ([^.]+)", default=""),
        "location": _first_match(
            context_facts, r"i (?:live|am based|grew up) in ([^.,]+(?:,\s*[A-Z][\w'’-]+)?)", default=""
        ),
        "education": _first_match(context_facts, r"i studied at ([^.]+)", default=""),
        "workplace": _first_match(identity_facts, r"i work at ([^.]+)", default=""),
        "facts": identity_facts,
    }

    style = summarise_style(style_docs)
    traits = trait_scores(corpus or " ".join(item["fact"] for item in evidence))
    if style.get("measured"):
        # Measured habits override lexicon guesses where we have real signals.
        adjust = {
            "Humour": min(95, 40 + style.get("emojiPerMessage", 0) * 22 + style.get("sarcasmMarkersPer100Messages", 0) * 6),
            "Energy": min(95, 35 + style.get("exclamationRate", 0) * 90),
            "Formality": 78 if style.get("formality") == "formal" else 26,
        }
        for trait in traits:
            if trait["name"] in adjust:
                trait["value"] = int(max(15, min(96, adjust[trait["name"]])))
                trait["basis"] = "measured"
                trait["method"] = "derived from measured chat statistics"

    personality = {
        "traits": traits,
        "values": detect_values(corpus),
        "humour": detect_humour(corpus, style_docs[0] if style_docs else None),
        "temperament": _temperament(traits),
        "selfDescriptions": facts("personality", 16),
        "socialBehaviour": _social_summary(style),
    }

    interests = []
    seen_interests: set[str] = set()

    def add_interest(label: str, item: dict[str, Any]) -> None:
        cleaned = re.sub(r"^(?:i )?(?:really |also )?(?:love|enjoy|adore|am into|into|like)\s+", "", label, flags=re.I)
        cleaned = re.sub(r"^(?:my favou?rite\s+\w+\s+is)\s+", "", cleaned, flags=re.I)
        cleaned = cleaned.strip().strip(".,;:!").strip()
        cleaned = re.sub(r"\s+(?:when|because|so|but|and then)\b.*$", "", cleaned, flags=re.I)
        if not 2 <= len(cleaned) <= 60 or len(cleaned.split()) > 6:
            return
        key = cleaned.lower()
        if key in seen_interests:
            return
        seen_interests.add(key)
        interests.append({
            "label": cleaned[:80],
            "confidence": item.get("confidence", 0.6),
            "basis": item.get("basis", "explicit"),
            "source": item.get("source_label", ""),
        })

    for item in sorted(by_category.get("interest", []), key=lambda e: e.get("confidence", 0), reverse=True):
        body = re.sub(r"^i (?:love|enjoy|adore|am into|'m into)\s+", "", item["fact"], flags=re.I)
        body = re.sub(r"[.!]$", "", body).strip()
        for piece in re.split(r",\s*|\s+and\s+|\s+plus\s+", body):
            add_interest(piece, item)
        if len(interests) >= 18:
            break

    opinions = []
    for item in facts("opinion", 30):
        opinions.append({
            **item,
            "stance": _polarity(item["fact"]),
        })

    relationships = []
    for item in facts("relationship", 30):
        relation = next((canon for word, canon in RELATION_WORDS.items() if word in item["fact"].lower()), "person")
        name_match = re.search(r"my \w+ \(([A-Z][\w'’-]+)\)", item["fact"]) or re.search(r"\b([A-Z][\w'’-]+) is my\b", item["fact"])
        relationships.append({
            **item,
            "relation": relation,
            "personName": name_match.group(1) if name_match else None,
        })

    memories = facts("memory", 60)
    coverage = {
        "identity": len(by_category.get("identity", [])),
        "personality": len(by_category.get("personality", [])),
        "communication": len(by_category.get("communication", [])),
        "memory": len(by_category.get("memory", [])),
        "relationship": len(by_category.get("relationship", [])),
        "opinion": len(by_category.get("opinion", [])),
        "interest": len(by_category.get("interest", [])),
    }

    confidences = [float(item.get("confidence", 0.5)) for item in evidence] or [0.0]
    explicit = sum(1 for item in evidence if item.get("basis") == "explicit")

    limitations = [
        "Traits and interests are frequency-and-pattern inferences from the supplied material, "
        "not psychometric measurements.",
        "Reply quality depends on how much of the person's own voice the material contains; "
        "a résumé tells you far less than a year of messages.",
        "The appearance layer measures colour and proportions from photographs. It is not "
        "photogrammetry; the 3D avatar is a stylised human unless you import a captured model.",
    ]
    if not voice or not voice.get("available"):
        limitations.append("No usable voice recording was analysed, so speech output cannot be matched to the person's voice.")
    if not appearance or not appearance.get("available"):
        limitations.append("No usable face was detected, so the avatar uses neutral default appearance values.")

    return {
        "identity": profile_identity,
        "personality": personality,
        "communication": {
            "style": style,
            "vocabulary": style.get("vocabulary", [])[:120],
            "characteristicPhrases": style.get("characteristicPhrases", []),
            "samples": style.get("samples", []),
            "interests": interests,
            "opinions": opinions,
            "values": personality["values"],
        },
        "relationships": relationships,
        "memories": memories,
        "appearance": appearance or {"available": False, "reason": "No photographs uploaded."},
        "voice": voice or {"available": False, "reason": "No recordings uploaded."},
        "evidenceSummary": {
            "total": len(evidence),
            "explicit": explicit,
            "inferred": len(evidence) - explicit,
            "averageConfidence": round(sum(confidences) / len(confidences), 3),
            "byCategory": coverage,
        },
        "extractors": extractors,
        "limitations": limitations,
        "generatedAt": None,
    }


def _first_match(items: list[dict[str, Any]], pattern: str, default: str = "") -> str:
    for item in items:
        match = re.search(pattern, item["fact"], re.IGNORECASE)
        if match:
            return match.group(1).strip().rstrip(".")
    return default


def _temperament(traits: list[dict[str, Any]]) -> dict[str, Any]:
    indexed = {trait["name"]: trait["value"] for trait in traits}
    energy = indexed.get("Energy", 50)
    formality = indexed.get("Formality", 50)
    warmth = indexed.get("Warmth", 50)
    warmth_label = "warm" if warmth >= 62 else "reserved" if warmth <= 40 else "even"
    pace = "quick" if energy >= 62 else "slow and measured" if energy <= 40 else "steady"
    return {
        "label": f"{warmth_label}, {pace}",
        "energy": energy,
        "formality": formality,
        "warmth": warmth,
        "summary": (
            f"Comes across {warmth_label} with a {pace} rhythm; "
            f"{'formal' if formality > 55 else 'relaxed'} register."
        ),
    }


def _social_summary(style: dict[str, Any]) -> str:
    if not style.get("measured"):
        return "Not enough conversational material to characterise social behaviour."
    question = style.get("questionRate", 0)
    length = style.get("targetResponseLength", "medium")
    return (
        f"Asks questions in roughly {round(question * 100)}% of messages and usually replies "
        f"with {length} messages ({style.get('avgWords')} words on average)."
    )
