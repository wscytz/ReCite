"""Zotero auto-import: bring newly saved attachments into the reader (Phase 4).

Off by default and strictly opt-in. Towards Zotero it stays read-only exactly
like the manual import: it lists items through the local API and reads
attachment bytes; it never writes to Zotero or its storage.

How "new" is decided
    Switching auto-import on takes a snapshot of every attachment currently in
    the library and records those keys as *seen*. From then on an attachment is
    imported automatically only if its key was never seen and it was added or
    modified at or after the moment auto-import was switched on. So nothing
    that existed before opting in is pulled in, and deleting an imported
    document does not make it reappear.

Bounds
    A check imports at most ``MAX_IMPORTS_PER_CHECK`` attachments; the rest
    wait for the next check. A file that is not on disk yet (Zotero may still
    be downloading) is looked at a few more times and then reported as an error
    instead of being retried forever.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db, store, zotero

logger = logging.getLogger(__name__)

AUTO_KIND = "reference"
CHECK_INTERVAL_SECONDS = 20.0
FULL_SCAN_EVERY = timedelta(minutes=10)
MAX_IMPORTS_PER_CHECK = 3
MAX_UNRESOLVED_CHECKS = 5
MAX_RECORDED_ERRORS = 50

_ENABLED = "zotero.auto_import.enabled"
_ENABLED_AT = "zotero.auto_import.enabled_at"
_SEEN = "zotero.auto_import.seen"
_ERRORS = "zotero.auto_import.errors"
_RETRIES = "zotero.auto_import.retries"
_CHECKED_AT = "zotero.auto_import.checked_at"
_FULL_SCAN_AT = "zotero.auto_import.full_scan_at"
_LAST_ERROR = "zotero.auto_import.last_error"

# One import at a time, whether it comes from the endpoint or from the loop.
# Tests run several event loops in one process, so the lock is re-created
# whenever it is used from a loop other than the one it was made for.
_lock: asyncio.Lock | None = None
_lock_loop: asyncio.AbstractEventLoop | None = None


def _sync_lock() -> asyncio.Lock:
    global _lock, _lock_loop
    loop = asyncio.get_running_loop()
    if _lock is None or _lock_loop is not loop:
        _lock = asyncio.Lock()
        _lock_loop = loop
    return _lock


# --- settings ---------------------------------------------------------------


def is_enabled() -> bool:
    return db.get_setting(_ENABLED) == "1"


def _load_json(key: str, default: Any) -> Any:
    return _loads(db.get_setting(key), default)


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _store_json_if_changed(key: str, value: Any, raw_before: str | None) -> None:
    raw_after = _dumps(value)
    if raw_after != raw_before:
        db.set_setting(key, raw_after)


def _zotero_stamp(moment: datetime) -> str:
    """Zotero's own text form (``YYYY-MM-DD HH:MM:SS``, UTC), which sorts."""

    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _enabled_at() -> datetime | None:
    raw = db.get_setting(_ENABLED_AT)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _zotero_documents(*, automatic_only: bool = False) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for document in store.list_documents():
        external = document.get("external_source")
        if not isinstance(external, dict) or external.get("provider") != "zotero":
            continue
        if automatic_only and external.get("auto") is not True:
            continue
        found.append(document)
    return found


def status() -> dict[str, Any]:
    """Everything the dialog shows about auto-import; reads only."""

    enabled_at = _enabled_at()
    errors = _load_json(_ERRORS, {})
    return {
        "enabled": is_enabled(),
        "enabled_at": enabled_at.isoformat(timespec="seconds").replace("+00:00", "Z") if enabled_at else None,
        "auto_imported_count": len(_zotero_documents(automatic_only=True)),
        "errors": [{"attachment_key": key, "error": message} for key, message in errors.items()],
        "known_count": len(_load_json(_SEEN, [])),
        "checked_at": db.get_setting(_CHECKED_AT),
        "last_error": db.get_setting(_LAST_ERROR),
        "check_interval_seconds": CHECK_INTERVAL_SECONDS,
    }


# --- the one import path ----------------------------------------------------


