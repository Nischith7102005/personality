"""Reply generation.

Two modes, reported honestly in every response:

* `llm`      - the configured local/cloud model, conditioned on the structured
               profile and the memories retrieved for this turn.
* `grounded` - no model is reachable, so the reply is composed deterministically
               from retrieved evidence and the person's measured speech habits.
               It is retrieval and style matching, not generation; the UI labels
               it "grounded" so nobody mistakes it for a language model.

Both modes share the same retrieval, the same provenance list and the same
honesty rules: an unsupported memory is never asserted.
"""

from __future__ import annotations

import hashlib
import re
import time
from typing import Any, Iterator

from .. import db
from . import memory, prompt
from .providers import ChatMessage, LLMProvider

MEMORY_CLAIM_THRESHOLD = 0.33
WEAK_GROUNDING = 0.2

GREETING = re.compile(r"^\s*(hi|hey|hello|yo|sup|good (?:morning|afternoon|evening)|namaste|hola)\b", re.I)
IDENTITY = re.compile(r"\b(who are you|tell me about (?:yourself|you)|introduce yourself|what are you)\b", re.I)
REALITY = re.compile(r"\b(are you (?:real|the real|actually|alive|human)|is this (?:ai|a bot|real)|are you an ai|is this actually)\b", re.I)
WORK = re.compile(r"\b(what do you do|your job|your work|what's your job|where do you work|what are you working on)\b", re.I)
INTERESTS = re.compile(r"\b(what are you into|your (?:hobbies|interests|passions)|what do you like|favourite|favorite|what do you enjoy)\b", re.I)
OPINION = re.compile(r"\b(what do you think|your (?:opinion|view|take)|do you (?:like|believe|reckon)|would you say)\b", re.I)
FEELING = re.compile(r"\b(how are you|how's it going|how do you feel|you okay|how have you been)\b", re.I)
RECALL = re.compile(r"\b(remember|did you (?:say|tell|mention)|what did you say|you told me|we talked about|last time)\b", re.I)
THANKS = re.compile(r"\b(thanks|thank you|appreciate it|cheers)\b", re.I)
BYE = re.compile(r"\b(bye|goodnight|good night|see you|talk later|gotta go)\b", re.I)
LOCATION = re.compile(r"\b(where (?:are you|do you live)|which city|whereabouts)\b", re.I)
ABOUT_USER = re.compile(
    r"\b(my|mine)\s+(name|age|job|mother|mom|father|dad|sister|brother|wife|husband|"
    r"partner|son|daughter|family|parents|birthday|address|kids|children|dog|cat|"
    r"maiden|salary|phone)\b|\babout me\b|\bdo you know me\b|\bwhat do you know about me\b",
    re.I,
)
FIRST_PERSON_QUERY = re.compile(
    r"^\s*(what|who|where|when|how|do|did|are|is|can|could|would|will)\b", re.I
)


def _seed(text: str) -> int:
    return int(hashlib.blake2b(text.lower().strip().encode(), digest_size=4).hexdigest(), 16)


def _choose(options: list[str], seed: int) -> str:
    return options[seed % len(options)] if options else ""


def _lower_first(text: str) -> str:
    return text[0].lower() + text[1:] if text else text


def _strip_period(text: str) -> str:
    return text.strip().rstrip(".")


def _sentence(text: str) -> str:
    cleaned = _strip_period(text).strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else cleaned


def _style_bits(profile: dict[str, Any]) -> dict[str, Any]:
    style = (profile.get("communication") or {}).get("style") or {}
    return {
        "measured": bool(style.get("measured")),
        "short": style.get("targetResponseLength") == "short",
        "long": style.get("targetResponseLength") == "long",
        "formal": style.get("formality") == "formal",
        "emoji": style.get("topEmoji") or [],
        "avg_words": style.get("avgWords") or 12,
        "phrases": [p["phrase"] for p in (style.get("characteristicPhrases") or [])[:8]],
    }


