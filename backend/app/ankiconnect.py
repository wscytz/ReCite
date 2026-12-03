"""AnkiConnect manual card push bridge (Phase 4).

Strictly explicit, local-only, and additive:
- Talks only to a loopback AnkiConnect endpoint (default ``http://127.0.0.1:8765``).
- Executes ONLY on explicit user push; never runs background sync and never
  modifies local FSRS review logs or card status.
- Deduplicates notes via a per-card tag ``jsr::card::<card_id>``: re-pushing
  updates existing note fields instead of creating duplicates.
"""

from __future__ import annotations

import html
import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from . import zotero

DEFAULT_URL = "http://127.0.0.1:8765"
DEFAULT_DECK = "Just a Simple Reader"
# The bridge owns its note type so it never depends on the collection's locale:
# a zh-CN collection has 问答题/正面/背面, not Basic/Front/Back. A configured
# existing note type is mapped by field order instead.
DEFAULT_NOTE_TYPE = "Just a Simple Reader"
NOTE_FRONT_FIELD = "Front"
NOTE_BACK_FIELD = "Back"
ANKICONNECT_VERSION = 6
PROBE_TIMEOUT_SECONDS = 1.5
REQUEST_TIMEOUT_SECONDS = 10.0

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "host.docker.internal"})


class AnkiConnectError(RuntimeError):
    """Readable error from AnkiConnect."""


class AnkiConnectUnavailable(AnkiConnectError):
    """AnkiConnect is not running or unreachable."""


@dataclass(frozen=True, slots=True)
class AnkiConnectConfig:
    url: str
    key: str
    default_deck: str
    note_type: str


def _validate_loopback_url(raw_url: str) -> str:
    url = (raw_url or DEFAULT_URL).strip().rstrip("/")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _ALLOWED_HOSTS:
        raise AnkiConnectError(
            "AnkiConnect 桥接只允许本机地址（127.0.0.1 / localhost），不支持远程端点。"
        )
    if parsed.username or parsed.password:
        raise AnkiConnectError("AnkiConnect 地址不应包含凭据。")
    return url


def settings() -> AnkiConnectConfig:
    return AnkiConnectConfig(
        url=_validate_loopback_url(os.getenv("ANKI_CONNECT_URL", DEFAULT_URL)),
        key=os.getenv("ANKI_CONNECT_KEY", "").strip(),
        default_deck=os.getenv("ANKI_DEFAULT_DECK", DEFAULT_DECK).strip() or DEFAULT_DECK,
        note_type=os.getenv("ANKI_NOTE_TYPE", "").strip() or DEFAULT_NOTE_TYPE,
    )


def describe() -> dict[str, Any]:
    try:
        cfg = settings()
    except AnkiConnectError as exc:
        return {
            "configured_valid": False,
            "url": os.getenv("ANKI_CONNECT_URL", DEFAULT_URL).strip(),
            "default_deck": DEFAULT_DECK,
            "note_type": os.getenv("ANKI_NOTE_TYPE", "").strip() or DEFAULT_NOTE_TYPE,
            "has_key": bool(os.getenv("ANKI_CONNECT_KEY", "").strip()),
            "reason": str(exc),
        }
    return {
        "configured_valid": True,
        "url": cfg.url,
        "default_deck": cfg.default_deck,
        "note_type": cfg.note_type,
        "has_key": bool(cfg.key),
        "reason": None,
    }


