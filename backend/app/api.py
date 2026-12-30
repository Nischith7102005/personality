"""HTTP + streaming API."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import shutil
import time
from pathlib import Path
from typing import Any, Iterator

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from . import config, db, jobs, pipeline, security
from .brain import embedding, fidelity, memory, prompt, responder
from .brain.providers import capability_report, reset_cache, resolve
from .extract import chats
from .extract.audio import decode_audio, decode_for_playback
from .extract.images import analyze_image
from .hardware import resources
from .schemas import (
    ChatRequest,
    ChatResponse,
    ConsentCreate,
    EvidenceCreate,
    EvidencePatch,
    ManualFact,
    MemoryCreate,
    MemoryPatch,
    PersonCreate,
    PersonUpdate,
    SpeakRequest,
    VoiceProfileCreate,
)
from .speech import asr, tts, visemes

router = APIRouter(prefix="/api", dependencies=[Depends(security.require_token)])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _person(person_id: str) -> dict[str, Any]:
    return security.person_or_404(person_id)


def _kind_for_suffix(suffix: str) -> str | None:
    if suffix in config.ALLOWED_IMAGE:
        return "image"
    if suffix in config.ALLOWED_AUDIO:
        return "audio"
    if suffix in config.ALLOWED_VIDEO:
        return "video"
    if suffix in config.ALLOWED_DOC:
        return "document"
    if suffix in config.ALLOWED_AVATAR:
        return "avatar_model"
    return None


def _conversation(conversation_id: str) -> dict[str, Any]:
    found = db.row("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return dict(found)


def _messages(conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
    rows = db.rows(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC LIMIT ?",
        (conversation_id, limit),
    )
    return [
        {
            "id": row["id"],
            "role": row["role"],
            "text": row["text"],
            "createdAt": row["created_at"],
            "meta": db.loads(row["meta"], {}),
        }
        for row in rows
    ]


def _ensure_conversation(person_id: str, conversation_id: str | None) -> dict[str, Any]:
    if conversation_id:
        found = db.row(
            "SELECT * FROM conversations WHERE id = ? AND person_id = ?", (conversation_id, person_id)
        )
        if found:
            return dict(found)
    conversation_id = db.new_id("conv")
    db.insert("conversations", {
        "id": conversation_id,
        "person_id": person_id,
        "title": "Conversation",
        "started_at": db.now(),
        "updated_at": db.now(),
    })
    return dict(db.row("SELECT * FROM conversations WHERE id = ?", (conversation_id,)))


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


# ---------------------------------------------------------------------------
# system
# ---------------------------------------------------------------------------

@router.get("/system")
def system_overview() -> dict[str, Any]:
    hw = resources.hardware(refresh=True)
    return {
        "hardware": hw.as_dict(),
        "resources": resources.snapshot(),
        "llm": capability_report(),
        "tts": tts.capability(),
        "asr": asr.capability(),
        "embedder": embedding.capability(),
        "privacy": {
            "accessTokenRequired": bool(config.ACCESS_TOKEN),
            "dataDir": str(config.DATA_DIR),
            "cloudLlmConfigured": bool(config.OPENAI_API_KEY),
            "cloudTtsConfigured": bool(config.TTS_HTTP_URL),
            "note": (
                "Everything runs on this machine unless you configured a cloud provider. "
                "Browser speech recognition uses the browser vendor's service."
            ),
        },
    }


@router.get("/system/capabilities")
def system_capabilities() -> dict[str, Any]:
    return {
        "llm": capability_report(),
        "tts": tts.capability(),
        "asr": asr.capability(),
        "embedder": embedding.capability(),
        "vision": {
            "active": "pillow+numpy",
            "faceDetection": "opencv-haar" if _cv2_available() else "ycbcr-skin-segmentation",
            "detail": (
                "OpenCV Haar cascade is installed and used for face boxes."
                if _cv2_available()
                else "OpenCV is not installed; a YCbCr skin-segmentation heuristic locates the face."
            ),
        },
        "ffmpeg": resources.hardware().ffmpeg,
    }


def _cv2_available() -> bool:
    try:
        from .extract import images

        return bool(images._CV2)
    except Exception:
        return False


@router.post("/system/probe")
def system_probe() -> dict[str, Any]:
    reset_cache()
    provider = resolve(force=True)
    return {
        "llm": capability_report(),
        "resolved": provider.info() if provider else None,
        "resources": resources.snapshot(),
    }


@router.get("/system/diagnostics")
def system_diagnostics() -> dict[str, Any]:
    snapshot = resources.snapshot()
    latency = db.rows(
        "SELECT kind, AVG(ms) AS ms, COUNT(*) AS n FROM usage_log "
        "WHERE created_at > ? GROUP BY kind",
        (db.now() - 86400,),
    )
    recent = db.rows(
        "SELECT kind, provider, ms, created_at FROM usage_log ORDER BY created_at DESC LIMIT 30"
    )
    provider = resolve()
    return {
        **snapshot,
        "llm": capability_report(),
        "embedder": embedding.capability(),
        "tts": tts.capability(),
        "asr": asr.capability(),
        "latency": {
            row["kind"]: {"avgMs": round(row["ms"] or 0, 1), "count": row["n"]} for row in latency
        },
        "recentActivity": [dict(row) for row in recent],
        "activeProvider": provider.info() if provider else {"id": "grounded", "model": "retrieval+style"},
        "mode": "cloud" if (provider and provider.id == "openai") else "local",
    }


# ---------------------------------------------------------------------------
# digital humans
# ---------------------------------------------------------------------------

@router.post("/persons")
def create_person(payload: PersonCreate) -> dict[str, Any]:
    person_id = db.new_id("person")
    name = payload.name.strip()
    now = db.now()
    db.insert("persons", {
        "id": person_id,
        "name": name,
        "first_name": name.split(" ")[0],
        "pronouns": payload.pronouns or "they",
        "description": payload.description.strip(),
        "status": "draft",
        "hardware_profile": resources.hardware().profile,
        "created_at": now,
        "updated_at": now,
    })
    if payload.consent_statement.strip() and payload.consented_by.strip():
        db.insert("consents", {
            "id": db.new_id("consent"),
            "person_id": person_id,
            "kind": "all",
            "statement": payload.consent_statement.strip(),
            "granted_by": payload.consented_by.strip(),
            "created_at": now,
        })
    pipeline.rebuild_profile(person_id)
    return {"person": _person(person_id), "consents": _consents(person_id)}


def _consents(person_id: str) -> list[dict[str, Any]]:
    return [
        dict(row) for row in db.rows(
            "SELECT * FROM consents WHERE person_id = ? ORDER BY created_at DESC", (person_id,)
        )
    ]


@router.get("/persons")
def list_persons() -> dict[str, Any]:
    rows = db.rows("SELECT * FROM persons ORDER BY updated_at DESC")
    persons = []
    for row in rows:
        person = dict(row)
        counts = db.row(
            "SELECT COUNT(*) AS n FROM assets WHERE person_id = ?", (person["id"],)
        )
        person["assetCount"] = counts["n"] if counts else 0
        person["jobSummary"] = jobs.job_summary(person["id"])
        profile = db.row("SELECT data FROM profiles WHERE person_id = ?", (person["id"],))
        if profile:
            data = db.loads(profile["data"], {})
            person["evidenceTotal"] = (data.get("evidenceSummary") or {}).get("total", 0)
        persons.append(person)
    return {"persons": persons}


@router.get("/persons/{person_id}")
def get_person(person_id: str) -> dict[str, Any]:
    person = _person(person_id)
    profile_row = db.row("SELECT data, version, updated_at FROM profiles WHERE person_id = ?", (person_id,))
    return {
        "person": person,
        "consents": _consents(person_id),
        "profile": db.loads(profile_row["data"], None) if profile_row else None,
        "profileVersion": profile_row["version"] if profile_row else None,
        "assets": [_asset_payload(dict(row)) for row in db.rows(
            "SELECT * FROM assets WHERE person_id = ? ORDER BY created_at DESC", (person_id,)
        )],
        "jobSummary": jobs.job_summary(person_id),
        "voiceProfiles": [
            {
                "id": row["id"],
                "status": row["status"],
                "createdAt": row["created_at"],
                "hasReference": bool(row["sample_path"]),
                "stats": db.loads(row["stats"], {}),
            }
            for row in db.rows(
                "SELECT * FROM voice_profiles WHERE person_id = ? ORDER BY created_at DESC", (person_id,)
            )
        ],
        "memory": memory.digest(person_id),
        "conversationCount": (
            db.row("SELECT COUNT(*) AS n FROM conversations WHERE person_id = ?", (person_id,)) or {"n": 0}
        )["n"],
    }


@router.patch("/persons/{person_id}")
def update_person(person_id: str, payload: PersonUpdate) -> dict[str, Any]:
    _person(person_id)
    patch = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "name" in patch:
        patch["first_name"] = patch["name"].split(" ")[0]
    patch["updated_at"] = db.now()
    db.update("persons", person_id, patch)
    return _person(person_id)


@router.delete("/persons/{person_id}")
def delete_person(person_id: str) -> dict[str, Any]:
    person = _person(person_id)
    for row in db.rows("SELECT path FROM assets WHERE person_id = ?", (person_id,)):
        try:
            Path(row["path"]).unlink(missing_ok=True)
        except OSError:
            pass
    if person.get("avatar_model"):
        try:
            Path(person["avatar_model"]).unlink(missing_ok=True)
        except OSError:
            pass
    derived = config.DERIVED_DIR / person_id
    if derived.exists():
        shutil.rmtree(derived, ignore_errors=True)
    db.execute("DELETE FROM persons WHERE id = ?", (person_id,))
    return {"deleted": person_id}


@router.post("/persons/{person_id}/consent")
def add_consent(person_id: str, payload: ConsentCreate) -> dict[str, Any]:
    _person(person_id)
    db.insert("consents", {
        "id": db.new_id("consent"),
        "person_id": person_id,
        "kind": payload.kind,
        "statement": payload.statement.strip(),
        "granted_by": payload.granted_by.strip(),
        "created_at": db.now(),
    })
    return {"consents": _consents(person_id)}


# ---------------------------------------------------------------------------
# assets
# ---------------------------------------------------------------------------

def _asset_payload(asset: dict[str, Any]) -> dict[str, Any]:
    meta = db.loads(asset.get("meta"), {})
    analysis = meta.get("analysis") or {}
    audio = meta.get("audioAnalysis") or {}
    return {
        "id": asset["id"],
        "kind": asset["kind"],
        "filename": asset["filename"],
        "mime": asset["mime"],
        "size": asset["size"],
        "status": asset["status"],
        "createdAt": asset["created_at"],
        "analysis": {
            "faceFound": analysis.get("faceFound"),
            "skinHex": analysis.get("skinHex"),
            "hairHex": analysis.get("hairHex"),
            "cropUrl": f"/api/assets/{asset['id']}/thumbnail" if analysis.get("cropPath") else None,
        } if analysis else None,
        "audio": {
            "duration": audio.get("duration"),
            "f0Median": audio.get("f0Median"),
            "syllableRate": audio.get("syllableRate"),
            "speechRatio": audio.get("speechRatio"),
        } if audio else None,
        "style": bool((meta.get("style") or {}).get("target")),
        "transcriptChars": len((meta.get("transcript") or {}).get("text") or ""),
        "warnings": meta.get("warnings") or [],
        "rawUrl": f"/api/assets/{asset['id']}/raw",
    }


@router.post("/persons/{person_id}/assets")
async def upload_asset(
    person_id: str,
    file: UploadFile = File(...),
    kind: str | None = Query(default=None),
) -> dict[str, Any]:
    _person(person_id)
    filename = security.safe_filename(file.filename or "upload")
    suffix = Path(filename).suffix.lower()
    detected = _kind_for_suffix(suffix)
    if detected is None:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix}'. Supported: images, audio, video, documents, GLB/VRM.",
        )
    if kind and kind != detected and not (kind == "avatar" and detected == "avatar_model"):
        raise HTTPException(status_code=400, detail=f"File looks like '{detected}', not '{kind}'.")

    asset_id = db.new_id("asset")
    target_dir = config.UPLOAD_DIR / person_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{asset_id}{suffix}"
    digest = hashlib.sha256()
    size = 0
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with target.open("wb") as handle:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                handle.close()
                target.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413, detail=f"File exceeds the {config.MAX_UPLOAD_MB} MB limit."
                )
            digest.update(chunk)
            handle.write(chunk)
    await file.close()

    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file was empty.")

    mime = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    db.insert("assets", {
        "id": asset_id,
        "person_id": person_id,
        "kind": detected,
        "filename": filename,
        "mime": mime,
        "size": size,
        "sha256": digest.hexdigest(),
        "path": str(target),
        "status": "stored",
        "meta": "{}",
        "created_at": db.now(),
    })

    if detected == "avatar_model":
        db.update("persons", person_id, {"avatar_model": str(target), "updated_at": db.now()})
        return {
            "asset": _asset_payload(dict(db.row("SELECT * FROM assets WHERE id = ?", (asset_id,)))),
            "job": None,
            "avatarUrl": f"/api/assets/{asset_id}/raw",
        }

    job = jobs.submit(person_id, detected, f"{detected.title()}: {filename}", asset_id)
    return {
        "asset": _asset_payload(dict(db.row("SELECT * FROM assets WHERE id = ?", (asset_id,)))),
        "job": job,
    }


@router.get("/persons/{person_id}/assets")
def list_assets(person_id: str) -> dict[str, Any]:
    _person(person_id)
    return {
        "assets": [
            _asset_payload(dict(row)) for row in db.rows(
                "SELECT * FROM assets WHERE person_id = ? ORDER BY created_at DESC", (person_id,)
            )
        ]
    }


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str) -> dict[str, Any]:
    asset = security.asset_or_404(asset_id)
    person_id = asset["person_id"]
    # Remove evidence and memories that came from this file, then reprocess.
    evidence_rows = db.rows("SELECT id FROM evidence WHERE source_asset = ?", (asset_id,))
    for row in evidence_rows:
        db.execute("DELETE FROM evidence WHERE id = ?", (row["id"],))
        db.execute("DELETE FROM memories WHERE evidence_id = ?", (row["id"],))
    db.execute("DELETE FROM memories WHERE meta LIKE ?", (f'%"assetId": "{asset_id}"%',))
    db.execute("DELETE FROM voice_profiles WHERE sample_asset = ?", (asset_id,))
    try:
        Path(asset["path"]).unlink(missing_ok=True)
    except OSError:
        pass
    db.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    pipeline.rebuild_profile(person_id)
    return {"deleted": asset_id, "profileRebuilt": True}


@router.get("/assets/{asset_id}/raw")
def asset_raw(asset_id: str) -> FileResponse:
    asset = security.asset_or_404(asset_id)
    path = security.asset_path(asset)
    if not path.exists():
        raise HTTPException(status_code=410, detail="Stored file no longer exists.")
    return FileResponse(path, media_type=asset["mime"], filename=asset["filename"])


@router.get("/assets/{asset_id}/thumbnail")
def asset_thumbnail(asset_id: str) -> FileResponse:
    asset = security.asset_or_404(asset_id)
    meta = db.loads(asset.get("meta"), {})
    crop = (meta.get("analysis") or {}).get("cropPath")
    if not crop or not Path(crop).exists():
        raise HTTPException(status_code=404, detail="No face crop for this asset.")
    return FileResponse(crop, media_type="image/jpeg")


@router.get("/assets/{asset_id}/audio")
def asset_audio(asset_id: str) -> Response:
    asset = security.asset_or_404(asset_id)
    path = security.asset_path(asset)
    if not path.exists():
        raise HTTPException(status_code=410, detail="Stored file no longer exists.")
    decoded = decode_for_playback(path)
    if not decoded:
        raise HTTPException(status_code=415, detail="This recording cannot be decoded for playback.")
    data, mime = decoded
    return Response(content=data, media_type=mime)


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/jobs")
def list_jobs(person_id: str) -> dict[str, Any]:
    _person(person_id)
    return {"jobs": jobs.list_jobs(person_id), "summary": jobs.job_summary(person_id)}


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str) -> dict[str, Any]:
    job = jobs.retry(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job}


@router.get("/persons/{person_id}/jobs/stream")
def stream_jobs(person_id: str, request: Request) -> StreamingResponse:
    _person(person_id)

    def generate() -> Iterator[str]:
        last_signature = ""
        deadline = time.time() + 900
        while time.time() < deadline:
            if request.client is None:
                break
            current = jobs.list_jobs(person_id, limit=40)
            summary = jobs.job_summary(person_id)
            signature = json.dumps([(j["id"], j["status"], round(j["progress"], 2), j["stage"]) for j in current])
            if signature != last_signature:
                last_signature = signature
                yield _sse({"type": "jobs", "jobs": current, "summary": summary})
            if summary["pending"] == 0:
                yield _sse({"type": "idle", "summary": summary})
                break
            time.sleep(0.9)

    return StreamingResponse(generate(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


# ---------------------------------------------------------------------------
# profile / evidence
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/profile")
def get_profile(person_id: str) -> dict[str, Any]:
    _person(person_id)
    return {
        "profile": pipeline.get_profile(person_id),
        "evidence": [
            dict(row) for row in db.rows(
                "SELECT * FROM evidence WHERE person_id = ? ORDER BY category, confidence DESC",
                (person_id,),
            )
        ],
        "jobs": jobs.job_summary(person_id),
    }


@router.post("/persons/{person_id}/profile/rebuild")
def rebuild_profile(person_id: str) -> dict[str, Any]:
    _person(person_id)
    job = jobs.submit(person_id, "synthesize", "Rebuild personality profile")
    return {"job": job}


@router.post("/persons/{person_id}/evidence")
def add_evidence(person_id: str, payload: EvidenceCreate) -> dict[str, Any]:
    _person(person_id)
    created = pipeline.store_evidence(
        person_id,
        [{
            "category": payload.category,
            "fact": payload.fact,
            "excerpt": payload.excerpt or payload.fact,
            "location": "added manually",
            "confidence": payload.confidence,
            "basis": payload.basis,
            "occurred_at": payload.occurred_at,
            "extractor": "manual",
        }],
        source_label="added manually",
    )
    pipeline.rebuild_profile(person_id)
    return {"created": created, "evidence": _evidence_for(person_id)}


def _evidence_for(person_id: str, category: str | None = None) -> list[dict[str, Any]]:
    if category:
        rows = db.rows(
            "SELECT * FROM evidence WHERE person_id = ? AND category = ? ORDER BY confidence DESC",
            (person_id, category),
        )
    else:
        rows = db.rows(
            "SELECT * FROM evidence WHERE person_id = ? ORDER BY category, confidence DESC",
            (person_id,),
        )
    return [dict(row) for row in rows]


@router.get("/persons/{person_id}/evidence")
def list_evidence(person_id: str, category: str | None = None) -> dict[str, Any]:
    _person(person_id)
    return {"evidence": _evidence_for(person_id, category)}


@router.patch("/evidence/{evidence_id}")
def patch_evidence(evidence_id: str, payload: EvidencePatch) -> dict[str, Any]:
    found = db.row("SELECT * FROM evidence WHERE id = ?", (evidence_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Evidence not found")
    patch = {k: v for k, v in payload.model_dump().items() if v is not None}
    if patch:
        db.update("evidence", evidence_id, patch)
        pipeline.rebuild_profile(found["person_id"])
    updated = db.row("SELECT * FROM evidence WHERE id = ?", (evidence_id,))
    return {"evidence": dict(updated) if updated else None}


@router.delete("/evidence/{evidence_id}")
def delete_evidence(evidence_id: str) -> dict[str, Any]:
    found = db.row("SELECT * FROM evidence WHERE id = ?", (evidence_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Evidence not found")
    person_id = found["person_id"]
    db.execute("DELETE FROM evidence WHERE id = ?", (evidence_id,))
    db.execute("DELETE FROM memories WHERE evidence_id = ?", (evidence_id,))
    pipeline.rebuild_profile(person_id)
    return {"deleted": evidence_id}


# ---------------------------------------------------------------------------
# memories
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/memories")
def list_memories(person_id: str, kind: str | None = None) -> dict[str, Any]:
    _person(person_id)
    if kind:
        rows = db.rows(
            "SELECT * FROM memories WHERE person_id = ? AND kind = ? ORDER BY created_at DESC LIMIT 400",
            (person_id, kind),
        )
    else:
        rows = db.rows(
            "SELECT * FROM memories WHERE person_id = ? ORDER BY created_at DESC LIMIT 400",
            (person_id,),
        )
    return {"memories": [dict(row) for row in rows], "digest": memory.digest(person_id)}


@router.get("/persons/{person_id}/memories/search")
def search_memories(person_id: str, q: str = Query(min_length=1)) -> dict[str, Any]:
    _person(person_id)
    return {"query": q, "results": memory.retrieve(person_id, q, k=12)}


@router.post("/persons/{person_id}/memories")
def create_memory(person_id: str, payload: MemoryCreate) -> dict[str, Any]:
    _person(person_id)
    memory_id = memory.add_memory(
        person_id, payload.text, kind=payload.kind, importance=payload.importance, source="manual"
    )
    return {"id": memory_id, "digest": memory.digest(person_id)}


@router.patch("/memories/{memory_id}")
def patch_memory(memory_id: str, payload: MemoryPatch) -> dict[str, Any]:
    found = db.row("SELECT * FROM memories WHERE id = ?", (memory_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Memory not found")
    memory.update_memory(
        found["person_id"], memory_id,
        text=payload.text, importance=payload.importance, kind=payload.kind,
    )
    return {"memory": dict(db.row("SELECT * FROM memories WHERE id = ?", (memory_id,)))}


@router.delete("/memories/{memory_id}")
def remove_memory(memory_id: str) -> dict[str, Any]:
    found = db.row("SELECT * FROM memories WHERE id = ?", (memory_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Memory not found")
    memory.delete_memory(found["person_id"], memory_id)
    return {"deleted": memory_id}


# ---------------------------------------------------------------------------
# avatars
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/avatar")
def get_avatar(person_id: str) -> dict[str, Any]:
    person = _person(person_id)
    profile = pipeline.get_profile(person_id)
    model_url = None
    if person.get("avatar_model"):
        row = db.row("SELECT id FROM assets WHERE path = ?", (person["avatar_model"],))
        if row:
            model_url = f"/api/assets/{row['id']}/raw"
    return {
        "spec": profile.get("avatar") or pipeline.avatar_spec(profile),
        "importedModelUrl": model_url,
        "appearance": profile.get("appearance"),
    }


@router.post("/persons/{person_id}/avatar/rebuild")
def rebuild_avatar(person_id: str) -> dict[str, Any]:
    _person(person_id)
    job = jobs.submit(person_id, "avatar", "Rebuild avatar from photographs")
    return {"job": job}


# ---------------------------------------------------------------------------
# conversations + chat
# ---------------------------------------------------------------------------

@router.post("/persons/{person_id}/conversations")
def create_conversation(person_id: str) -> dict[str, Any]:
    _person(person_id)
    conversation = _ensure_conversation(person_id, None)
    return {"conversation": conversation, "messages": []}


@router.get("/persons/{person_id}/conversations")
def list_conversations(person_id: str) -> dict[str, Any]:
    _person(person_id)
    rows = db.rows(
        "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS messageCount "
        "FROM conversations c WHERE c.person_id = ? ORDER BY c.updated_at DESC LIMIT 50",
        (person_id,),
    )
    return {"conversations": [dict(row) for row in rows]}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> dict[str, Any]:
    conversation = _conversation(conversation_id)
    return {"conversation": conversation, "messages": _messages(conversation_id)}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict[str, Any]:
    _conversation(conversation_id)
    db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return {"deleted": conversation_id}


@router.post("/conversations/{conversation_id}/summarise")
def summarise_conversation(conversation_id: str) -> dict[str, Any]:
    conversation = _conversation(conversation_id)
    summary = memory.summarise_conversation(
        conversation_id, conversation["person_id"], resolve()
    )
    return {"summary": summary}


@router.get("/persons/{person_id}/greeting")
def greeting(person_id: str) -> dict[str, Any]:
    person = _person(person_id)
    profile = pipeline.get_profile(person_id)
    context = responder.prepare(person, profile, "hello", None)
    text = ""
    provider_label = "grounded"
    for event in responder.stream_reply(person, profile, "hey", [], resolve(), context=context):
        if event["type"] == "final":
            text = event["text"]
            provider_label = event.get("provider", "grounded")
    if not text:
        first = profile.get("identity", {}).get("firstName") or person["first_name"]
        text = f"hey. i'm {first}."
    return {"greeting": text, "provider": provider_label, "profileVersion": profile.get("generatedAt")}


def _persist_turn(person_id: str, conversation_id: str, user_text: str,
                  reply: str, meta: dict[str, Any]) -> tuple[str, str]:
    user_id = db.new_id("msg")
    assistant_id = db.new_id("msg")
    now = db.now()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, text, meta, created_at) VALUES (?, ?, 'user', ?, '{}', ?)",
            (user_id, conversation_id, user_text[:8000], now),
        )
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, text, meta, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
            (assistant_id, conversation_id, reply[:8000], json.dumps(meta, default=str), now + 0.001),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ?, title = COALESCE(NULLIF(title,'Conversation'), ?) WHERE id = ?",
            (now, user_text[:60], conversation_id),
        )
    memory.consolidate_turn(person_id, conversation_id, user_text, reply)
    if db.row("SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ?", (conversation_id,))["n"] % 24 == 0:
        memory.summarise_conversation(conversation_id, person_id, resolve())
    return user_id, assistant_id


def _history(conversation_id: str, limit: int = 12) -> list[dict[str, Any]]:
    rows = db.rows(
        "SELECT role, text FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?",
        (conversation_id, limit),
    )
    return [dict(row) for row in reversed(rows)]


@router.post("/persons/{person_id}/chat")
def chat(person_id: str, payload: ChatRequest) -> ChatResponse:
    person = _person(person_id)
    profile = pipeline.get_profile(person_id)
    conversation = _ensure_conversation(person_id, payload.conversation_id)
    provider = resolve()
    context = responder.prepare(person, profile, payload.message, conversation["id"])
    history = _history(conversation["id"])

    started = time.time()
    final: dict[str, Any] = {}
    for event in responder.stream_reply(
        person, profile, payload.message, history, provider,
        emotion=payload.emotion, context=context,
    ):
        if event["type"] == "final":
            final = event
    reply = final.get("text") or "i don't have anything to say to that."
    meta = {
        "provider": final.get("provider"),
        "model": final.get("model"),
        "memories": [m["id"] for m in final.get("memoryClaims", [])],
        "latencyMs": final.get("latencyMs"),
    }
    user_id, assistant_id = _persist_turn(person_id, conversation["id"], payload.message, reply, meta)
    db.log_usage(person_id, "chat", final.get("provider", "grounded"),
                 {"conversationId": conversation["id"]}, (time.time() - started) * 1000)
    resources.note_used("llm", final.get("model") or "")

    style = prompt.style_descriptor(profile)
    rate = ((profile.get("voice") or {}).get("syllableRate") or 4.2)
    return ChatResponse(
        conversation_id=conversation["id"],
        message_id=assistant_id,
        reply=reply,
        provider=final.get("provider", "grounded"),
        model=final.get("model", "retrieval+style"),
        grounding=final.get("memoryClaims", []),
        used_memory_ids=[m["id"] for m in final.get("memoryClaims", [])],
        latency_ms=round((time.time() - started) * 1000, 1),
        style=style,
        visemes=visemes.timeline(reply, rate),
        truncated=False,
    )


@router.post("/persons/{person_id}/chat/stream")
def chat_stream(person_id: str, payload: ChatRequest, request: Request) -> StreamingResponse:
    person = _person(person_id)
    profile = pipeline.get_profile(person_id)
    conversation = _ensure_conversation(person_id, payload.conversation_id)
    provider = resolve()
    context = responder.prepare(person, profile, payload.message, conversation["id"])
    history = _history(conversation["id"])
    rate = ((profile.get("voice") or {}).get("syllableRate") or 4.2)

    def generate() -> Iterator[str]:
        yield _sse({
            "type": "start",
            "conversationId": conversation["id"],
            "provider": provider.id if provider else "grounded",
            "model": provider.model if provider else "retrieval+style",
        })
        final: dict[str, Any] = {}
        started = time.time()
        try:
            for event in responder.stream_reply(
                person, profile, payload.message, history, provider,
                emotion=payload.emotion, context=context,
            ):
                if event["type"] == "final":
                    final = event
                    continue
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "text": str(exc)[:400]})

        reply = final.get("text") or ""
        if not reply:
            fallback = prompt.postprocess_reply(
                "i don't have anything for that.", profile
            )
            final = {"text": fallback, "provider": "grounded", "model": "retrieval+style",
                     "memoryClaims": []}
            reply = fallback
        meta = {
            "provider": final.get("provider"),
            "model": final.get("model"),
            "memories": [m["id"] for m in final.get("memoryClaims", [])],
            "latencyMs": round((time.time() - started) * 1000, 1),
        }
        _, assistant_id = _persist_turn(person_id, conversation["id"], payload.message, reply, meta)
        db.log_usage(person_id, "chat", final.get("provider", "grounded"),
                     {"conversationId": conversation["id"]}, (time.time() - started) * 1000)
        yield _sse({
            "type": "done",
            "text": reply,
            "messageId": assistant_id,
            "conversationId": conversation["id"],
            "provider": final.get("provider", "grounded"),
            "model": final.get("model", "retrieval+style"),
            "memories": final.get("memoryClaims", []),
            "intent": final.get("intent"),
            "note": final.get("note"),
            "visemes": visemes.timeline(reply, rate),
            "style": prompt.style_descriptor(profile),
            "latencyMs": round((time.time() - started) * 1000, 1),
        })

    return StreamingResponse(generate(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


# ---------------------------------------------------------------------------
# voice
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/voice")
def voice_profile(person_id: str) -> dict[str, Any]:
    _person(person_id)
    profile = pipeline.get_profile(person_id)
    rows = db.rows("SELECT * FROM voice_profiles WHERE person_id = ? ORDER BY created_at DESC", (person_id,))
    return {
        "voice": profile.get("voice"),
        "profiles": [
            {
                "id": row["id"],
                "status": row["status"],
                "provider": row["provider"],
                "createdAt": row["created_at"],
                "hasReference": bool(row["sample_path"]),
                "referenceUrl": f"/api/assets/{row['sample_asset']}/audio" if row["sample_asset"] else None,
                "stats": db.loads(row["stats"], {}),
            }
            for row in rows
        ],
        "tts": tts.capability(),
    }


@router.post("/persons/{person_id}/voice/profile")
def build_voice_profile(person_id: str, payload: VoiceProfileCreate) -> dict[str, Any]:
    _person(person_id)
    if not payload.consent:
        raise HTTPException(
            status_code=403,
            detail="Explicit consent is required before a voice profile can be built.",
        )
    asset = security.asset_or_404(payload.asset_id)
    if asset["person_id"] != person_id:
        raise HTTPException(status_code=400, detail="Asset belongs to a different person.")
    if asset["kind"] not in {"audio", "video"}:
        raise HTTPException(status_code=400, detail="Voice profiles need an audio or video asset.")
    job = jobs.submit(person_id, "audio", f"Voice profile: {asset['filename']}", asset["id"])
    return {"job": job}


@router.post("/persons/{person_id}/speak")
def speak(person_id: str, payload: SpeakRequest) -> dict[str, Any]:
    _person(person_id)
    result = tts.synthesize(person_id, payload.text, payload.emotion)
    return result


@router.get("/persons/{person_id}/voice/reference")
def voice_reference(person_id: str) -> Response:
    _person(person_id)
    path = tts.reference_sample(person_id)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="No reference recording is available.")
    return Response(content=path.read_bytes(), media_type="audio/wav")


# ---------------------------------------------------------------------------
# speech input
# ---------------------------------------------------------------------------

@router.get("/asr")
def asr_capability() -> dict[str, Any]:
    return asr.capability()


@router.post("/persons/{person_id}/transcribe")
async def transcribe(person_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    _person(person_id)
    filename = security.safe_filename(file.filename or "speech.webm")
    suffix = Path(filename).suffix.lower() or ".webm"
    if suffix not in config.ALLOWED_AUDIO:
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {suffix}")
    target_dir = config.UPLOAD_DIR / person_id / "transient"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{db.new_id('clip')}{suffix}"
    data = await file.read()
    await file.close()
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Clip exceeds 30 MB.")
    target.write_bytes(data)
    try:
        result = asr.transcribe(target)
    except Exception as exc:
        raise HTTPException(
            status_code=501,
            detail=(
                f"{exc} The client should fall back to browser speech recognition."
            ),
        )
    finally:
        target.unlink(missing_ok=True)
    return result


# ---------------------------------------------------------------------------
# fidelity
# ---------------------------------------------------------------------------

@router.get("/persons/{person_id}/fidelity")
def get_fidelity(person_id: str) -> dict[str, Any]:
    _person(person_id)
    return {"report": pipeline.latest_fidelity(person_id), "available": pipeline.latest_fidelity(person_id) is not None}


@router.post("/persons/{person_id}/fidelity")
def run_fidelity(person_id: str) -> dict[str, Any]:
    _person(person_id)
    person = _person(person_id)
    profile = pipeline.get_profile(person_id)
    provider = resolve()
    report = fidelity.report(person, profile, provider)
    db.set_setting(f"fidelity:{person_id}", json.dumps(report, default=str))
    return {"report": report}


# ---------------------------------------------------------------------------
# camera / photo probe (used by the creation wizard to preview measurements)
# ---------------------------------------------------------------------------

@router.post("/persons/{person_id}/analyze-photo")
async def analyze_photo(person_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    _person(person_id)
    filename = security.safe_filename(file.filename or "photo.jpg")
    suffix = Path(filename).suffix.lower()
    if suffix not in config.ALLOWED_IMAGE:
        raise HTTPException(status_code=415, detail=f"Unsupported image type: {suffix}")
    tmp_dir = config.UPLOAD_DIR / person_id / "transient"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    target = tmp_dir / f"{db.new_id('shot')}{suffix}"
    target.write_bytes(await file.read())
    await file.close()
    try:
        analysis = analyze_image(target, crop_dir=config.DERIVED_DIR / person_id, tag=db.new_id("cam"))
        payload = analysis.as_dict()
        crop = Path(analysis.crop_path) if analysis.crop_path else None
        if crop and crop.exists():
            payload["cropDataUrl"] = "data:image/jpeg;base64," + base64.b64encode(crop.read_bytes()).decode()
        return {"analysis": payload}
    finally:
        target.unlink(missing_ok=True)
