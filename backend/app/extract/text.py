"""Document text extraction with source locations.

Every returned unit keeps a human-readable location ("page 4", "paragraph 12",
"whatsapp line 338") so each extracted personality fact can be traced back to
the exact place it came from.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .. import config


@dataclass
class Unit:
    text: str
    location: str = ""
    author: str | None = None
    at: str | None = None


@dataclass
class ExtractedDoc:
    text: str = ""
    units: list[Unit] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    style: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    kind: str = "document"

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "units": [u.__dict__ for u in self.units],
            "messages": self.messages,
            "style": self.style,
            "meta": self.meta,
            "warnings": self.warnings,
            "kind": self.kind,
        }


class _TextFromHtml(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = re.sub(r"[ \t\u00a0]+", " ", raw)
        return re.sub(r"\n\s*\n\s*\n+", "\n\n", raw).strip()


def _paragraphs(text: str, prefix: str) -> list[Unit]:
    units: list[Unit] = []
    for index, block in enumerate(re.split(r"\n\s*\n", text)):
        cleaned = re.sub(r"\s+", " ", block).strip()
        if len(cleaned) < 2:
            continue
        units.append(Unit(cleaned, f"{prefix} {index + 1}"))
    if not units and text.strip():
        units.append(Unit(re.sub(r"\s+", " ", text).strip(), prefix))
    return units


def _extract_pdf(path: Path) -> ExtractedDoc:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ExtractedDoc(warnings=["pypdf is not installed; PDF text could not be read."])
    reader = PdfReader(str(path))
    units: list[Unit] = []
    parts: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            raw = page.extract_text() or ""
        except Exception as exc:  # pragma: no cover - malformed PDFs
            raw = ""
            parts.append(f"[page {number} unreadable: {exc}]")
        cleaned = re.sub(r"[ \t]+", " ", raw)
        parts.append(cleaned)
        for block in re.split(r"\n\s*\n", cleaned):
            block = re.sub(r"\s+", " ", block).strip()
            if len(block) > 2:
                units.append(Unit(block, f"page {number}"))
    meta = {}
    try:
        info = reader.metadata or {}
        meta = {
            "title": str(info.get("/Title") or ""),
            "author": str(info.get("/Author") or ""),
            "created": str(info.get("/CreationDate") or ""),
            "pages": len(reader.pages),
        }
    except Exception:
        pass
    return ExtractedDoc(text="\n\n".join(parts), units=units, meta=meta)


def _extract_docx(path: Path) -> ExtractedDoc:
    try:
        import docx
    except ImportError:
        return ExtractedDoc(warnings=["python-docx is not installed; DOCX could not be read."])
    document = docx.Document(str(path))
    units: list[Unit] = []
    lines: list[str] = []
    for index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text.strip()
        if not text:
            continue
        lines.append(text)
        units.append(Unit(re.sub(r"\s+", " ", text), f"paragraph {index}"))
    for table_index, table in enumerate(document.tables, start=1):
        for row_index, row in enumerate(table.rows, start=1):
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if len(cells) >= 2:
                text = " | ".join(cells)
                lines.append(text)
                units.append(Unit(text, f"table {table_index} row {row_index}"))
    return ExtractedDoc(text="\n".join(lines), units=units)


def _extract_csv(path: Path) -> ExtractedDoc:
    raw = path.read_text(encoding="utf-8", errors="replace")
    dialect = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.reader(io.StringIO(raw), delimiter=dialect)
    rows = list(reader)
    if not rows:
        return ExtractedDoc(warnings=["CSV file was empty."])
    header = [h.strip().lower() for h in rows[0]]
    speaker_keys = {"author", "speaker", "sender", "from", "name", "user", "role"}
    text_keys = {"text", "message", "content", "body", "msg", "line"}
    time_keys = {"time", "timestamp", "date", "datetime", "sent_at"}
    speaker_col = next((i for i, h in enumerate(header) if h in speaker_keys), None)
    text_col = next((i for i, h in enumerate(header) if h in text_keys), None)
    time_col = next((i for i, h in enumerate(header) if h in time_keys), None)
    if text_col is not None and speaker_col is not None:
        messages = []
        for index, values in enumerate(rows[1:], start=2):
            if len(values) <= max(text_col, speaker_col):
                continue
            messages.append({
                "author": values[speaker_col].strip(),
                "text": values[text_col].strip(),
                "at": values[time_col].strip() if time_col is not None and len(values) > time_col else None,
                "location": f"row {index}",
            })
        return ExtractedDoc(messages=messages, kind="chat", meta={"columns": header})
    units = [
        Unit(" | ".join(cell.strip() for cell in values), f"row {index}")
        for index, values in enumerate(rows[1:], start=2)
        if any(cell.strip() for cell in values)
    ]
    return ExtractedDoc(
        text="\n".join(u.text for u in units),
        units=units,
        meta={"columns": header, "rows": len(units)},
    )


def _walk_json(node: Any, out: list[Unit], pointer: str = "$", depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(node, str):
        cleaned = node.strip()
        if len(cleaned) > 2:
            out.append(Unit(cleaned, pointer))
    elif isinstance(node, dict):
        for key, value in node.items():
            _walk_json(value, out, f"{pointer}.{key}", depth + 1)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _walk_json(value, out, f"{pointer}[{index}]", depth + 1)


def _json_messages(data: Any) -> list[dict[str, Any]]:
    candidates: list[Any] = []
    if isinstance(data, list):
        candidates = data
    elif isinstance(data, dict):
        for key in ("messages", "conversation", "chat", "chats", "items", "data"):
            value = data.get(key)
            if isinstance(value, list):
                candidates = value
                break
    messages = []
    for index, item in enumerate(candidates):
        if not isinstance(item, dict):
            continue
        author = item.get("author") or item.get("from") or item.get("sender") or item.get("role") or item.get("name")
        text = item.get("text") or item.get("content") or item.get("message") or item.get("body")
        if isinstance(text, (dict, list)):
            continue
        if not isinstance(author, str) or not isinstance(text, str) or not text.strip():
            continue
        messages.append({
            "author": author.strip(),
            "text": text.strip(),
            "at": str(item.get("timestamp") or item.get("time") or item.get("date") or "") or None,
            "location": f"messages[{index}]",
        })
    return messages if len(messages) >= 3 else []


def _extract_json(path: Path) -> ExtractedDoc:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return ExtractedDoc(
            text=raw[:200_000],
            units=_paragraphs(raw, "line"),
            warnings=[f"JSON could not be parsed ({exc}); treated as plain text."],
        )
    messages = _json_messages(data)
    if messages:
        return ExtractedDoc(messages=messages, kind="chat")
    units: list[Unit] = []
    _walk_json(data, units)
    return ExtractedDoc(text="\n".join(u.text for u in units), units=units)


def _extract_eml(path: Path) -> ExtractedDoc:
    import email
    from email import policy

    with path.open("rb") as handle:
        message = email.message_from_binary_file(handle, policy=policy.default)
    body_parts: list[str] = []
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body_parts.append(part.get_content())
                except Exception:
                    continue
    else:
        try:
            body_parts.append(message.get_content())
        except Exception:
            pass
    body = "\n".join(body_parts).strip()
    meta = {
        "from": str(message.get("From", "")),
        "to": str(message.get("To", "")),
        "subject": str(message.get("Subject", "")),
        "date": str(message.get("Date", "")),
    }
    header = f"Subject: {meta['subject']}\nFrom: {meta['from']}\nTo: {meta['to']}\nDate: {meta['date']}\n\n"
    units = [Unit(f"{key}: {value}", "headers") for key, value in meta.items() if value]
    units += _paragraphs(body, "body paragraph")
    return ExtractedDoc(text=header + body, units=units, meta=meta)


def _extract_transcript(path: Path) -> ExtractedDoc:
    raw = path.read_text(encoding="utf-8", errors="replace")
    units: list[Unit] = []
    # WebVTT / SRT cue blocks
    for block in re.split(r"\n\s*\n", raw):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        stamp = next((line for line in lines if re.search(r"\d{2}:\d{2}:\d{2}", line)), "")
        text = " ".join(line for line in lines if line != stamp and not line.isdigit())
        if text:
            units.append(Unit(text, stamp or "cue"))
    if not units:
        units = _paragraphs(raw, "line")
    return ExtractedDoc(text="\n".join(u.text for u in units), units=units, meta={"format": "transcript"})


def extract_document(path: Path) -> ExtractedDoc:
    suffix = path.suffix.lower()
    if suffix not in config.ALLOWED_DOC:
        return ExtractedDoc(warnings=[f"Unsupported document type: {suffix}"])
    if suffix == ".pdf":
        doc = _extract_pdf(path)
    elif suffix in {".docx", ".doc"}:
        doc = _extract_docx(path)
    elif suffix in {".csv", ".tsv"}:
        doc = _extract_csv(path)
    elif suffix == ".json":
        doc = _extract_json(path)
    elif suffix == ".eml":
        doc = _extract_eml(path)
    elif suffix in {".html", ".htm"}:
        parser = _TextFromHtml()
        parser.feed(path.read_text(encoding="utf-8", errors="replace"))
        text = parser.text()
        doc = ExtractedDoc(text=text, units=_paragraphs(text, "block"))
    elif suffix in {".vtt", ".srt"}:
        doc = _extract_transcript(path)
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
        # A plain .txt export may still be a WhatsApp / messaging archive.
        from . import chats as chat_parser  # local import avoids a cycle

        parsed = chat_parser.parse_whatsapp(text)
        if len(parsed) >= 3:
            doc = ExtractedDoc(
                messages=parsed,
                kind="chat",
                text="\n".join(f"{m['author']}: {m['text']}" for m in parsed),
                meta={"format": "messaging-export"},
            )
        else:
            doc = ExtractedDoc(text=text, units=_paragraphs(text, "paragraph"))

    doc.meta.setdefault("bytes", path.stat().st_size)
    doc.meta.setdefault("suffix", suffix)
    if not doc.text and doc.units:
        doc.text = "\n".join(u.text for u in doc.units)
    if not doc.units and doc.text:
        doc.units = _paragraphs(doc.text, "paragraph")
    doc.meta["chars"] = len(doc.text)
    return doc