def _claim_text(text: str, limit: int = 190) -> str:
    """Keep a quoted memory to a speakable length."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit]
    stop = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[:stop + 1] if stop > 60 else cut.rstrip(",;:") + "…").strip()


def _first_name(person: dict[str, Any], profile: dict[str, Any]) -> str:
    return (profile.get("identity") or {}).get("firstName") or person.get("first_name") or person.get("name", "").split(" ")[0]


def _identity_reply(person: dict[str, Any], profile: dict[str, Any], seed: int) -> str:
    identity = profile.get("identity") or {}
    bits = _style_bits(profile)
    name = identity.get("name") or person.get("name")
    role = identity.get("role")
    location = identity.get("location")
    pieces: list[str] = []
    if role and location:
        pieces.append(f"i'm {name}, {role} in {location}")
    elif role:
        pieces.append(f"i'm {name}, {role}")
    elif location:
        pieces.append(f"i'm {name}, out in {location}")
    else:
        pieces.append(f"i'm {name}")
    description = _strip_period(identity.get("description") or "")
    if description and not bits["short"]:
        pieces.append(_lower_first(description))
    if not role and not location and not description:
        return _sentence(f"i'm {name}. that's about all i have in here so far")
    return ". ".join(pieces) + "."


def _memory_reply(memories: list[dict[str, Any]], seed: int, bits: dict[str, Any]) -> str | None:
    if not memories or memories[0]["score"] < MEMORY_CLAIM_THRESHOLD:
        return None
    top = memories[0]
    fact = _strip_period(_claim_text(top["text"]))
    lead = _choose(["yeah", "yeah,", "right -", "i did say that"], seed) if bits["measured"] else "yes"
    if fact[:2].lower() in {"i ", "i'"}:
        return f"{lead} {fact}."
    return f"{lead} {_lower_first(fact)}."


def _interest_reply(profile: dict[str, Any], seed: int) -> str | None:
    interests = (profile.get("communication") or {}).get("interests") or []
    labels = []
    for item in interests:
        label = re.sub(r"^(?:i )?(?:really )?(?:love|enjoy|like|adore)\s+", "", item.get("label", ""), flags=re.I)
        label = _strip_period(label)
        if label and label.lower() not in {l.lower() for l in labels}:
            labels.append(label)
    if not labels:
        return None
    head = labels[:2]
    if len(head) == 2:
        joined = f"{head[0]} and {head[1]}"
    else:
        joined = head[0]
    opener = _choose(["mostly ", "honestly, ", "these days, ", ""], seed)
    return f"{opener}{joined}.{(' ' + _choose(['been at it a while.', 'that is where most of my time goes.'], seed)) if not _style_bits(profile)['short'] else ''}"


def _opinion_reply(profile: dict[str, Any], query: str, seed: int) -> str | None:
    opinions = (profile.get("communication") or {}).get("opinions") or []
    if not opinions:
        return None
    query_terms = {t for t in re.findall(r"[a-z]{4,}", query.lower())}
    scored = []
    for item in opinions:
        terms = {t for t in re.findall(r"[a-z]{4,}", item["fact"].lower())}
        overlap = len(query_terms & terms)
        if overlap:
            scored.append((overlap, item))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    fact = _strip_period(scored[0][1]["fact"])
    return f"{_choose(['honestly, ', 'i think ', ''], seed)}{_lower_first(fact)}."


def _grounded_reply(
    person: dict[str, Any],
    profile: dict[str, Any],
    query: str,
    memories: list[dict[str, Any]],
    user_facts: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], str]:
    """Deterministic, evidence-bound reply. Returns (text, grounding, intent)."""
    seed = _seed(query)
    bits = _style_bits(profile)
    identity = profile.get("identity") or {}
    first = _first_name(person, profile)
    lowered = query.strip().lower()
    grounding: list[dict[str, Any]] = []
    intent = "statement"

    def use(memories_used: list[dict[str, Any]]) -> None:
        grounding.extend(memories_used[:3])

    if REALITY.search(lowered):
        intent = "reality-check"
        return (
            f"no - i'm a reconstruction. everything i know came from what was uploaded about "
            f"{identity.get('name') or person.get('name')}, so i'm closer to a recording that talks back "
            f"than to the person themselves.",
            grounding,
            intent,
        )

    if GREETING.match(lowered) and len(lowered) < 40:
        intent = "greeting"
        variants = (
            ["hey.", "hey. you good?", "hey - what's going on?"]
            if bits["short"] else
            ["hey, good to see you.", "hey. how've you been?", "hey you. what's up?"]
        )
        if bits["formal"]:
            variants = ["hello. how have you been?", "hello - good to hear from you."]
        return _choose(variants, seed), grounding, intent

    if RECALL.search(lowered):
        intent = "recall"
        reply = _memory_reply(memories, seed, bits)
        if reply:
            use(memories)
            return reply, grounding, intent
        return (
            _choose([
                "i don't have that. nothing in what i was given covers it.",
                "that's not in here. i'd be making it up if i answered.",
                "i can't find that in my memories - i'd rather say so than invent it.",
            ], seed),
            grounding,
            intent,
        )

    if IDENTITY.search(lowered):
        intent = "identity"
        return _identity_reply(person, profile, seed), grounding, intent

    if WORK.search(lowered):
        intent = "work"
        role = identity.get("role")
        facts = identity.get("facts") or []
        detail = next((f["fact"] for f in facts if re.search(r"work|studied|built", f["fact"], re.I)), "")
        if role:
            text = f"{_sentence(role)}." if bits["short"] else f"{_sentence(role)}. {_strip_period(_lower_first(detail))}."
            return re.sub(r"\.\s*\.", ".", text), grounding, intent
        return "i don't have that in what i was given.", grounding, intent

    if LOCATION.search(lowered):
        intent = "location"
        location = identity.get("location")
        return (f"{_strip_period(location)}." if location else "i don't have a location for myself in here."), grounding, intent

    if INTERESTS.search(lowered):
        intent = "interests"
        reply = _interest_reply(profile, seed)
        return (reply or "i don't have that in what i was given."), grounding, intent

    if OPINION.search(lowered):
        intent = "opinion"
        reply = _opinion_reply(profile, query, seed)
        if reply:
            use(memories)
            return reply, grounding, intent
        return (
            "i don't have a recorded opinion on that, and i'm not going to invent one.",
            grounding,
            intent,
        )

    if FEELING.search(lowered):
        intent = "feeling"
        temperament = (profile.get("personality") or {}).get("temperament") or {}
        label = temperament.get("label") or "steady"
        return (
            _choose([f"{label}, mostly. you?", f"{label}. how about you?"], seed)
            if not bits["short"] else "good. you?"
        ), grounding, intent

    if THANKS.search(lowered) and len(lowered) < 40:
        intent = "thanks"
        return _choose(["anytime.", "of course.", "yeah, of course."], seed), grounding, intent

    if BYE.search(lowered) and len(lowered) < 40:
        intent = "farewell"
        return _choose(["take care.", "alright - see you.", "go well."], seed), grounding, intent

    # Question or statement: lean on retrieval, then ask back.
    question = "?" in query or bool(FIRST_PERSON_QUERY.match(lowered))

    # A question about the *user* cannot be answered from the persona's own life,
    # so it only ever uses facts the user actually shared in this database.
    if question and ABOUT_USER.search(lowered):
        intent = "about-user"
        query_terms = {t for t in re.findall(r"[a-z]{4,}", lowered)}
        relevant = [
            fact for fact in user_facts
            if query_terms & {t for t in re.findall(r"[a-z]{4,}", fact["text"].lower())}
        ]
        if relevant:
            return _sentence(_strip_period(relevant[0]["text"])), grounding, intent
        return (
            _choose([
                "i don't know that. you haven't told me.",
                "that's not something i know about you yet.",
                "i don't have that - you'd have to tell me.",
            ], seed),
            grounding,
            intent,
        )

    # A memory is only quoted as a claim when the query actually intersects it.
    strong = [
        m for m in memories
        if m["score"] >= MEMORY_CLAIM_THRESHOLD and (m.get("matchedTerms") or m.get("semantic", 0) > 0.55)
    ]
    weak = [
        m for m in memories
        if WEAK_GROUNDING <= m["score"] < MEMORY_CLAIM_THRESHOLD and m.get("matchedTerms")
    ]

    if strong:
        intent = "grounded-answer" if question else "grounded-reflection"
        fact = _strip_period(_claim_text(strong[0]["text"]))
        opener = _choose(
            ["yeah -", "right,", "so -", "the way i remember it,"] if not bits["formal"] else ["yes -", "indeed,"],
            seed,
        )
        body = f"{opener} {_lower_first(fact)}."
        if not bits["short"]:
            body += " " + _choose(
                ["what made you ask?", "where's that coming from?", "why do you ask?"], seed
            )
        use(strong)
        return body, grounding, intent

    if question:
        intent = "unknown-answer"
        if weak:
            use(weak[:1])
            return (
                _choose([
                    "i only have a fragment on that, so i won't pretend it's a full answer.",
                    "there's something in my memory about it, but not enough to answer properly.",
                ], seed),
                grounding,
                intent,
            )
        return (
            _choose([
                "i don't know. that's not in anything i was given.",
                "i honestly don't have that. i'd be making it up.",
                "no idea - it's not in my memories.",
            ], seed),
            grounding,
            intent,
        )

    # A plain statement from the user.
    intent = "statement"
    known = (user_facts or [])
    if weak:
        use(weak[:1])
        return (
            f"{_choose(['huh.', 'right.', 'okay.'], seed)} i've got something related but not the whole picture. "
            f"{_choose(['tell me more?', 'what else?'], seed)}",
            grounding,
            intent,
        )
    follow = _choose(
        ["what made you think of that?", "how come?", "and how's that going?", "tell me more?"],
        seed,
    )
    if known and re.search(r"\b(i|my)\b", lowered):
        return f"{_choose(['yeah,', 'mm.'], seed)} {follow}", grounding, intent
    return f"{_choose(['mm.', 'right.', 'okay.'], seed)} {follow}", grounding, intent


def _history_messages(history: list[dict[str, Any]], limit: int = 12) -> list[ChatMessage]:
    messages = []
    for item in history[-limit:]:
        role = "assistant" if item.get("role") == "assistant" else "user"
        text = (item.get("text") or "").strip()
        if text:
            messages.append(ChatMessage(role, text[:2000]))
    return messages


def prepare(person: dict[str, Any], profile: dict[str, Any], query: str,
            conversation_id: str | None = None) -> dict[str, Any]:
    """Retrieve everything the turn needs. Shared by streaming and blocking calls."""
    memories = memory.retrieve(person["id"], query)
    user_facts = db.rows(
        "SELECT id, text FROM memories WHERE person_id = ? AND kind = 'user_fact' "
        "ORDER BY created_at DESC LIMIT 8",
        (person["id"],),
    )
    return {
        "memories": memories,
        "user_facts": [dict(item) for item in user_facts],
        "conversation_id": conversation_id,
    }


def stream_reply(
    person: dict[str, Any],
    profile: dict[str, Any],
    query: str,
    history: list[dict[str, Any]],
    provider: LLMProvider | None,
    *,
    emotion: str | None = None,
    context: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    prepared = context or prepare(person, profile, query)
    memories = prepared["memories"]
    user_facts = prepared["user_facts"]
    started = time.time()

    grounding = [
        {
            "id": m["id"],
            "text": m["text"],
            "kind": m["kind"],
            "score": m["score"],
            "source": m["source"],
            "semantic": m["semantic"],
            "lexical": m["lexical"],
        }
        for m in memories[:5]
    ]

    yield {
        "type": "meta",
        "provider": provider.id if provider else "grounded",
        "model": provider.model if provider else "retrieval+style",
        "memories": grounding,
        "userFacts": [item["text"] for item in user_facts],
        "startedAt": started,
    }

    if provider is not None:
        system = prompt.build_system_prompt(
            person, profile, memories, user_facts=user_facts, emotion=emotion
        )
        messages = [ChatMessage("system", system)] + _history_messages(history) + [
            ChatMessage("user", query)
        ]
        collected: list[str] = []
        failed = ""
        try:
            for delta in provider.stream(messages):
                collected.append(delta)
                yield {"type": "delta", "text": delta}
            raw = "".join(collected)
            final = prompt.postprocess_reply(raw, profile)
            if not final:
                raise RuntimeError("Model returned an empty reply")
            yield {
                "type": "final",
                "text": final,
                "provider": provider.id,
                "model": provider.model,
                "memoryClaims": [
                    m for m in memories[:3] if m["score"] >= MEMORY_CLAIM_THRESHOLD
                ],
                "latencyMs": round((time.time() - started) * 1000, 1),
            }
            return
        except Exception as exc:
            failed = str(exc)
            yield {"type": "warning", "text": f"Model call failed: {failed}"}

    text, used, intent = _grounded_reply(person, profile, query, memories, user_facts)
    text = prompt.postprocess_reply(text, profile)
    # Stream it word by word so the avatar can start moving immediately.
    words = text.split(" ")
    for index, word in enumerate(words):
        yield {"type": "delta", "text": word + (" " if index < len(words) - 1 else "")}
    yield {
        "type": "final",
        "text": text,
        "provider": "grounded",
        "model": "retrieval+style",
        "intent": intent,
        "memoryClaims": used,
        "latencyMs": round((time.time() - started) * 1000, 1),
        "note": (
            "No language model was reachable; this reply was composed from retrieved "
            "evidence and the person's measured speech habits."
        ),
    }
