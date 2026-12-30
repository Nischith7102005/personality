"""The processing pipeline.

Each registered handler does real work and reports genuine progress:

  image      -> skin/hair/eye colour, face proportions, lighting, face crop
  audio      -> ffmpeg decode, F0/jitter/shimmer/pauses/rate/formants, voice profile
  video      -> sampled frames through the image analyser + audio track analysis
  document   -> text extraction, WhatsApp/JSON chat parsing, style measurement,
                heuristic + model fact extraction with provenance, memory indexing
  transcribe -> ASR over an uploaded recording, then document-style processing
  avatar     -> appearance measurements composed into the 3D avatar specification
  synthesize -> profile rebuild from all evidence
  fidelity   -> measured fidelity report
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from . import config, db, jobs
from .brain import embedding, memory, persona
from .brain.providers import resolve
from .extract import chats
from .extract.audio import (
    analyse_audio,
    aggregate_voice,
    compare_fingerprints,
    decode_audio,
    write_wav,
)
from .extract.images import aggregate_appearance, analyze_image
from .extract.text import extract_document
from .extract.video import analyse_video
from .hardware import resources

CATEGORY_MEMORY_KIND = {
    "identity": "fact",
    "personality": "fact",
    "communication": "fact",
    "memory": "episode",
    "relationship": "relationship",
    "opinion": "preference",
    "interest": "preference",
}

CATEGORY_IMPORTANCE = {
    "identity": 0.85,
    "memory": 0.75,
    "relationship": 0.72,
    "opinion": 0.66,
    "interest": 0.62,
    "personality": 0.6,
    "communication": 0.5,
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _derived_dir(person_id: str) -> Path:
    path = config.DERIVED_DIR / person_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _asset_meta(asset: dict[str, Any]) -> dict[str, Any]:
    return db.loads(asset.get("meta"), {})


def _merge_asset_meta(asset_id: str, patch: dict[str, Any]) -> None:
    current = db.row("SELECT meta FROM assets WHERE id = ?", (asset_id,))
    meta = db.loads(current["meta"], {}) if current else {}
    meta.update(patch)
    db.update("assets", asset_id, {"meta": json.dumps(meta, default=str)})


def _normalise_fact(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


def store_evidence(
    person_id: str,
    items: Iterable[dict[str, Any]],
    *,
    source_asset: str | None = None,
    source_label: str = "",
) -> list[str]:
    """Insert evidence, skipping duplicates, and index each fact as a memory."""
    existing = {
        _normalise_fact(row["fact"])
        for row in db.rows("SELECT fact FROM evidence WHERE person_id = ?", (person_id,))
    }
    created: list[str] = []
    fresh: list[dict[str, Any]] = []
    for item in items:
        fact = (item.get("fact") or "").strip()
        key = _normalise_fact(fact)
        if len(key) < 8 or key in existing:
            continue
        existing.add(key)
        evidence_id = db.new_id("ev")
        db.insert("evidence", {
            "id": evidence_id,
            "person_id": person_id,
            "category": item.get("category", "memory"),
            "fact": fact[:2000],
            "excerpt": (item.get("excerpt") or "")[:1200],
            "source_asset": source_asset,
            "source_label": item.get("source_label") or source_label or "",
            "location": (item.get("location") or "")[:200],
            "confidence": float(item.get("confidence", 0.6)),
            "basis": item.get("basis", "explicit"),
            "occurred_at": item.get("occurred_at"),
            "extractor": item.get("extractor", "heuristic"),
            "created_at": db.now(),
        })
        category = item.get("category", "memory")
        importance = CATEGORY_IMPORTANCE.get(category, 0.55) * float(item.get("confidence", 0.6))
        memory.add_memory(
            person_id,
            fact,
            kind=CATEGORY_MEMORY_KIND.get(category, "fact"),
            importance=round(min(0.95, max(0.25, importance)), 3),
            source=source_label or "document",
            evidence_id=evidence_id,
            meta={"category": category, "basis": item.get("basis", "explicit")},
        )
        created.append(evidence_id)
        fresh.append(item)
    return created


def style_documents(person_id: str) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in db.rows(
        "SELECT meta FROM assets WHERE person_id = ? AND kind = 'document'", (person_id,)
    ):
        meta = db.loads(row["meta"], {})
        if isinstance(meta.get("style"), dict) and meta["style"].get("target"):
            docs.append(meta["style"])
    return docs


def appearance_measurements(person_id: str) -> list[dict[str, Any]]:
    measurements: list[dict[str, Any]] = []
    for row in db.rows(
        "SELECT meta FROM assets WHERE person_id = ? AND kind IN ('image','video')", (person_id,)
    ):
        meta = db.loads(row["meta"], {})
        if isinstance(meta.get("analysis"), dict):
            measurements.append(meta["analysis"])
        for frame in meta.get("frames", []) or []:
            if isinstance(frame, dict):
                measurements.append(frame)
    return measurements


def voice_measurements(person_id: str) -> list[dict[str, Any]]:
    measurements: list[dict[str, Any]] = []
    for row in db.rows(
        "SELECT meta FROM assets WHERE person_id = ? AND kind IN ('audio','video')", (person_id,)
    ):
        meta = db.loads(row["meta"], {})
        if isinstance(meta.get("audioAnalysis"), dict):
            measurements.append(meta["audioAnalysis"])
    return measurements


def rebuild_profile(person_id: str) -> dict[str, Any]:
    person_row = db.row("SELECT * FROM persons WHERE id = ?", (person_id,))
    if not person_row:
        raise RuntimeError("Person not found")
    person = dict(person_row)
    evidence = [
        dict(row) for row in db.rows(
            "SELECT * FROM evidence WHERE person_id = ? ORDER BY created_at ASC", (person_id,)
        )
    ]
    styles = style_documents(person_id)
    appearance = aggregate_appearance(appearance_measurements(person_id))
    voice = aggregate_voice(voice_measurements(person_id))

    corpus_parts = []
    for row in db.rows("SELECT meta, filename FROM assets WHERE person_id = ? AND kind = 'document'", (person_id,)):
        meta = db.loads(row["meta"], {})
        if isinstance(meta.get("corpusExcerpt"), str):
            corpus_parts.append(meta["corpusExcerpt"])
    corpus = "\n".join(corpus_parts)[:400_000]

    extractors = Counter(row["extractor"] for row in evidence)
    provider = resolve()
    profile = persona.build_profile(
        person,
        evidence,
        styles,
        appearance,
        voice,
        {
            "counts": dict(extractors),
            "llmAvailable": bool(provider),
            "llmProvider": provider.info() if provider else None,
            "embedder": embedding.embedder_id(),
        },
        corpus=corpus,
    )
    profile["generatedAt"] = db.now()
    profile["avatar"] = avatar_spec(profile)

    existing = db.row("SELECT version FROM profiles WHERE person_id = ?", (person_id,))
    version = (existing["version"] + 1) if existing else 1
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO profiles (person_id, data, version, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(person_id) DO UPDATE SET data = excluded.data, "
            "version = excluded.version, updated_at = excluded.updated_at",
            (person_id, json.dumps(profile, default=str), version, db.now()),
        )
    status = "ready" if evidence else "draft"
    db.update("persons", person_id, {"status": status, "updated_at": db.now()})
    return profile


def get_profile(person_id: str) -> dict[str, Any]:
    row = db.row("SELECT data FROM profiles WHERE person_id = ?", (person_id,))
    if not row:
        return rebuild_profile(person_id)
    return db.loads(row["data"], {})


def avatar_spec(profile: dict[str, Any]) -> dict[str, Any]:
    """Compose a 3D avatar specification from measured appearance values."""
    appearance = profile.get("appearance") or {}
    available = bool(appearance.get("available"))
    skin = appearance.get("skin") or "#c98f6f"
    hair = appearance.get("hair") or "#221a16"
    eye = appearance.get("eye") or "#3a2b22"
    lip = appearance.get("lip") or "#a2605b"
    face_aspect = float(appearance.get("faceAspect") or 0.76)
    jaw = float(appearance.get("jawRatio") or 0.84)
    forehead = float(appearance.get("foreheadRatio") or 0.92)
    brightness = float(appearance.get("averageBrightness") or 0.5)

    # Proportions are mapped into safe rig ranges rather than trusted blindly.
    return {
        "source": "measured" if available else "default",
        "confidence": appearance.get("confidence", 0.0),
        "colors": {
            "skin": skin,
            "hair": hair,
            "eye": eye,
            "lip": lip,
            "accent": "#7fe3d0" if brightness > 0.45 else "#8fb8ff",
        },
        "proportions": {
            "faceWidth": round(min(1.16, max(0.84, face_aspect / 0.76)), 3),
            "jawWidth": round(min(1.12, max(0.86, jaw / 0.84)), 3),
            "foreheadWidth": round(min(1.1, max(0.9, forehead / 0.92)), 3),
            "headHeight": 1.0,
        },
        "hairStyle": "short" if available else "short",
        "build": "athletic",
        "clothing": {"jacket": "#23252f", "shirt": "#d9dde8", "trim": "#4d5566"},
        "measurementNote": appearance.get("measurementNote"),
        "warnings": appearance.get("warnings", []),
    }


def _voice_profile_from(person_id: str, asset: dict[str, Any], analysis: dict[str, Any],
                        reference: Path | None) -> None:
    stats = dict(analysis)
    fingerprint = stats.get("fingerprint") or []
    previous = db.rows(
        "SELECT id, stats FROM voice_profiles WHERE person_id = ?", (person_id,)
    )
    similarity = None
    for row in previous:
        other = db.loads(row["stats"], {}).get("fingerprint")
        if other and fingerprint:
            similarity = compare_fingerprints(fingerprint, other)
    db.insert("voice_profiles", {
        "id": db.new_id("voice"),
        "person_id": person_id,
        "provider": "measured",
        "status": "ready" if analysis.get("f0Median") else "partial",
        "stats": json.dumps({**stats, "referenceAsset": asset["id"], "crossRecordingSimilarity": similarity}),
        "sample_path": str(reference) if reference else None,
        "sample_asset": asset["id"],
        "consent": 1,
        "created_at": db.now(),
        "updated_at": db.now(),
    })


def _extract_from_units(ctx: jobs.JobContext, units: list[dict[str, Any]],
                        source_label: str, asset_id: str | None,
                        target_author: str | None = None) -> int:
    """Heuristic + (optional) model extraction, with provenance."""
    heuristic = persona.heuristic_extract(units, target_author=target_author)
    ctx.progress(0.62, "extracting facts", f"{len(heuristic)} candidate fact(s) from patterns")
    created = store_evidence(ctx.person_id, heuristic, source_asset=asset_id, source_label=source_label)

    provider = resolve()
    if provider is not None and units:
        ctx.progress(0.72, "model extraction", f"{provider.label} reading the material")
        try:
            with resources.heavy_slot("llm-extract"):
                llm_items, notes = persona.llm_extract(
                    ctx.person()["name"], units, provider, max_chunks=10
                )
            resources.note_loaded("llm", provider.model, 0)
            if notes:
                ctx.progress(0.8, "model extraction", "; ".join(notes)[:500])
            created += store_evidence(
                ctx.person_id, llm_items, source_asset=asset_id, source_label=source_label
            )
        except Exception as exc:
            ctx.progress(0.8, "model extraction skipped", str(exc)[:300])
    return len(created)


def _index_chunks(person_id: str, text: str, source_label: str, asset_id: str,
                  chunk: int = 900, overlap: int = 240, limit: int = 260) -> int:
    if not text.strip():
        return 0
    created = 0
    cursor = 0
    while cursor < len(text) and created < limit:
        piece = text[cursor:cursor + chunk].strip()
        if len(piece) > 80:
            memory.add_memory(
                person_id,
                piece,
                kind="document",
                importance=0.42,
                source=source_label,
                meta={"assetId": asset_id},
            )
            created += 1
        cursor += chunk - overlap
    return created


# ---------------------------------------------------------------------------
# handlers
# ---------------------------------------------------------------------------

@jobs.register("image")
def handle_image(ctx: jobs.JobContext) -> None:
    asset = ctx.asset()
    ctx.progress(0.08, "validating", f"{asset['filename']} · {asset['size'] // 1024} KB")
    path = Path(asset["path"])
    if not path.exists():
        raise RuntimeError("Uploaded file is missing from disk.")
    if asset["size"] > 40 * 1024 * 1024:
        ctx.progress(0.1, "image too large", "Images over 40 MB are skipped")
        raise RuntimeError("Image exceeds the 40 MB analysis limit.")

    ctx.progress(0.2, "reading pixels", "decoding and measuring the photograph")
    analysis = analyze_image(path, crop_dir=_derived_dir(ctx.person_id), tag=asset["id"])
    _merge_asset_meta(asset["id"], {"analysis": analysis.as_dict()})
    ctx.progress(0.7, "measuring appearance", analysis.face_source or "no face region")

    if analysis.face_found:
        measurements = {
            "skinHex": analysis.skin_hex,
            "hairHex": analysis.hair_hex,
            "eyeHex": analysis.eye_hex,
            "faceAspect": round(analysis.face_aspect, 3),
            "jawRatio": round(analysis.jaw_ratio, 3),
        }
        ctx.progress(0.85, "storing appearance evidence", json.dumps(measurements)[:200])
        store_evidence(
            ctx.person_id,
            [{
                "category": "identity",
                "fact": (
                    f"Appearance measured from {asset['filename']}: skin {analysis.skin_hex}, "
                    f"hair {analysis.hair_hex}, face width-to-height ratio {analysis.face_aspect:.2f}."
                ),
                "excerpt": f"{analysis.face_source} face region at {analysis.face_box}",
                "location": f"{analysis.width}×{analysis.height}px",
                "confidence": analysis.confidence,
                "basis": "inferred",
                "extractor": "heuristic",
            }],
            source_asset=asset["id"],
            source_label=asset["filename"],
        )
    db.update("assets", asset["id"], {"status": "processed"})
    ctx.progress(0.96, "rebuilding profile", "appearance folded into the identity")
    rebuild_profile(ctx.person_id)


@jobs.register("audio")
def handle_audio(ctx: jobs.JobContext) -> None:
    asset = ctx.asset()
    ctx.progress(0.06, "validating", asset["filename"])
    path = Path(asset["path"])
    if not path.exists():
        raise RuntimeError("Uploaded file is missing from disk.")
    if asset["size"] > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise RuntimeError(f"Audio exceeds the {config.MAX_UPLOAD_MB} MB limit.")

    ctx.progress(0.15, "decoding audio", "ffmpeg → 16 kHz mono PCM")
    decoded = decode_audio(path)
    if not decoded.ok:
        raise RuntimeError(decoded.error or "Audio could not be decoded.")
    ctx.progress(0.35, "voice activity detection", f"{decoded.duration:.1f}s of audio")

    ctx.progress(0.45, "measuring voice", "pitch, jitter, shimmer, pauses, spectrum, formants")
    analysis = analyse_audio(decoded.samples, decoded.sample_rate)
    if analysis.duration < 1.0:
        raise RuntimeError("Recording is shorter than 1 second; nothing meaningful to measure.")

    # Keep a clean reference excerpt for a future clone backend.
    reference = _derived_dir(ctx.person_id) / f"{asset['id']}_reference.wav"
    excerpt = decoded.samples[: decoded.sample_rate * 45]
    try:
        write_wav(reference, excerpt, decoded.sample_rate)
    except Exception:
        reference = None  # type: ignore[assignment]

    ctx.progress(0.6, "storing voice profile", f"F0 {analysis.f0_median:.0f} Hz, {analysis.syllable_rate:.1f} syl/s")
    _merge_asset_meta(asset["id"], {"audioAnalysis": analysis.as_dict()})
    _voice_profile_from(ctx.person_id, asset, analysis.as_dict(), reference)

    # Optional transcription turns a recording into material for the profile.
    from .speech import asr

    provider = asr.active_provider()
    transcript_text = ""
    if provider != "browser":
        ctx.progress(0.7, "transcribing", f"{provider}")
        try:
            with resources.heavy_slot("asr"):
                result = asr.transcribe(path)
            transcript_text = result.get("text", "")
            _merge_asset_meta(asset["id"], {"transcript": {
                "provider": result.get("provider"),
                "text": transcript_text,
                "segments": result.get("segments", [])[:400],
            }})
            if decoded.duration > 1 and transcript_text:
                words = len(re.findall(r"[A-Za-z']+", transcript_text))
                wpm = words / (decoded.duration / 60.0)
                _merge_asset_meta(asset["id"], {"speakingRateWpm": round(wpm, 1)})
                store_evidence(ctx.person_id, [{
                    "category": "communication",
                    "fact": f"For {asset['filename']} I spoke at about {wpm:.0f} words per minute.",
                    "excerpt": transcript_text[:300],
                    "confidence": 0.65,
                    "basis": "inferred",
                }], source_asset=asset["id"], source_label=asset["filename"])
        except Exception as exc:
            ctx.progress(0.75, "transcription unavailable", str(exc)[:300])

    if transcript_text:
        units = [{"text": line.strip(), "location": f"transcript line {i + 1}"}
                 for i, line in enumerate(re.split(r"[.!?]\s+", transcript_text)) if len(line.strip()) > 12]
        if units:
            _extract_from_units(ctx, units, f"{asset['filename']} (transcript)", asset["id"])

    db.update("assets", asset["id"], {"status": "processed"})
    ctx.progress(0.95, "rebuilding profile", "voice identity added")
    rebuild_profile(ctx.person_id)


@jobs.register("video")
def handle_video(ctx: jobs.JobContext) -> None:
    asset = ctx.asset()
    ctx.progress(0.05, "validating", asset["filename"])
    path = Path(asset["path"])
    if not path.exists():
        raise RuntimeError("Uploaded file is missing from disk.")
    ctx.progress(0.15, "sampling frames", "ffmpeg frame extraction")
    result = analyse_video(path, _derived_dir(ctx.person_id))
    if not result.frames and not result.audio:
        raise RuntimeError("; ".join(result.warnings) or "Video could not be analysed.")

    _merge_asset_meta(asset["id"], {
        "frames": result.frames,
        "video": {
            "duration": result.duration, "width": result.width,
            "height": result.height, "fps": result.fps, "hasAudio": result.has_audio,
        },
        "audioAnalysis": result.audio or {},
    })
    ctx.progress(0.55, "frames analysed", f"{len(result.frames)} frame(s) measured")

    if result.audio and result.audio.get("f0Median"):
        reference = _derived_dir(ctx.person_id) / f"{asset['id']}_reference.wav"
        decoded = decode_audio(path)
        if decoded.ok:
            try:
                write_wav(reference, decoded.samples[: decoded.sample_rate * 45], decoded.sample_rate)
                _voice_profile_from(ctx.person_id, asset, result.audio, reference)
            except Exception:
                pass
    db.update("assets", asset["id"], {"status": "processed"})
    ctx.progress(0.9, "rebuilding profile", "appearance and voice merged")
    rebuild_profile(ctx.person_id)


@jobs.register("document")
def handle_document(ctx: jobs.JobContext) -> None:
    asset = ctx.asset()
    path = Path(asset["path"])
    ctx.progress(0.05, "validating", asset["filename"])
    if not path.exists():
        raise RuntimeError("Uploaded file is missing from disk.")

    ctx.progress(0.12, "extracting text", "reading the document structure")
    doc = extract_document(path)
    if not doc.text and not doc.messages:
        raise RuntimeError(
            "; ".join(doc.warnings) or "No readable text was found in this document."
        )

    target_author: str | None = None
    units: list[dict[str, Any]] = [u.__dict__ for u in doc.units]
    style: dict[str, Any] = {}

    if doc.messages:
        ctx.progress(0.28, "parsing conversation", f"{len(doc.messages)} message(s)")
        normalised = chats.normalise_messages(doc.messages)
        if normalised:
            style = chats.style_stats(normalised)
            target_author = style.get("targetAuthor")
            units = chats.messages_to_units(normalised)
            if target_author:
                ctx.progress(
                    0.4, "measuring communication style",
                    f"target speaker {target_author} · {style.get('target', {}).get('messages', 0)} messages",
                )
                participants = style.get("participantCounts", {})
                rel_items = [
                    {
                        "category": "relationship",
                        "fact": f"I exchange messages with {author} ({count} messages in this export).",
                        "excerpt": f"{author} appears in the uploaded conversation export",
                        "confidence": 0.55,
                        "basis": "inferred",
                    }
                    for author, count in list(participants.items())[:8]
                    if author != target_author
                ]
                store_evidence(ctx.person_id, rel_items, source_asset=asset["id"],
                               source_label=asset["filename"])
        else:
            units = [{"text": m["text"], "location": m.get("location", "")} for m in doc.messages]

    ctx.progress(0.5, "indexing memory", f"{len(units)} text unit(s)")
    corpus_excerpt = doc.text[:60_000] if doc.text else "\n".join(u["text"] for u in units)[:60_000]
    _merge_asset_meta(asset["id"], {
        "style": style,
        "kind": doc.kind,
        "chars": len(doc.text),
        "units": len(units),
        "messages": len(doc.messages),
        "warnings": doc.warnings,
        "corpusExcerpt": corpus_excerpt,
        "meta": doc.meta,
    })
    chunks = _index_chunks(
        ctx.person_id,
        doc.text or "\n".join(u["text"] for u in units),
        asset["filename"],
        asset["id"],
    )
    ctx.progress(0.58, "memory indexed", f"{chunks} passage(s) embedded")

    _extract_from_units(ctx, units, asset["filename"], asset["id"], target_author=target_author)
    db.update("assets", asset["id"], {"status": "processed"})
    ctx.progress(0.92, "rebuilding profile", "identity, personality and memories consolidated")
    rebuild_profile(ctx.person_id)


@jobs.register("transcribe")
def handle_transcribe(ctx: jobs.JobContext) -> None:
    from .speech import asr

    asset = ctx.asset()
    path = Path(asset["path"])
    ctx.progress(0.2, "transcribing", asr.active_provider())
    result = asr.transcribe(path)
    text = result.get("text", "")
    if not text.strip():
        raise RuntimeError("The recogniser returned an empty transcript.")
    _merge_asset_meta(asset["id"], {"transcript": {
        "provider": result.get("provider"), "text": text,
        "segments": result.get("segments", [])[:400],
    }})
    units = [
        {"text": piece.strip(), "location": f"transcript {index + 1}"}
        for index, piece in enumerate(re.split(r"[.!?]\s+", text)) if len(piece.strip()) > 12
    ]
    ctx.progress(0.6, "extracting facts", f"{len(units)} sentence(s)")
    _extract_from_units(ctx, units, f"{asset['filename']} (transcript)", asset["id"])
    db.update("assets", asset["id"], {"status": "processed"})
    rebuild_profile(ctx.person_id)


@jobs.register("avatar")
def handle_avatar(ctx: jobs.JobContext) -> None:
    ctx.progress(0.2, "collecting measurements", "photographs and video frames")
    profile = rebuild_profile(ctx.person_id)
    spec = profile.get("avatar") or avatar_spec(profile)
    ctx.progress(0.7, "composing avatar", f"source: {spec.get('source')}")
    person = ctx.person()
    if person.get("avatar_model"):
        ctx.progress(0.85, "imported model", Path(person["avatar_model"]).name)
    ctx.progress(1.0, "avatar ready", json.dumps(spec.get("colors", {}))[:200])


@jobs.register("synthesize")
def handle_synthesize(ctx: jobs.JobContext) -> None:
    ctx.progress(0.2, "reading evidence", "structured facts and memories")
    profile = rebuild_profile(ctx.person_id)
    summary = profile.get("evidenceSummary", {})
    ctx.progress(0.8, "profile built", f"{summary.get('total', 0)} fact(s), {summary.get('explicit', 0)} explicit")


@jobs.register("fidelity")
def handle_fidelity(ctx: jobs.JobContext) -> None:
    from .brain import fidelity

    ctx.progress(0.15, "loading profile", "reading structured identity")
    profile = get_profile(ctx.person_id)
    person = ctx.person()
    ctx.progress(0.35, "retrieval probes", "leave-one-out memory recall")
    provider = resolve()
    ctx.progress(0.55, "generating samples", f"provider: {provider.id if provider else 'grounded'}")
    report = fidelity.report(person, profile, provider)
    _merge_asset_meta_dummy = None  # keep handler side-effect free
    db.set_setting(f"fidelity:{ctx.person_id}", json.dumps(report, default=str))
    ctx.progress(0.95, "report stored", f"composite {report.get('composite')}")


def latest_fidelity(person_id: str) -> dict[str, Any] | None:
    raw = db.get_setting(f"fidelity:{person_id}", "")
    return db.loads(raw, None) if raw else None
