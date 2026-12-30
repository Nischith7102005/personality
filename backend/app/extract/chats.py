"""Chat-export parsing and measured communication-style statistics.

These are measurements, not guesses: message length distribution, emoji rate,
question rate, contraction usage, capitalisation habits, characteristic
phrases. They become the communication half of the personality profile and are
what keeps generated replies in the person's register instead of a chatbot's.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

WHATSAPP_PATTERNS = [
    # [12/03/2024, 9:41:02 PM] Aarav: message
    re.compile(
        r"^\[(?P<at>\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap]\.?[Mm]\.?)?)\]\s*"
        r"(?P<author>[^:]{1,60}?):\s?(?P<text>.*)$"
    ),
    # 12/03/2024, 21:41 - Aarav: message
    re.compile(
        r"^(?P<at>\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap]\.?[Mm]\.?)?)\s+-\s+"
        r"(?P<author>[^:]{1,60}?):\s?(?P<text>.*)$"
    ),
    # 03/12/24, 9:41 pm - Name: text  (iOS compact)
    re.compile(
        r"^(?P<at>\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}\s*[ap]m)\s+-\s+(?P<author>[^:]{1,60}?):\s?(?P<text>.*)$",
        re.IGNORECASE,
    ),
]

SYSTEM_MARKERS = (
    "messages and calls are end-to-end encrypted",
    "messages to this chat and calls are now secured",
    "you changed the subject",
    "created group",
    "added you",
    "changed their phone number",
    "joined using this group's invite link",
    "this message was deleted",
    "media omitted",
    "image omitted",
    "video omitted",
    "sticker omitted",
    "gif omitted",
    "document omitted",
    "audio omitted",
    "missed voice call",
    "missed video call",
    "<media omitted>",
)

EMOJI = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U0001F1E6-\U0001F1FF" "\u2600-\u27BF" "\uFE0F" "\u2764" "]+"
)
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]+")
CONTRACTION = re.compile(r"\b\w+'(?:t|s|re|ve|ll|d|m)\b", re.IGNORECASE)
HEDGE = re.compile(r"\b(?:maybe|i guess|sort of|kind of|probably|perhaps|i think)\b", re.IGNORECASE)
INTENSIFIER = re.compile(r"\b(?:really|very|super|totally|absolutely|so)\b", re.IGNORECASE)
FILLER = re.compile(r"\b(?:like|you know|honestly|anyway|basically|actually)\b", re.IGNORECASE)
SARCASTIC = re.compile(r"\b(?:obviously|sure sure|wow|great\.|sure\.|right\.|yeah right)\b", re.IGNORECASE)
QUESTION_WORDS = re.compile(r"\b(?:what|why|how|when|where|who|which|do you|did you|are you)\b", re.IGNORECASE)


def parse_whatsapp(text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line_number, line in enumerate(text.splitlines(), start=1):
        match = None
        for pattern in WHATSAPP_PATTERNS:
            match = pattern.match(line)
            if match:
                break
        if match:
            body = match.group("text").strip()
            author = match.group("author").strip()
            if any(marker in body.lower() for marker in SYSTEM_MARKERS):
                current = None
                continue
            if not author or len(author) > 60 or ":" in author:
                current = None
                continue
            current = {
                "author": author,
                "text": body,
                "at": match.group("at"),
                "location": f"line {line_number}",
            }
            messages.append(current)
        elif current is not None and line.strip():
            # Continuation of a multi-line message.
            current["text"] = f"{current['text']}\n{line.strip()}".strip()
    return messages


def normalise_messages(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalised = []
    for item in raw:
        text = (item.get("text") or "").strip()
        author = (item.get("author") or "").strip()
        if not text or not author:
            continue
        if any(marker in text.lower() for marker in SYSTEM_MARKERS) and len(text) < 80:
            continue
        normalised.append({
            "author": author,
            "text": text,
            "at": item.get("at"),
            "location": item.get("location", ""),
        })
    return normalised


def _word_count(text: str) -> int:
    return len(WORD.findall(text))


def _strip_emoji(text: str) -> str:
    return EMOJI.sub("", text)


def style_stats(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Measured style of the target speaker versus everyone else in the export."""
    if not messages:
        return {}
    by_author: dict[str, list[str]] = {}
    for message in messages:
        by_author.setdefault(message["author"], []).append(message["text"])
    counts = {author: len(texts) for author, texts in by_author.items()}
    target = max(counts, key=counts.get)
    others = [text for author, texts in by_author.items() if author != target for text in texts]
    target_messages = by_author[target]

    def metrics(corpus: list[str]) -> dict[str, float]:
        if not corpus:
            return {}
        lengths = [_word_count(t) for t in corpus]
        chars = [len(t) for t in corpus]
        emoji_total = sum(len(EMOJI.findall(t)) for t in corpus)
        questions = sum(1 for t in corpus if t.rstrip().endswith("?"))
        exclaims = sum(1 for t in corpus if "!" in t)
        contractions = sum(len(CONTRACTION.findall(t)) for t in corpus)
        words = sum(lengths) or 1
        lowercase_starts = sum(1 for t in corpus if t[:1].islower())
        ellipsis = sum(1 for t in corpus if "..." in t or "…" in t)
        allcaps = sum(1 for t in corpus if len(t) > 3 and t.isupper())
        with_question_word = sum(1 for t in corpus if QUESTION_WORDS.search(t))
        return {
            "messages": float(len(corpus)),
            "avgWords": round(sum(lengths) / len(corpus), 2),
            "medianWords": float(sorted(lengths)[len(lengths) // 2]),
            "p90Words": float(sorted(lengths)[max(0, int(len(lengths) * 0.9) - 1)]),
            "avgChars": round(sum(chars) / len(corpus), 2),
            "shortMessageRate": round(sum(1 for n in lengths if n <= 4) / len(corpus), 3),
            "longMessageRate": round(sum(1 for n in lengths if n >= 25) / len(corpus), 3),
            "emojiPerMessage": round(emoji_total / len(corpus), 3),
            "emojiRate": round(sum(1 for t in corpus if EMOJI.search(t)) / len(corpus), 3),
            "questionRate": round(questions / len(corpus), 3),
            "questionWordRate": round(with_question_word / len(corpus), 3),
            "exclamationRate": round(exclaims / len(corpus), 3),
            "contractionsPer100Words": round(contractions / words * 100, 2),
            "lowercaseStartRate": round(lowercase_starts / len(corpus), 3),
            "ellipsisRate": round(ellipsis / len(corpus), 3),
            "allCapsRate": round(allcaps / len(corpus), 3),
        }

    target_metrics = metrics(target_messages)
    other_metrics = metrics(others) if others else {}

    # Characteristic phrases: repeated 2-4 grams unique to the target speaker.
    def grams(corpus: list[str], low: int, high: int) -> Counter:
        counter: Counter = Counter()
        for text in corpus:
            tokens = WORD.findall(_strip_emoji(text).lower())
            for size in range(low, high + 1):
                for index in range(len(tokens) - size + 1):
                    counter[" ".join(tokens[index:index + size])] += 1
        return counter

    target_grams = grams(target_messages, 2, 4)
    other_grams = grams(others, 2, 4) if others else Counter()
    distinctive = [
        (phrase, count)
        for phrase, count in target_grams.most_common(400)
        if count >= 2 and other_grams.get(phrase, 0) == 0
    ][:14]

    all_words = Counter(
        word.lower()
        for text in target_messages
        for word in WORD.findall(_strip_emoji(text))
        if len(word) > 2
    )
    stop = {
        "the", "and", "you", "that", "this", "with", "have", "for", "but", "not",
        "are", "was", "just", "what", "your", "from", "they", "will", "would",
        "there", "been", "about", "when", "them", "than", "into", "could", "then",
    }
    vocabulary = [word for word, _ in all_words.most_common(240) if word not in stop]

    hedge_hits = sum(len(HEDGE.findall(t)) for t in target_messages)
    intensifier_hits = sum(len(INTENSIFIER.findall(t)) for t in target_messages)
    filler_hits = sum(len(FILLER.findall(t)) for t in target_messages)
    sarcastic_hits = sum(len(SARCASTIC.findall(t)) for t in target_messages)
    sentence_like = sum(1 for t in target_messages if re.search(r"[.!?]", t)) or 1
    commas = sum(t.count(",") for t in target_messages)
    emoji_counter = Counter(
        char
        for text in target_messages
        for char in EMOJI.findall(_strip_emoji(text)) if char.strip()
    )
    top_punctuation = Counter(
        char for text in target_messages for char in text if char in "!?.-…"
    )

    return {
        "targetAuthor": target,
        "participants": sorted(counts, key=counts.get, reverse=True),
        "participantCounts": counts,
        "target": target_metrics,
        "others": other_metrics,
        "characteristicPhrases": [
            {"phrase": phrase, "count": count} for phrase, count in distinctive
        ],
        "vocabulary": vocabulary[:160],
        "hedgePer100Messages": round(hedge_hits / len(target_messages) * 100, 2),
        "intensifierPer100Messages": round(intensifier_hits / len(target_messages) * 100, 2),
        "fillerPer100Messages": round(filler_hits / len(target_messages) * 100, 2),
        "sarcasmMarkersPer100Messages": round(sarcastic_hits / len(target_messages) * 100, 2),
        "commaPerSentence": round(commas / sentence_like, 2),
        "topEmoji": [char for char, _ in emoji_counter.most_common(8)],
        "punctuationHabits": {char: count for char, count in top_punctuation.items()},
        "sampleMessages": target_messages[:12],
        "totalMessages": len(messages),
        "measured": True,
    }


def messages_to_units(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chat messages become traceable text units for fact extraction."""
    units = []
    for message in messages:
        text = message["text"].strip()
        if len(text) < 2:
            continue
        units.append({
            "text": text,
            "author": message["author"],
            "at": message.get("at"),
            "location": message.get("location", ""),
        })
    return units


def normalise_unicode(text: str) -> str:
    return unicodedata.normalize("NFKC", text)