async def _import_attachment_unlocked(
    attachment_key: str,
    *,
    kind: str = AUTO_KIND,
    automatic: bool = False,
) -> tuple[dict[str, Any], bool]:
    key = (attachment_key or "").strip()
    if not zotero.is_valid_item_key(key):
        raise zotero.ZoteroError("无效的 Zotero 附件 key。")
    if kind not in store.MATERIAL_KINDS:
        raise ValueError("资料类型必须是 textbook 或 reference。")

    existing = store.find_document_by_external_ref("zotero", key)
    if existing is not None:
        return existing, True

    data, parent_title = await zotero.fetch_attachment(key)

    display_name, fmt, raw_bytes, link_mode = await asyncio.to_thread(
        zotero.read_attachment_bytes,
        data,
        parent_title=parent_title,
    )
    try:
        detected = store.detect_format(display_name, raw_bytes)
    except store.DocumentFormatError as exc:
        raise zotero.ZoteroError(str(exc)) from exc

    external_source: dict[str, Any] = {
        "provider": "zotero",
        "attachment_key": key,
        "parent_key": str(data.get("parentItem") or "").strip() or None,
        "link_mode": link_mode,
    }
    if automatic:
        external_source["auto"] = True

    meta = await asyncio.to_thread(
        store.create_document,
        source_bytes=raw_bytes,
        name=display_name,
        kind=kind,
        fmt=detected or fmt,
        external_source=external_source,
    )
    # Imported here so that reading this module's state (the doctor, the
    # status endpoint) does not pull in the job handlers and the index.
    from . import handlers

    handlers.enqueue_parse(meta["id"])
    return meta, False


