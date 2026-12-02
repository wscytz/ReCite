"""Podcast episodes: persistence and the worker-side generation pipeline."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from . import db, paths, podcast, store

logger = logging.getLogger(__name__)

AUDIO_DIR = "podcasts"
DEFAULT_TITLE = "未命名播客"
STATUSES = ("queued", "generating", "ready", "failed")
_ID_RE = re.compile(r"^[a-f0-9]{12}$")


class PodcastNotFound(Exception):
    pass


class PodcastError(RuntimeError):
    pass


def is_valid_id(podcast_id: str) -> bool:
    return bool(_ID_RE.fullmatch(str(podcast_id or "")))


# --- persistence ------------------------------------------------------------


def create_podcast(doc_ids: list[str], *, title: str | None = None, focus: str = "") -> dict[str, Any]:
    podcast_id = uuid4().hex[:12]
    now = db.utcnow()
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO podcasts (id, title, doc_ids_json, focus, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'queued', ?, ?)",
            (
                podcast_id,
                _title(title),
                json.dumps(doc_ids, ensure_ascii=False, separators=(",", ":")),
                focus.strip()[:500],
                now,
                now,
            ),
        )
    return load_podcast(podcast_id)


def list_podcasts() -> list[dict[str, Any]]:
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT id, title, doc_ids_json, focus, status, audio_path, error, duration_ms,"
            " created_at, updated_at FROM podcasts ORDER BY created_at DESC, id"
        ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "doc_ids": _load_list(row["doc_ids_json"]),
            "focus": str(row["focus"]),
            "status": str(row["status"]),
            "error": row["error"],
            "duration_ms": int(row["duration_ms"]),
            "audio_available": bool(row["audio_path"]) and _audio_file_for(str(row["audio_path"])).is_file(),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    ]


def load_podcast(podcast_id: str) -> dict[str, Any]:
    if not is_valid_id(podcast_id):
        raise PodcastNotFound(podcast_id)
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM podcasts WHERE id = ?", (podcast_id,)).fetchone()
    if row is None:
        raise PodcastNotFound(podcast_id)
    audio_path = str(row["audio_path"]) if row["audio_path"] else None
    return {
        "id": str(row["id"]),
        "title": str(row["title"]),
        "doc_ids": _load_list(row["doc_ids_json"]),
        "focus": str(row["focus"]),
        "status": str(row["status"]),
        "script": _load_object(row["script_json"]),
        "timeline": _load_list(row["timeline_json"]),
        "audio_available": bool(audio_path) and _audio_file_for(audio_path).is_file(),
        "duration_ms": int(row["duration_ms"]),
        "error": row["error"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def retry_podcast(podcast_id: str) -> dict[str, Any]:
    record = load_podcast(podcast_id)
    if record["status"] == "generating":
        raise PodcastError("这期播客正在生成中。")
    _delete_audio(podcast_id)
    with db.transaction() as connection:
        connection.execute(
            "UPDATE podcasts SET status = 'queued', error = NULL, audio_path = NULL, duration_ms = 0,"
            " updated_at = ? WHERE id = ?",
            (db.utcnow(), podcast_id),
        )
    return load_podcast(podcast_id)


def delete_podcast(podcast_id: str) -> bool:
    if not is_valid_id(podcast_id):
        return False
    _delete_audio(podcast_id)
    with db.transaction() as connection:
        cursor = connection.execute("DELETE FROM podcasts WHERE id = ?", (podcast_id,))
    return cursor.rowcount > 0


def audio_file(podcast_id: str) -> Path:
    record = load_podcast(podcast_id)
    if not record["audio_available"]:
        raise PodcastNotFound(podcast_id)
    with db.connect() as connection:
        row = connection.execute("SELECT audio_path FROM podcasts WHERE id = ?", (podcast_id,)).fetchone()
    if row is None or not row["audio_path"]:
        raise PodcastNotFound(podcast_id)
    path = _audio_file_for(str(row["audio_path"]))
    if not path.is_file():
        raise PodcastNotFound(podcast_id)
    return path


# --- generation -------------------------------------------------------------


def generate(podcast_id: str, report: Callable[..., None]) -> None:
    record = load_podcast(podcast_id)
    settings = podcast.tts_settings()
    config = podcast.script_config()
    description = podcast.describe()
    if not description["available"] or settings is None or config is None:
        _fail(podcast_id, str(description["reason"] or "播客生成未配置。"))
        raise PodcastError(str(description["reason"] or "播客生成未配置。"))

    doc_ids = [str(doc_id) for doc_id in record["doc_ids"]]
    if not doc_ids:
        _fail(podcast_id, "没有选择资料。")
        raise PodcastError("没有选择资料。")
    documents = []
    for doc_id in doc_ids:
        document = store.load_document_safe(doc_id)
        if document is None:
            _fail(podcast_id, "所选资料已被移除。")
            raise PodcastError("所选资料已被移除。")
        if document["status"] != "ready":
            _fail(podcast_id, "所选资料尚未解析完成。")
            raise PodcastError("所选资料尚未解析完成。")
        documents.append((str(document["name"]), store.load_chunks(doc_id)))

    source = podcast.source_text(documents)
    if not source.strip():
        _fail(podcast_id, "所选资料没有可用的文字内容。")
        raise PodcastError("所选资料没有可用的文字内容。")

    _update(podcast_id, status="generating", error=None, audio_path=None, duration_ms=0)
    _delete_audio(podcast_id)
    report(progress=5)

    try:
        script = podcast.write_script(config, source, record["focus"])
        report(progress=10)
        title = record["title"] if record["title"] != DEFAULT_TITLE else script["title"]
        _update(
            podcast_id,
            title=title[:120],
            script=script,
            status="generating",
        )

        def progress(done: int, total: int) -> None:
            report(progress=10 + int(80 * done / max(1, total)))

        target = _audio_file_for(f"{AUDIO_DIR}/{podcast_id}.mp3")
        timeline, duration = podcast.build_audio(settings, script, target, on_progress=progress)
        report(progress=95)
        _update(
            podcast_id,
            status="ready",
            timeline=timeline,
            audio_path=f"{AUDIO_DIR}/{podcast_id}.mp3",
            duration_ms=duration,
            error=None,
        )
        report(progress=100)
    except Exception as exc:
        message = podcast.safe_audio_error(exc, settings)
        message = message.replace(config.api_key, "***") if config.api_key else message
        _delete_audio(podcast_id)
        _fail(podcast_id, message)
        raise PodcastError(message) from exc


def _update(podcast_id: str, **fields: Any) -> None:
    columns: dict[str, Any] = {}
    for key, value in fields.items():
        if key in {"title", "status", "error", "audio_path", "duration_ms"}:
            columns[key] = value
        elif key == "script":
            columns["script_json"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        elif key == "timeline":
            columns["timeline_json"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if not columns:
        return
    columns["updated_at"] = db.utcnow()
    assignments = ", ".join(f"{column} = ?" for column in columns)
    with db.transaction() as connection:
        connection.execute(
            f"UPDATE podcasts SET {assignments} WHERE id = ?",
            (*columns.values(), podcast_id),
        )


def _fail(podcast_id: str, message: str) -> None:
    _update(podcast_id, status="failed", error=message[:600], audio_path=None, duration_ms=0)


def _title(value: str | None) -> str:
    title = " ".join(str(value or "").split()).strip()
    return (title or DEFAULT_TITLE)[:120]


def _audio_file_for(relative: str) -> Path:
    path = (paths.DATA_DIR / relative).resolve()
    root = (paths.DATA_DIR / AUDIO_DIR).resolve()
    if root not in path.parents and path != root:
        raise PodcastNotFound(relative)
    return path


def _delete_audio(podcast_id: str) -> None:
    if not is_valid_id(podcast_id):
        return
    path = _audio_file_for(f"{AUDIO_DIR}/{podcast_id}.mp3")
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not delete podcast audio %s", path)


def _load_list(raw: Any) -> list[Any]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _load_object(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


__all__ = [
    "DEFAULT_TITLE",
    "PodcastError",
    "PodcastNotFound",
    "audio_file",
    "create_podcast",
    "delete_podcast",
    "generate",
    "is_valid_id",
    "list_podcasts",
    "load_podcast",
    "retry_podcast",
]