async def invoke(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    config: AnkiConnectConfig | None = None,
    client: httpx.AsyncClient | None = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> Any:
    cfg = config or settings()
    payload: dict[str, Any] = {
        "action": action,
        "version": ANKICONNECT_VERSION,
    }
    if params is not None:
        payload["params"] = params
    if cfg.key:
        payload["key"] = cfg.key

    own_client = client is None
    active_client = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await active_client.post(cfg.url, json=payload)
        response.raise_for_status()
        body = response.json()
    except httpx.HTTPStatusError as exc:
        raise AnkiConnectUnavailable(
            f"AnkiConnect 返回 HTTP {exc.response.status_code}。"
        ) from exc
    except httpx.HTTPError as exc:
        raise AnkiConnectUnavailable(
            f"未连接到本机 AnkiConnect（{cfg.url}）。请打开 Anki 并确认已安装 AnkiConnect 插件（2055492159）。"
        ) from exc
    except ValueError as exc:
        raise AnkiConnectError("AnkiConnect 返回了无法解析的 JSON。") from exc
    finally:
        if own_client:
            await active_client.aclose()

    if not isinstance(body, dict) or "error" not in body or "result" not in body:
        raise AnkiConnectError("AnkiConnect 响应格式异常。")
    if body["error"] is not None:
        raise AnkiConnectError(f"AnkiConnect 报错：{body['error']}")
    return body["result"]


async def probe(
    *,
    config: AnkiConnectConfig | None = None,
    timeout: float = PROBE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    try:
        cfg = config or settings()
    except AnkiConnectError as exc:
        return {
            "available": False,
            "url": os.getenv("ANKI_CONNECT_URL", DEFAULT_URL).strip(),
            "version": None,
            "decks": [],
            "default_deck": DEFAULT_DECK,
            "note_type": os.getenv("ANKI_NOTE_TYPE", "").strip() or DEFAULT_NOTE_TYPE,
            "reason": str(exc),
        }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            version = await invoke("version", config=cfg, client=client, timeout=timeout)
            decks = await invoke("deckNames", config=cfg, client=client, timeout=timeout)
    except AnkiConnectError as exc:
        return {
            "available": False,
            "url": cfg.url,
            "version": None,
            "decks": [],
            "default_deck": cfg.default_deck,
            "note_type": cfg.note_type,
            "reason": str(exc),
        }

    deck_list = [str(name) for name in decks] if isinstance(decks, list) else []
    return {
        "available": True,
        "url": cfg.url,
        "version": int(version) if isinstance(version, int) else version,
        "decks": deck_list,
        "default_deck": cfg.default_deck,
        "note_type": cfg.note_type,
        "reason": None,
    }


def _to_html(text: str) -> str:
    return html.escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def format_note_fields(
    card: dict[str, Any],
    *,
    zotero_keys_by_doc: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Format Front and Back HTML safely (strict HTML escaping)."""

    front = _to_html(str(card.get("front") or ""))
    back = _to_html(str(card.get("back") or ""))

    source = card.get("source") if isinstance(card.get("source"), dict) else {}
    doc_name = str(source.get("doc_name") or "").strip()
    doc_id = str(source.get("doc_id") or "").strip()
    page = source.get("page")

    footer_parts: list[str] = []
    if doc_name:
        label = doc_name
        if isinstance(page, int) and page >= 1:
            label += f" · 第 {page} 页"
        footer_parts.append(html.escape(label))
    elif source.get("session_id"):
        footer_parts.append("来自深学会话")

    attachment_key = (zotero_keys_by_doc or {}).get(doc_id)
    if attachment_key and zotero.is_valid_item_key(attachment_key):
        href = zotero.open_pdf_url(attachment_key, page if isinstance(page, int) else None)
        footer_parts.append(f'<a href="{html.escape(href, quote=True)}">在 Zotero 打开</a>')

    if footer_parts:
        back = (
            f"{back}<hr>"
            f'<div style="font-size:12px;color:#6f6f6a;">来源：{" · ".join(footer_parts)}</div>'
        )
    return front, back


def card_sync_tag(card_id: str) -> str:
    cleaned = "".join(ch for ch in str(card_id) if ch.isalnum() or ch in {"_", "-"})
    return f"jsr::card::{cleaned}"


def _field_names(value: Any) -> list[str]:
    return [str(name) for name in value] if isinstance(value, list) else []


async def resolve_note_model(
    note_type: str | None = None,
    *,
    config: AnkiConnectConfig | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[str, str, str]:
    """Return ``(model, front_field, back_field)`` for the note type to write.

    The bridge creates its own note type on first use, so it works on any
    collection locale: a zh-CN collection has ``问答题`` / ``正面`` / ``背面``,
    never ``Basic`` / ``Front`` / ``Back``. A configured existing note type is
    mapped by field order (first two fields = front, back).
    """

    cfg = config or settings()
    target = (note_type or cfg.note_type).strip() or cfg.note_type
    active_client = client or httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        models = _field_names(await invoke("modelNames", config=cfg, client=active_client))
        if target not in models:
            await invoke(
                "createModel",
                {
                    "modelName": target,
                    "inOrderFields": [NOTE_FRONT_FIELD, NOTE_BACK_FIELD],
                    "cardTemplates": [
                        {
                            "Name": "Card 1",
                            "Front": f"{{{{{NOTE_FRONT_FIELD}}}}}",
                            "Back": f"{{{{FrontSide}}}}<hr id=answer>{{{{{NOTE_BACK_FIELD}}}}}",
                        }
                    ],
                },
                config=cfg,
                client=active_client,
            )
        fields = _field_names(
            await invoke("modelFieldNames", {"modelName": target}, config=cfg, client=active_client)
        )
    finally:
        if client is None:
            await active_client.aclose()

    if NOTE_FRONT_FIELD in fields and NOTE_BACK_FIELD in fields:
        return target, NOTE_FRONT_FIELD, NOTE_BACK_FIELD
    if len(fields) >= 2:
        return target, fields[0], fields[1]
    raise AnkiConnectError(
        f"笔记类型「{target}」缺少可用的正反面字段，请在 Anki 中检查该笔记类型（或用 ANKI_NOTE_TYPE 指定其他类型）。"
    )


async def push_cards(
    card_list: list[dict[str, Any]],
    *,
    deck_name: str | None = None,
    model_name: str | None = None,
    zotero_keys_by_doc: dict[str, str] | None = None,
    config: AnkiConnectConfig | None = None,
) -> dict[str, Any]:
    """Manually push cards into Anki via AnkiConnect (idempotent by card tag)."""

    cfg = config or settings()
    target_deck = (deck_name or cfg.default_deck).strip() or cfg.default_deck
    target_model = (model_name or cfg.note_type).strip() or cfg.note_type

    created = 0
    updated = 0
    skipped = 0
    failed = 0
    errors: list[str] = []

    if not card_list:
        return {
            "deck": target_deck,
            "created": 0,
            "updated": 0,
            "skipped": 0,
            "failed": 0,
            "errors": [],
        }

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        await invoke("createDeck", {"deck": target_deck}, config=cfg, client=client)
        model, front_field, back_field = await resolve_note_model(
            target_model, config=cfg, client=client
        )

        for card in card_list:
            card_id = str(card.get("id") or "").strip()
            front_raw = str(card.get("front") or "").strip()
            back_raw = str(card.get("back") or "").strip()
            if not card_id or not front_raw or not back_raw:
                skipped += 1
                continue

            front_html, back_html = format_note_fields(
                card, zotero_keys_by_doc=zotero_keys_by_doc
            )
            tag = card_sync_tag(card_id)
            try:
                existing = await invoke(
                    "findNotes",
                    {"query": f'tag:"{tag}"'},
                    config=cfg,
                    client=client,
                )
                if isinstance(existing, list) and existing:
                    note_id = existing[0]
                    # updateNoteFields only rewrites fields; move the cards when
                    # the requested deck changed, or the result would lie.
                    info = await invoke(
                        "notesInfo", {"notes": [note_id]}, config=cfg, client=client
                    )
                    card_ids = [
                        card_id
                        for entry in (info if isinstance(info, list) else [])
                        if isinstance(entry, dict)
                        for card_id in (entry.get("cards") or [])
                    ]
                    if card_ids:
                        await invoke(
                            "changeDeck",
                            {"cards": card_ids, "deck": target_deck},
                            config=cfg,
                            client=client,
                        )
                    await invoke(
                        "updateNoteFields",
                        {
                            "note": {
                                "id": note_id,
                                "fields": {front_field: front_html, back_field: back_html},
                            }
                        },
                        config=cfg,
                        client=client,
                    )
                    updated += 1
                else:
                    await invoke(
                        "addNote",
                        {
                            "note": {
                                "deckName": target_deck,
                                "modelName": model,
                                "fields": {front_field: front_html, back_field: back_html},
                                "options": {
                                    "allowDuplicate": False,
                                    "duplicateScope": "deck",
                                },
                                "tags": [
                                    "justasimple-reader",
                                    str(card.get("status") or "active"),
                                    tag,
                                ],
                            }
                        },
                        config=cfg,
                        client=client,
                    )
                    created += 1
            except AnkiConnectError as exc:
                failed += 1
                if len(errors) < 20:
                    errors.append(f"{card_id}: {exc}")

    return {
        "deck": target_deck,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "errors": errors,
    }


__all__ = [
    "ANKICONNECT_VERSION",
    "AnkiConnectConfig",
    "AnkiConnectError",
    "AnkiConnectUnavailable",
    "DEFAULT_DECK",
    "DEFAULT_NOTE_TYPE",
    "DEFAULT_URL",
    "NOTE_BACK_FIELD",
    "NOTE_FRONT_FIELD",
    "card_sync_tag",
    "describe",
    "format_note_fields",
    "invoke",
    "probe",
    "push_cards",
    "resolve_note_model",
    "settings",
]
