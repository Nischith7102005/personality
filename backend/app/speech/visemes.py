"""Text -> viseme timeline.

A rule-based grapheme-to-viseme mapper (the same class of mapping used by
Oculus/MetaHuman lipsync pipelines when phoneme timings are unavailable). It
produces timed mouth shapes that the 3D rig turns into jaw/lip deformation. When
real audio is playing, the client also drives jaw opening from the actual
amplitude envelope and uses this timeline to pick *which* mouth shape to hold,
so the mouth keeps moving in sync even if the audio clock drifts.
"""

from __future__ import annotations

import re
from typing import Any

# Viseme classes with a rough mouth-shape descriptor the rig understands.
VISEMES = {
    "sil": "closed",
    "PP": "lips pressed",
    "FF": "lower lip to upper teeth",
    "TH": "tongue to teeth",
    "DD": "tongue to ridge",
    "kk": "back closure",
    "CH": "rounded release",
    "SS": "narrow hiss",
    "nn": "nasal open",
    "RR": "slight round",
    "aa": "wide open",
    "E": "mid wide",
    "I": "narrow high",
    "O": "rounded mid",
    "U": "rounded small",
}

_VOWEL_MAP = {
    "a": "aa", "e": "E", "i": "I", "o": "O", "u": "U", "y": "I",
}

_DIGRAPHS = [
    ("sch", "kk"), ("tch", "CH"), ("ch", "CH"), ("sh", "CH"), ("th", "TH"),
    ("ph", "FF"), ("wh", "U"), ("ck", "kk"), ("ng", "nn"), ("qu", "kk"),
    ("oo", "U"), ("ou", "O"), ("ow", "O"), ("oi", "O"), ("oy", "O"),
    ("ai", "E"), ("ay", "E"), ("ea", "E"), ("ee", "E"), ("ie", "E"),
    ("au", "O"), ("aw", "O"), ("ei", "E"), ("ey", "E"), ("ue", "U"),
    ("ui", "U"),
]

_CONSONANT_MAP = {
    "b": "PP", "p": "PP", "m": "PP",
    "f": "FF", "v": "FF",
    "t": "DD", "d": "DD", "n": "nn", "l": "DD",
    "k": "kk", "g": "kk", "c": "kk", "q": "kk", "x": "kk",
    "s": "SS", "z": "SS", "j": "CH",
    "r": "RR", "w": "U", "h": "sil", "y": "I",
}

_PAUSE = {",": 110, ";": 130, ":": 110, ".": 260, "!": 240, "?": 250, "\n": 200, "-": 60}


def _word_visemes(word: str) -> list[str]:
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    sequence: list[str] = []
    index = 0
    while index < len(cleaned):
        matched = False
        for grapheme, viseme in _DIGRAPHS:
            if cleaned.startswith(grapheme, index):
                sequence.append(viseme)
                index += len(grapheme)
                matched = True
                break
        if matched:
            continue
        char = cleaned[index]
        if char in _VOWEL_MAP:
            sequence.append(_VOWEL_MAP[char])
        elif char in _CONSONANT_MAP:
            sequence.append(_CONSONANT_MAP[char])
        index += 1
    # Collapse runs of the same viseme (double letters etc.)
    collapsed: list[str] = []
    for viseme in sequence:
        if collapsed and collapsed[-1] == viseme:
            continue
        collapsed.append(viseme)
    return collapsed


def timeline(text: str, syllable_rate: float = 4.2, speed: float = 1.0) -> list[dict[str, Any]]:
    """Return [{t, d, v}] in milliseconds, plus a total duration."""
    if not text:
        return []
    rate = max(1.6, min(9.0, (syllable_rate or 4.2) * max(0.5, speed)))
    ms_per_unit = 1000.0 / (rate * 1.55)
    frames: list[dict[str, Any]] = []
    cursor = 0.0

    tokens = re.findall(r"[A-Za-z']+|[.,;:!?\n-]|\s+", text)
    for token in tokens:
        if token.isspace():
            gap = 34 if "\n" not in token else 160
            cursor += gap
            continue
        if token in _PAUSE:
            pause = _PAUSE[token]
            frames.append({"t": round(cursor), "d": round(pause), "v": "sil", "s": 0.0})
            cursor += pause
            continue
        visemes = _word_visemes(token)
        if not visemes:
            continue
        length = max(2, len(visemes))
        for index, viseme in enumerate(visemes):
            if viseme == "sil":
                continue
            duration = ms_per_unit * (1.35 if viseme in {"aa", "E", "O", "U", "I"} else 0.95)
            # First vowel of a word carries the stress: longer, stronger.
            strength = 1.0 if (index == 0 or viseme in {"aa", "E", "O"}) else 0.82
            if index == 0 and viseme in {"PP", "FF", "SS"}:
                duration *= 0.8
            frames.append({
                "t": round(cursor),
                "d": round(max(28, duration)),
                "v": viseme,
                "s": round(min(1.0, strength), 2),
            })
            cursor += max(28, duration)
        cursor += 22 + (8 if length < 3 else 0)  # inter-word gap

    return frames


def total_duration(frames: list[dict[str, Any]]) -> float:
    if not frames:
        return 0.0
    return max(frame["t"] + frame["d"] for frame in frames) / 1000.0


def estimate_speech_seconds(text: str, syllable_rate: float = 4.2) -> float:
    words = len(re.findall(r"[A-Za-z']+", text))
    syllables = max(words * 1.4, 1)
    return syllables / max(syllable_rate, 1.0)