async def import_attachment(
    attachment_key: str,
    *,
    kind: str = "reference",
    automatic: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Import one Zotero attachment once, serialized with the auto-import lock.

    Raises ``zotero.ZoteroUnavailable`` / ``zotero.ZoteroError`` (both carry a
    readable reason), ``OSError`` when the copy cannot be stored, and
    ``ValueError`` for an unsupported material kind.
    """

    async with _sync_lock():
        return await _import_attachment_unlocked(attachment_key, kind=kind, automatic=automatic)


# --- switch on / off --------------------------------------------------------


async def enable() -> dict[str, Any]:
    """Switch auto-import on.

    Needs Zotero running: the attachments present right now become the
    baseline that will never be imported automatically.
    """

    async with _sync_lock():
        items = await zotero.scan_attachments()
        seen = {item["attachment_key"] for item in items}
        seen.update(
            str(document["external_source"].get("attachment_key") or "")
            for document in _zotero_documents()
        )
        seen.discard("")
        db.set_setting(_SEEN, _dumps(sorted(seen)))
        db.set_setting(_ENABLED_AT, db.utcnow())
        for key in (_ERRORS, _RETRIES, _LAST_ERROR):
            db.set_setting(key, None)
        # Written last: auto-import is never on without its baseline.
        db.set_setting(_ENABLED, "1")
        logger.info("Zotero auto-import enabled with %d known attachments", len(seen))
    return status()


async def disable() -> dict[str, Any]:
    """Switch auto-import off and forget the baseline; documents already imported stay."""

    async with _sync_lock():
        db.set_setting(_ENABLED, "0")
        for key in (_ENABLED_AT, _SEEN, _ERRORS, _RETRIES, _LAST_ERROR):
            db.set_setting(key, None)
    return status()


# --- periodic check ---------------------------------------------------------


def _is_new_enough(item: dict[str, Any], since: str) -> bool:
    """Added or modified at or after ``since``.

    Attachments without any date are treated as new: without a date there is
    nothing to go on but the baseline, which already covers the library.
    """

    newest = max(item.get("added_at") or "", item.get("modified_at") or "")
    return not newest or newest >= since


def _prune_errors(errors: dict[str, str]) -> None:
    while len(errors) > MAX_RECORDED_ERRORS:
        errors.pop(next(iter(errors)))


async def _check(now: datetime, *, force_full: bool) -> list[dict[str, Any]]:
    enabled_at = _enabled_at()
    if enabled_at is None:
        return []
    since = _zotero_stamp(enabled_at)

    last_full_scan = db.get_setting(_FULL_SCAN_AT)
    try:
        last_full = datetime.fromisoformat(last_full_scan.replace("Z", "+00:00")) if last_full_scan else None
    except ValueError:
        last_full = None
    # Early stopping relies on Zotero's sort order. A full scan now and then
    # catches anything that order might have hidden.
    full_scan = force_full or last_full is None or now - last_full >= FULL_SCAN_EVERY

    raw_seen, raw_errors, raw_retries = (db.get_setting(key) for key in (_SEEN, _ERRORS, _RETRIES))
    previous_error = db.get_setting(_LAST_ERROR)
    try:
        items = await zotero.scan_attachments(since=None if full_scan else since)
    except zotero.ZoteroError as exc:
        if previous_error != str(exc):
            db.set_setting(_LAST_ERROR, str(exc))
        return []
    if previous_error is not None:
        db.set_setting(_LAST_ERROR, None)
    if full_scan:
        db.set_setting(_FULL_SCAN_AT, db.utcnow())

    seen = set(_loads(raw_seen, []))
    errors: dict[str, str] = _loads(raw_errors, {})
    retries: dict[str, int] = _loads(raw_retries, {})
    imported_keys = {
        str(document["external_source"].get("attachment_key") or "")
        for document in _zotero_documents()
    }
    imported_keys.discard("")
    # A failure is over once the attachment made it in by hand.
    for key in [key for key in errors if key in imported_keys]:
        errors.pop(key)

    imported: list[dict[str, Any]] = []
    # Oldest first, so the reading queue follows the order things were saved in.
    for item in sorted(items, key=lambda entry: (entry.get("added_at") or "", entry.get("modified_at") or "")):
        key = str(item["attachment_key"])
        if key in imported_keys or key in seen or key in errors:
            continue
        if not _is_new_enough(item, since):
            # Only reachable on a full scan: it predates the switch-on.
            seen.add(key)
            continue
        if not item.get("resolvable"):
            count = int(retries.get(key, 0)) + 1
            if count >= MAX_UNRESOLVED_CHECKS:
                retries.pop(key, None)
                errors[key] = str(item.get("error") or "附件文件尚未就绪。")
                seen.add(key)
            else:
                retries[key] = count
            continue
        if len(imported) >= MAX_IMPORTS_PER_CHECK:
            continue  # still unseen: the next check picks it up
        try:
            meta, _already = await _import_attachment_unlocked(key, automatic=True)
        except (zotero.ZoteroError, OSError, ValueError) as exc:
            errors[key] = str(exc) or exc.__class__.__name__
            seen.add(key)
            continue
        seen.add(key)
        imported_keys.add(key)
        imported.append(meta)

    _prune_errors(errors)
    # Most checks find nothing new; only the check stamp is rewritten then.
    _store_json_if_changed(_SEEN, sorted(seen), raw_seen)
    _store_json_if_changed(_ERRORS, errors, raw_errors)
    _store_json_if_changed(_RETRIES, retries, raw_retries)
    db.set_setting(_CHECKED_AT, db.utcnow())
    if imported:
        logger.info("Zotero auto-import queued %d attachment(s)", len(imported))
    return imported


async def check_once(*, now: datetime | None = None, force_full: bool = False) -> list[dict[str, Any]]:
    """Run one check and return the documents it queued for parsing.

    A no-op while auto-import is off, and quiet when Zotero is not running
    (the reason is kept in the status for the dialog to show).
    """

    if not is_enabled():
        return []
    async with _sync_lock():
        return await _check(now or datetime.now(timezone.utc), force_full=force_full)


async def run(*, interval: float = CHECK_INTERVAL_SECONDS) -> None:
    """Background loop for the API process; returns only when cancelled."""

    while True:
        try:
            await check_once()
        except Exception:
            logger.warning("Zotero auto-import check failed", exc_info=True)
        await asyncio.sleep(interval)
