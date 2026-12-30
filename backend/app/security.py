"""Access control, path safety and consent gating."""

from __future__ import annotations

import hmac
import re
from pathlib import Path

from fastapi import Header, HTTPException, Query

from . import config, db


def require_token(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> None:
    """Optional shared-secret gate. Inactive unless PERSONA_ACCESS_TOKEN is set."""
    expected = config.ACCESS_TOKEN
    if not expected:
        return
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    elif token:
        supplied = token.strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="A valid PERSONA_ACCESS_TOKEN is required.")


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, fallback: str = "upload") -> str:
    cleaned = _SAFE.sub("_", Path(name or fallback).name).strip("._")
    if not cleaned:
        cleaned = fallback
    return cleaned[:160]


def person_or_404(person_id: str) -> dict:
    found = db.row("SELECT * FROM persons WHERE id = ?", (person_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Digital human not found")
    return dict(found)


def require_consent(person_id: str, kind: str | None = None) -> None:
    """A digital human cannot be built or spoken to without a recorded consent attestation."""
    if kind:
        found = db.row(
            "SELECT id FROM consents WHERE person_id = ? AND (kind = ? OR kind = 'all') LIMIT 1",
            (person_id, kind),
        )
    else:
        found = db.row("SELECT id FROM consents WHERE person_id = ? LIMIT 1", (person_id,))
    if not found:
        raise HTTPException(
            status_code=403,
            detail=(
                "Consent attestation missing. Record the subject's authorization "
                "(POST /consent) before processing or cloning their data."
            ),
        )


def asset_or_404(asset_id: str) -> dict:
    found = db.row("SELECT * FROM assets WHERE id = ?", (asset_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Asset not found")
    return dict(found)


def asset_path(asset: dict) -> Path:
    path = Path(asset["path"]).resolve()
    uploads = config.UPLOAD_DIR.resolve()
    if uploads not in path.parents and path != uploads:
        raise HTTPException(status_code=400, detail="Asset path escapes the upload directory")
    return path
