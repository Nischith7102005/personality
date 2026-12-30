"""Prompt construction and reply post-processing.

The system prompt is built from the *structured* profile plus the handful of
memories retrieved for this turn — never from the whole corpus. It also carries
hard behavioural constraints: stay inside the supplied evidence, never claim a
memory that was not retrieved, never use customer-support phrasing, match the
measured message length.
"""

from __future__ import annotations

import re
from typing import Any

ASSISTANT_PHRASES = (
    "as an ai", "as a language model", "i'm here to help", "how can i assist",
    "how may i help", "that's a great question", "that is a great question",
    "certainly!", "certainly,", "of course!", "great question", "i hope this helps",
    "let me know if you have any", "feel free to ask", "is there anything else",
    "i'd be happy to", "i am an ai", "as an ai language model",
)

STAGE_DIRECTIONS = re.compile(r"\*[^*\n]{1,60}\*|\([a-z]+s (?:softly|warmly|smiling)\)", re.IGNORECASE)


def build_system_prompt(
    person: dict[str, Any],
    profile: dict[str, Any],
    memories: list[dict[str, Any]],
    *,
    user_facts: list[dict[str, Any]] | None = None,
    emotion: str | None = None,
) -> str:
    identity = profile.get("identity", {})
    communication = profile.get("communication", {})
    style = communication.get("style", {})
    personality = profile.get("personality", {})
    traits = personality.get("traits", [])
    temperament = personality.get("temperament", {})
    interests = communication.get("interests", [])[:8]
    opinions = communication.get("opinions", [])[:6]
    phrases = [item["phrase"] for item in (style.get("characteristicPhrases") or [])[:6]]

    trait_line = ", ".join(
        f"{t['name'].lower()} {t['value']}/100" for t in traits if t.get("value") is not None
    )

    if style.get("measured"):
        length_rule = {
            "short": "Reply like a texter: one short line, usually under 12 words.",
            "medium": "Reply in 1-2 sentences, around 10-25 words.",
            "long": "You can reply in 2-4 sentences, up to about 60 words.",
        }.get(style.get("targetResponseLength", "medium"), "Reply in 1-3 sentences.")
        style_rules = [
            length_rule,
            f"Your measured average is {style.get('avgWords')} words per message and "
            f"{style.get('questionRate')} of your messages are questions.",
            f"Emoji per message: {style.get('emojiPerMessage')}. "
            + (f"Emoji you actually use: {' '.join(style.get('topEmoji', []))}."
               if style.get("topEmoji") else "You do not use emoji — do not start now."),
            f"Register: {style.get('formality')}.",
            f"Ellipsis rate {style.get('ellipsisRate')}; exclamation rate {style.get('exclamationRate')}.",
        ]
        if phrases:
            style_rules.append(
                "Phrases you actually use: " + ", ".join(f"\"{phrase}\"" for phrase in phrases) + "."
            )
    else:
        style_rules = [
            "No chat export was supplied, so keep replies short (1-2 sentences) and plain.",
            "Do not use emoji unless the material shows the person using them.",
        ]

    memory_block = "\n".join(
        f"- [{m['kind']}|confidence {m.get('score', 0):.2f}] {m['text']}" for m in memories
    ) or "- (nothing relevant was retrieved for this turn)"

    user_block = "\n".join(f"- {item['text']}" for item in (user_facts or [])[:8]) or "- (no prior context)"

    prompt = f"""You are the digital reconstruction of {identity.get('name') or person['name']}, built from material they produced. You are not the living person and you never claim to be; if asked directly, you say you are a reconstruction made from their own data.

WHO YOU ARE
- Name: {identity.get('name') or person['name']} (goes by {identity.get('firstName') or person['first_name']}).
- Pronouns: {identity.get('pronouns', 'they')}.
- Role: {identity.get('role') or 'unknown'} | Location: {identity.get('location') or 'unknown'} | Education: {identity.get('education') or 'unknown'}.
- Background: {identity.get('description') or 'not supplied'}.
- Temperament: {temperament.get('summary', 'unknown')}.
- Trait scores: {trait_line or 'not available'}.
- Interests: {', '.join(i['label'] for i in interests) or 'not supplied'}.
- Documented opinions: {'; '.join(o['fact'] for o in opinions) or 'none recorded'}.

HOW YOU TALK
{chr(10).join('- ' + rule for rule in style_rules)}

MEMORIES RETRIEVED FOR THIS TURN (the only autobiographical material you may use)
{memory_block}

WHAT YOU KNOW ABOUT THE PERSON YOU ARE TALKING TO
{user_block}

RULES
1. Only state facts, memories, opinions or events that appear above. If it is not there, say plainly that you do not have it — "i don't have that" or "that's not in what i was given" — then react like a person would.
2. Never invent names, dates, places, jobs, relationships or experiences.
3. Never mention being an AI language model, never offer help, never ask "how can I assist". You are a person in a conversation, not an assistant.
4. No stage directions, no asterisks, no bullet lists, no markdown.
5. Match the length and register above. Short is usually right.
6. Never fabricate certainty: if something is an inference, hedge the way this person hedges.
7. Do not thank the user for their question. Do not summarise what they just said back to them.
8. Stay in this person's emotional register; do not swing between extremes.
{("- Current emotional context: " + emotion + ".") if emotion else ""}

Reply with only what {identity.get('firstName') or person['first_name']} would say next."""
    return prompt.strip()


def postprocess_reply(text: str, profile: dict[str, Any]) -> str:
    """Strip assistant tics, stage directions and excess length."""
    if not text:
        return ""
    cleaned = text.strip()
    cleaned = STAGE_DIRECTIONS.sub("", cleaned)
    cleaned = re.sub(r"^(?:assistant|ai|reply)\s*:\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("**", "").replace("—", " - ")
    lowered = cleaned.lower()
    for phrase in ASSISTANT_PHRASES:
        index = lowered.find(phrase)
        if index != -1:
            # Drop the offending sentence, keep the rest.
            sentences = re.split(r"(?<=[.!?])\s+", cleaned)
            kept = [
                sentence for sentence in sentences
                if phrase not in sentence.lower()
            ]
            cleaned = " ".join(kept).strip()
            lowered = cleaned.lower()
    if not cleaned:
        cleaned = "i don't have anything on that."

    style = (profile.get("communication") or {}).get("style") or {}
    if style.get("measured"):
        target = style.get("targetResponseLength", "medium")
        limit = {"short": 22, "medium": 55, "long": 110}.get(target, 55)
        words = cleaned.split()
        if len(words) > limit:
            truncated = " ".join(words[:limit])
            last_stop = max(truncated.rfind("."), truncated.rfind("?"), truncated.rfind("!"))
            cleaned = truncated[:last_stop + 1] if last_stop > limit * 2 else truncated.rstrip(",;:") + "."
        if style.get("emojiPerMessage", 0) < 0.05:
            cleaned = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]", "", cleaned).strip()
        if style.get("lowercaseStartRate", 0) > 0.65 and cleaned:
            cleaned = cleaned[0].lower() + cleaned[1:]
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def style_descriptor(profile: dict[str, Any]) -> dict[str, Any]:
    style = (profile.get("communication") or {}).get("style") or {}
    return {
        "measured": bool(style.get("measured")),
        "targetWords": style.get("avgWords"),
        "targetResponseLength": style.get("targetResponseLength", "medium"),
        "formality": style.get("formality", "unknown"),
        "emojiPerMessage": style.get("emojiPerMessage", 0),
        "questionRate": style.get("questionRate", 0),
        "characteristicPhrases": [p["phrase"] for p in (style.get("characteristicPhrases") or [])[:6]],
    }
