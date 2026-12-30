"""SQLite persistence: schema, migrations and small query helpers.

One local database holds every digital human, the evidence extracted from the
material you uploaded, the vector index built from it, conversations and voice
profiles. Everything is on disk under `backend/data`, so closing the app and
reopening it keeps identity and memory intact.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from .config import DB_PATH, ensure_dirs

_local = threading.local()
_write_lock = threading.Lock()

SCHEMA_VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    first_name    TEXT NOT NULL,
    pronouns      TEXT DEFAULT 'they',
    description   TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'draft',
    hardware_profile TEXT DEFAULT 'auto',
    avatar_model  TEXT,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS consents (
    id          TEXT PRIMARY KEY,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    statement   TEXT NOT NULL,
    granted_by  TEXT NOT NULL,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id          TEXT PRIMARY KEY,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    filename    TEXT NOT NULL,
    mime        TEXT NOT NULL,
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    path        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'stored',
    meta        TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_person ON assets(person_id);

CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    asset_id    TEXT,
    kind        TEXT NOT NULL,
    label       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    progress    REAL NOT NULL DEFAULT 0,
    stage       TEXT NOT NULL DEFAULT 'queued',
    detail      TEXT NOT NULL DEFAULT '',
    error       TEXT,
    attempts    INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_person ON jobs(person_id, created_at DESC);

CREATE TABLE IF NOT EXISTS evidence (
    id            TEXT PRIMARY KEY,
    person_id     TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    category      TEXT NOT NULL,
    fact          TEXT NOT NULL,
    excerpt       TEXT DEFAULT '',
    source_asset  TEXT,
    source_label  TEXT DEFAULT '',
    location      TEXT DEFAULT '',
    confidence    REAL NOT NULL DEFAULT 0.6,
    basis         TEXT NOT NULL DEFAULT 'explicit',
    occurred_at   TEXT,
    extractor     TEXT NOT NULL DEFAULT 'heuristic',
    created_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_person ON evidence(person_id, category);

CREATE TABLE IF NOT EXISTS memories (
    id          TEXT PRIMARY KEY,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'fact',
    text        TEXT NOT NULL,
    importance  REAL NOT NULL DEFAULT 0.5,
    source      TEXT NOT NULL DEFAULT 'document',
    evidence_id TEXT,
    conversation_id TEXT,
    meta        TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL,
    last_used   REAL
);
CREATE INDEX IF NOT EXISTS idx_memories_person ON memories(person_id, created_at DESC);

CREATE TABLE IF NOT EXISTS embeddings (
    owner_type  TEXT NOT NULL,
    owner_id    TEXT NOT NULL,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    model       TEXT NOT NULL,
    dim         INTEGER NOT NULL,
    vector      BLOB NOT NULL,
    PRIMARY KEY (owner_type, owner_id)
);
CREATE INDEX IF NOT EXISTS idx_embeddings_person ON embeddings(person_id, owner_type);

CREATE TABLE IF NOT EXISTS profiles (
    person_id  TEXT PRIMARY KEY REFERENCES persons(id) ON DELETE CASCADE,
    data       TEXT NOT NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id         TEXT PRIMARY KEY,
    person_id  TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    title      TEXT NOT NULL DEFAULT 'Conversation',
    summary    TEXT NOT NULL DEFAULT '',
    started_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conversations_person ON conversations(person_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL,
    text            TEXT NOT NULL,
    meta            TEXT NOT NULL DEFAULT '{}',
    created_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS voice_profiles (
    id          TEXT PRIMARY KEY,
    person_id   TEXT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    provider    TEXT NOT NULL,
    status      TEXT NOT NULL,
    stats       TEXT NOT NULL DEFAULT '{}',
    embedding   BLOB,
    sample_path TEXT,
    sample_asset TEXT,
    consent     INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_voice_person ON voice_profiles(person_id, created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_log (
    id         TEXT PRIMARY KEY,
    person_id  TEXT,
    kind       TEXT NOT NULL,
    provider   TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '{}',
    ms         REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def connection() -> sqlite3.Connection:
    """Thread-local connection; FastAPI runs sync handlers on a worker pool."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = connection()
    with _write_lock:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def init_db() -> None:
    ensure_dirs()
    conn = connection()
    conn.executescript(SCHEMA)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    conn.commit()


def rows(sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    return connection().execute(sql, params).fetchall()


def row(sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
    return connection().execute(sql, params).fetchone()


def execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    with transaction() as conn:
        conn.execute(sql, params)


def insert(table: str, data: dict[str, Any]) -> None:
    keys = list(data)
    placeholders = ", ".join("?" for _ in keys)
    sql = f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({placeholders})"
    with transaction() as conn:
        conn.execute(sql, tuple(_adapt(data[k]) for k in keys))


def update(table: str, row_id: str, data: dict[str, Any], key: str = "id") -> None:
    if not data:
        return
    assignments = ", ".join(f"{k} = ?" for k in data)
    sql = f"UPDATE {table} SET {assignments} WHERE {key} = ?"
    with transaction() as conn:
        conn.execute(sql, tuple(_adapt(v) for v in data.values()) + (row_id,))


def _adapt(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return int(value)
    return value


def loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default if default is not None else {}
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default if default is not None else {}


def now() -> float:
    return time.time()


def get_setting(key: str, default: str = "") -> str:
    found = row("SELECT value FROM settings WHERE key = ?", (key,))
    return found["value"] if found else default


def set_setting(key: str, value: str) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def log_usage(person_id: str | None, kind: str, provider: str, detail: dict, ms: float) -> None:
    insert(
        "usage_log",
        {
            "id": new_id("use"),
            "person_id": person_id,
            "kind": kind,
            "provider": provider,
            "detail": json.dumps(detail),
            "ms": ms,
            "created_at": now(),
        },
    )
