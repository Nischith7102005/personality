"""Pydantic request/response schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    pronouns: str = "they"
    consent_statement: str = Field(default="", max_length=2000)
    consented_by: str = Field(default="", max_length=200)


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = None
    pronouns: str | None = None
    status: str | None = None
    hardware_profile: str | None = None
    avatar_model: str | None = None


class ConsentCreate(BaseModel):
    kind: Literal["voice", "appearance", "documents", "conversations", "avatar", "all"] = "all"
    statement: str = Field(min_length=4, max_length=2000)
    granted_by: str = Field(min_length=1, max_length=200)


class ManualFact(BaseModel):
    category: Literal[
        "identity", "personality", "communication", "memory", "relationship", "opinion", "interest"
    ] = "memory"
    fact: str = Field(min_length=2, max_length=2000)
    confidence: float = 1.0
    basis: Literal["explicit", "inferred"] = "explicit"
    occurred_at: str | None = None


class EvidenceCreate(ManualFact):
    excerpt: str = ""
    source_label: str = "added manually"


class EvidencePatch(BaseModel):
    fact: str | None = None
    category: str | None = None
    confidence: float | None = None
    basis: Literal["explicit", "inferred"] | None = None


class MemoryCreate(BaseModel):
    text: str = Field(min_length=2, max_length=4000)
    kind: Literal["fact", "episode", "preference", "user_fact", "relationship", "topic"] = "fact"
    importance: float = 0.6


class MemoryPatch(BaseModel):
    text: str | None = None
    importance: float | None = None
    kind: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    emotion: str | None = None
    probe: bool = False


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: str
    reply: str
    provider: str
    model: str
    grounding: list[dict[str, Any]]
    used_memory_ids: list[str]
    latency_ms: float
    style: dict[str, Any]
    visemes: list[dict[str, Any]]
    truncated: bool = False


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    emotion: str | None = None


class TranscribeResponse(BaseModel):
    text: str
    provider: str
    confidence: float | None = None
    duration_ms: float = 0
    segments: list[dict[str, Any]] = Field(default_factory=list)


class VoiceProfileCreate(BaseModel):
    asset_id: str
    consent: bool = False


class SynthesisScript(BaseModel):
    """Prosody plan the client applies to a system voice when no clone is available."""

    rate: float = 1.0
    pitch: float = 1.0
    volume: float = 1.0
    pauses: list[int] = Field(default_factory=list)
    style: str = "neutral"


class SpeakResponse(BaseModel):
    mode: Literal["audio", "script"]
    provider: str
    audio_base64: str | None = None
    mime: str = "audio/wav"
    script: SynthesisScript | None = None
    visemes: list[dict[str, Any]] = Field(default_factory=list)
    detail: str = ""
    clone_similarity_note: str = ""
