"""Zotero local API bridge (Phase 4).

Strictly local and read-only toward Zotero:
- Talks only to a loopback Zotero local API (default ``http://127.0.0.1:23119``),
  never introduces a remote Zotero API key.
- Supports both ``imported_file`` (inside ``<data_dir>/storage/<key>/``) and
  ``linked_file`` (including ``attachments:`` relative paths resolved against
  ``ZOTERO_LINKED_ATTACHMENT_BASE_DIR``).
- Enforces root-directory containment after symlink resolution; never copies,
  moves, or modifies files in Zotero's storage or linked folders.
- Always builds ``zotero://open-pdf/library/items/{attachmentKey}?page={n}``
  with the attachment's own key, never the parent item's key.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "http://127.0.0.1:23119"
DEFAULT_DATA_DIR = Path.home() / "Zotero"
PROBE_TIMEOUT_SECONDS = 1.5
REQUEST_TIMEOUT_SECONDS = 8.0
MAX_IMPORT_BYTES = 60 * 1024 * 1024

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "host.docker.internal"})
_ITEM_KEY_RE = re.compile(r"^[A-Za-z0-9]{8}$")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_PDF_TYPES = frozenset({"application/pdf"})
_EPUB_TYPES = frozenset({"application/epub+zip"})
# Both are stored copies under storage/<attachmentKey>/: imported_file is a
# plain file import, imported_url is a browser "save to Zotero" snapshot.
_STORED_LINK_MODES = frozenset({"imported_file", "imported_url"})
_SCAN_PAGE = 100
_MAX_SCAN_ITEMS = 2000


class ZoteroError(RuntimeError):
    """Readable, user-facing failure from the Zotero local bridge."""


class ZoteroUnavailable(ZoteroError):
    """Zotero local API is not reachable or disabled."""


class ZoteroPathError(ZoteroError):
    """Attachment file is missing, unsupported, or outside allowed roots."""


@dataclass(frozen=True, slots=True)
class ZoteroConfig:
    api_base: str
    data_dir: Path
    linked_base_dir: Path | None
    allowed_roots: tuple[Path, ...]


def is_valid_item_key(key: str) -> bool:
    return bool(_ITEM_KEY_RE.fullmatch((key or "").strip()))


def open_pdf_url(attachment_key: str, page: int | None = None) -> str:
    """Build the native Zotero PDF deep link using the attachment's own key."""

    key = (attachment_key or "").strip()
    if not is_valid_item_key(key):
        raise ZoteroError("无效的 Zotero 附件 key。")
    base = f"zotero://open-pdf/library/items/{key}"
    if page is not None and int(page) >= 1:
        return f"{base}?page={int(page)}"
    return base


def _validate_loopback_base(raw_base: str) -> str:
    base = (raw_base or DEFAULT_API_BASE).strip().rstrip("/")
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _ALLOWED_HOSTS:
        raise ZoteroError(
            "Zotero 桥接只允许本机地址（127.0.0.1 / localhost），不支持远程 Zotero 服务。"
        )
    if parsed.username or parsed.password:
        raise ZoteroError("Zotero 本机地址不应包含凭据。")
    return base


def settings() -> ZoteroConfig:
    api_base = _validate_loopback_base(os.getenv("ZOTERO_API_BASE", DEFAULT_API_BASE))
    raw_data_dir = os.getenv("ZOTERO_DATA_DIR", "").strip()
    data_dir = Path(raw_data_dir).expanduser() if raw_data_dir else DEFAULT_DATA_DIR

    raw_linked = os.getenv("ZOTERO_LINKED_ATTACHMENT_BASE_DIR", "").strip()
    linked_base_dir = Path(raw_linked).expanduser() if raw_linked else None

    raw_roots = os.getenv("ZOTERO_ALLOWED_ROOTS", "").strip()
    roots: list[Path] = []
    if raw_roots:
        for entry in raw_roots.split(os.pathsep):
            cleaned = entry.strip()
            if cleaned:
                roots.append(Path(cleaned).expanduser())

    return ZoteroConfig(
        api_base=api_base,
        data_dir=data_dir,
        linked_base_dir=linked_base_dir,
        allowed_roots=tuple(roots),
    )


def describe() -> dict[str, Any]:
    try:
        cfg = settings()
    except ZoteroError as exc:
        return {
            "configured_valid": False,
            "api_base": os.getenv("ZOTERO_API_BASE", DEFAULT_API_BASE).strip(),
            "data_dir": None,
            "linked_base_dir": None,
            "reason": str(exc),
        }
    return {
        "configured_valid": True,
        "api_base": cfg.api_base,
        "data_dir": str(cfg.data_dir),
        "linked_base_dir": str(cfg.linked_base_dir) if cfg.linked_base_dir else None,
        "reason": None,
    }


def _request_headers(api_base: str) -> dict[str, str]:
    headers = {"Zotero-API-Version": "3"}
    parsed = urlparse(api_base)
    if (parsed.hostname or "").lower() == "host.docker.internal":
        port = parsed.port or 23119
        headers["Host"] = f"localhost:{port}"
    return headers


def detect_attachment_format(data: dict[str, Any]) -> str | None:
    content_type = str(data.get("contentType") or "").strip().lower()
    if content_type in _PDF_TYPES:
        return "pdf"
    if content_type in _EPUB_TYPES:
        return "epub"

    for field in ("filename", "path", "title"):
        candidate = str(data.get(field) or "").strip().lower()
        if candidate.endswith(".pdf"):
            return "pdf"
        if candidate.endswith(".epub"):
            return "epub"
    return None


def _is_within(target: Path, root: Path) -> bool:
    try:
        return target.is_relative_to(root)
    except ValueError:
        return False


def resolve_attachment_path(
    data: dict[str, Any],
    *,
    config: ZoteroConfig | None = None,
) -> tuple[Path, str]:
    """Validate and resolve a Zotero attachment's local path (read-only).

    Returns ``(resolved_path, fmt)`` where ``fmt`` is ``"pdf"`` or ``"epub"``.
    Raises :class:`ZoteroPathError` with a readable reason when unsupported,
    outside allowed roots, or missing.
    """

    cfg = config or settings()
    link_mode = str(data.get("linkMode") or "").strip()
    fmt = detect_attachment_format(data)
    if fmt is None:
        raise ZoteroPathError("仅支持 PDF 或 EPUB 附件。")

    if link_mode in _STORED_LINK_MODES:
        key = str(data.get("key") or "").strip()
        if not is_valid_item_key(key):
            raise ZoteroPathError("Zotero 附件缺少有效的 attachmentKey。")
        filename = str(data.get("filename") or "").strip()
        if (
            not filename
            or "/" in filename
            or "\\" in filename
            or filename in {".", ".."}
            or Path(filename).name != filename
        ):
            raise ZoteroPathError("Zotero 附件文件名无效，已拒绝读取。")
        storage_root = (cfg.data_dir / "storage").resolve()
        candidate = (storage_root / key / filename).resolve()
        if not _is_within(candidate, storage_root):
            raise ZoteroPathError("附件路径越界，已拒绝读取。")
        if not candidate.is_file():
            raise ZoteroPathError(
                f"未找到 Zotero 本地附件文件（{key}/{filename}，可能尚未下载到本地）。"
            )
        return candidate, fmt

    if link_mode == "linked_file":
        raw_path = str(data.get("path") or "").strip()
        if not raw_path:
            raise ZoteroPathError("链接附件缺少文件路径。")

        if raw_path.startswith("attachments:"):
            if cfg.linked_base_dir is None:
                raise ZoteroPathError(
                    "该附件使用 attachments: 相对路径，请在 backend/.env 配置 "
                    "ZOTERO_LINKED_ATTACHMENT_BASE_DIR（与 Zotero 链接附件根目录一致）。"
                )
            base_root = cfg.linked_base_dir.resolve()
            rel_text = raw_path[len("attachments:") :].replace("\\", "/").lstrip("/")
            if not rel_text:
                raise ZoteroPathError("链接附件的相对路径为空。")
            rel_parts = [part for part in rel_text.split("/") if part]
            if any(part in {".", ".."} for part in rel_parts):
                raise ZoteroPathError("链接附件路径越界，已拒绝读取。")
            candidate = (base_root.joinpath(*rel_parts)).resolve()
            if not _is_within(candidate, base_root):
                raise ZoteroPathError("链接附件路径越界，已拒绝读取。")
            if not candidate.is_file():
                raise ZoteroPathError("未找到 Zotero 链接附件文件（可能已被移动或未同步到本地）。")
            return candidate, fmt

        allowed_roots: list[Path] = []
        if cfg.linked_base_dir is not None:
            allowed_roots.append(cfg.linked_base_dir.resolve())
        for extra in cfg.allowed_roots:
            allowed_roots.append(extra.resolve())
        if not allowed_roots:
            raise ZoteroPathError(
                "该附件为绝对路径 linked_file，请在 backend/.env 配置 "
                "ZOTERO_LINKED_ATTACHMENT_BASE_DIR 或 ZOTERO_ALLOWED_ROOTS 指定允许读取的根目录。"
            )
        candidate = Path(raw_path).expanduser().resolve()
        if not any(_is_within(candidate, root) for root in allowed_roots):
            raise ZoteroPathError("链接附件路径超出允许的根目录，已拒绝读取。")
        if not candidate.is_file():
            raise ZoteroPathError("未找到 Zotero 链接附件文件（可能已被移动或未同步到本地）。")
        return candidate, fmt

    raise ZoteroPathError(
        f"仅支持本地文件附件（imported_file / imported_url / linked_file），当前为 {link_mode or '未知'}。"
    )


def read_attachment_bytes(
    data: dict[str, Any],
    *,
    parent_title: str | None = None,
    config: ZoteroConfig | None = None,
    max_bytes: int = MAX_IMPORT_BYTES,
) -> tuple[str, str, bytes, str]:
    """Read a Zotero attachment's bytes without modifying Zotero's files."""

    path, fmt = resolve_attachment_path(data, config=config)
    size = path.stat().st_size
    if size <= 0:
        raise ZoteroPathError("Zotero 附件文件为空。")
    if size > max_bytes:
        raise ZoteroPathError("Zotero 附件超过 60 MB 限制。")

    raw_bytes = path.read_bytes()
    ext = ".epub" if fmt == "epub" else ".pdf"
    clean_title = (parent_title or "").strip()
    if clean_title:
        safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', " ", clean_title).strip()[:160]
        display_name = safe_title if safe_title.lower().endswith(ext) else f"{safe_title}{ext}"
    else:
        display_name = path.name
    link_mode = str(data.get("linkMode") or "")
    return display_name, fmt, raw_bytes, link_mode


async def probe(
    *,
    config: ZoteroConfig | None = None,
    timeout: float = PROBE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Non-throwing connectivity probe for Zotero's local API."""

    try:
        cfg = config or settings()
    except ZoteroError as exc:
        return {
            "available": False,
            "api_base": os.getenv("ZOTERO_API_BASE", DEFAULT_API_BASE).strip(),
            "data_dir": None,
            "linked_base_dir": None,
            "reason": str(exc),
        }

    url = f"{cfg.api_base}/api/users/0/items"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(
                url,
                params={"limit": 1},
                headers=_request_headers(cfg.api_base),
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        body = ""
        try:
            body = exc.response.text[:300]
        except Exception:
            body = ""
        if exc.response.status_code == 403 and "Local API is not enabled" in body:
            reason = (
                "Zotero 本地 API 已关闭（403）。请在 Zotero「设置 → 高级」勾选"
                "「允许本机其他应用与 Zotero 通信」，然后重新检测。"
            )
        else:
            reason = (
                f"Zotero 本地 API 返回 HTTP {exc.response.status_code}，"
                "请确认已在 Zotero 高级设置中启用本地通信。"
            )
        return {
            "available": False,
            "api_base": cfg.api_base,
            "data_dir": str(cfg.data_dir),
            "linked_base_dir": str(cfg.linked_base_dir) if cfg.linked_base_dir else None,
            "reason": reason,
        }
    except httpx.HTTPError:
        return {
            "available": False,
            "api_base": cfg.api_base,
            "data_dir": str(cfg.data_dir),
            "linked_base_dir": str(cfg.linked_base_dir) if cfg.linked_base_dir else None,
            "reason": f"未连接到本机 Zotero（{cfg.api_base}）。请打开 Zotero 并在「设置 → 高级」开启允许本机其他应用通信。",
        }

    return {
        "available": True,
        "api_base": cfg.api_base,
        "data_dir": str(cfg.data_dir),
        "linked_base_dir": str(cfg.linked_base_dir) if cfg.linked_base_dir else None,
        "reason": None,
    }


async def _fetch_parent_titles(
    client: httpx.AsyncClient,
    cfg: ZoteroConfig,
    parent_keys: list[str],
) -> dict[str, str]:
    keys = [key for key in dict.fromkeys(parent_keys) if is_valid_item_key(key)]
    if not keys:
        return {}
    titles: dict[str, str] = {}
    for start in range(0, len(keys), 50):
        batch = keys[start : start + 50]
        try:
            response = await client.get(
                f"{cfg.api_base}/api/users/0/items",
                params={"itemKey": ",".join(batch)},
                headers=_request_headers(cfg.api_base),
            )
            response.raise_for_status()
            items = response.json()
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            data = item.get("data") if isinstance(item.get("data"), dict) else {}
            key = str(item.get("key") or data.get("key") or "").strip()
            title = str(data.get("title") or "").strip()
            if key and title:
                titles[key] = title
    return titles


def _sort_key(value: Any) -> str | None:
    """Zotero writes ``YYYY-MM-DD HH:MM:SS`` in UTC, which sorts as text."""

    text = str(value or "").strip()
    return text[:19] if _DATE_RE.fullmatch(text[:19]) else None


async def _attachment_pages(
    client: httpx.AsyncClient,
    cfg: ZoteroConfig,
    *,
    query: str = "",
    since: str | None = None,
):
    """Yield ``(entries, predates_cutoff)`` pages, most recently modified first.

    ``entries`` are ``(attachment_data, format)`` pairs. The local API ignores
    ``itemType=attachment``, so every item is fetched and filtered here.

    ``predates_cutoff`` is True only when every item on the page is dated,
    all are older than ``since`` (a ``_sort_key`` stamp), and the pages read so
    far really were ordered newest first. Later pages cannot then contain
    anything added at or after ``since``. It is False whenever that cannot be
    proven, so a caller may stop early only on True.
    """
    params: dict[str, Any] = {
        "sort": "dateModified",
        "direction": "desc",
        "limit": _SCAN_PAGE,
    }
    if query:
        params["q"] = query
    ordered = True
    oldest_so_far: str | None = None
    start = 0
    while start < _MAX_SCAN_ITEMS:
        response = await client.get(
            f"{cfg.api_base}/api/users/0/items",
            params={**params, "start": start},
            headers=_request_headers(cfg.api_base),
        )
        response.raise_for_status()
        batch = response.json()
        if not isinstance(batch, list) or not batch:
            return

        entries: list[tuple[dict[str, Any], str]] = []
        dates_on_page: list[str | None] = []
        for entry in batch:
            if not isinstance(entry, dict):
                continue
            data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
            dates_on_page.append(_sort_key(data.get("dateModified")))
            if str(data.get("itemType") or "") != "attachment":
                continue
            link_mode = str(data.get("linkMode") or "").strip()
            if link_mode not in _STORED_LINK_MODES and link_mode != "linked_file":
                continue
            fmt = detect_attachment_format(data)
            if fmt is None:
                continue
            key = str(entry.get("key") or data.get("key") or "").strip()
            if not is_valid_item_key(key):
                continue
            normalized = dict(data)
            normalized["key"] = key
            entries.append((normalized, fmt))

        dated = [value for value in dates_on_page if value]
        page_newest = max(dated) if dated else None
        page_oldest = min(dated) if dated else None
        if oldest_so_far is not None and page_newest is not None and page_newest > oldest_so_far:
            ordered = False
        if page_oldest is not None and (oldest_so_far is None or page_oldest < oldest_so_far):
            oldest_so_far = page_oldest
        predates_cutoff = (
            ordered
            and since is not None
            and bool(dated)
            and len(dated) == len(dates_on_page)
            and page_newest is not None
            and page_newest < since
        )
        yield entries, predates_cutoff
        if len(batch) < _SCAN_PAGE:
            return
        start += _SCAN_PAGE


def _describe_attachment(
    data: dict[str, Any],
    fmt: str,
    parent_titles: dict[str, str],
    *,
    cfg: ZoteroConfig,
) -> dict[str, Any]:
    key = str(data["key"])
    parent_key = str(data.get("parentItem") or "").strip() or None
    parent_title = parent_titles.get(parent_key or "") or ""
    filename = str(data.get("filename") or "").strip()
    if not filename and data.get("path"):
        filename = Path(str(data["path"]).replace("\\", "/")).name
    title = parent_title or str(data.get("title") or "").strip() or filename or key

    resolvable = True
    error: str | None = None
    try:
        resolve_attachment_path(data, config=cfg)
    except ZoteroPathError as exc:
        resolvable = False
        error = str(exc)

    return {
        "attachment_key": key,
        "parent_key": parent_key,
        "title": title,
        "filename": filename,
        "link_mode": str(data.get("linkMode") or ""),
        "format": fmt,
        "content_type": str(data.get("contentType") or ""),
        "resolvable": resolvable,
        "error": error,
        "zotero_url": open_pdf_url(key) if fmt == "pdf" else None,
        "added_at": _sort_key(data.get("dateAdded")) or "",
        "modified_at": _sort_key(data.get("dateModified")) or "",
    }


async def list_attachments(
    *,
    query: str = "",
    limit: int = 30,
    config: ZoteroConfig | None = None,
) -> list[dict[str, Any]]:
    """List local PDF/EPUB attachments exposed by Zotero's local API."""

    cfg = config or settings()
    bounded = max(1, min(int(limit), 100))
    candidates: list[tuple[dict[str, Any], str]] = []
    parent_keys: list[str] = []
    parent_titles: dict[str, str] = {}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            async for entries, _older in _attachment_pages(client, cfg, query=query.strip()):
                for normalized, fmt in entries:
                    candidates.append((normalized, fmt))
                    parent_key = str(normalized.get("parentItem") or "").strip()
                    if parent_key:
                        parent_keys.append(parent_key)
                    if len(candidates) >= bounded:
                        break
                if len(candidates) >= bounded:
                    break
            if parent_keys:
                parent_titles = await _fetch_parent_titles(client, cfg, parent_keys)
    except ZoteroError:
        raise
    except httpx.HTTPStatusError as exc:
        raise ZoteroUnavailable(
            f"Zotero 本地 API 返回 HTTP {exc.response.status_code}。"
        ) from exc
    except httpx.HTTPError as exc:
        raise ZoteroUnavailable(
            f"无法连接本机 Zotero（{cfg.api_base}），请确认 Zotero 已运行并启用本地 API。"
        ) from exc

    return [_describe_attachment(data, fmt, parent_titles, cfg=cfg) for data, fmt in candidates]


async def scan_attachments(
    *,
    since: str | None = None,
    config: ZoteroConfig | None = None,
) -> list[dict[str, Any]]:
    """Describe every importable attachment, most recently modified first.

    With ``since`` (a ``YYYY-MM-DD HH:MM:SS`` UTC stamp), paging stops once a
    whole page predates it, provided the pages seen so far were really sorted
    newest first. Anything added at or after ``since`` is therefore always
    returned; older attachments may or may not be.
    """

    cfg = config or settings()
    candidates: list[tuple[dict[str, Any], str]] = []
    parent_keys: list[str] = []
    parent_titles: dict[str, str] = {}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            async for entries, predates_cutoff in _attachment_pages(client, cfg, since=since):
                for normalized, fmt in entries:
                    candidates.append((normalized, fmt))
                    parent_key = str(normalized.get("parentItem") or "").strip()
                    if parent_key:
                        parent_keys.append(parent_key)
                if since and predates_cutoff:
                    break
            if parent_keys:
                parent_titles = await _fetch_parent_titles(client, cfg, parent_keys)
    except ZoteroError:
        raise
    except httpx.HTTPStatusError as exc:
        raise ZoteroUnavailable(
            f"Zotero 本地 API 返回 HTTP {exc.response.status_code}。"
        ) from exc
    except httpx.HTTPError as exc:
        raise ZoteroUnavailable(
            f"无法连接本机 Zotero（{cfg.api_base}），请确认 Zotero 已运行并启用本地 API。"
        ) from exc

    return [_describe_attachment(data, fmt, parent_titles, cfg=cfg) for data, fmt in candidates]


async def fetch_attachment(
    attachment_key: str,
    *,
    config: ZoteroConfig | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Fetch a single attachment item's data and optional parent title."""

    cfg = config or settings()
    key = (attachment_key or "").strip()
    if not is_valid_item_key(key):
        raise ZoteroError("无效的 Zotero 附件 key。")

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{cfg.api_base}/api/users/0/items/{key}",
                headers=_request_headers(cfg.api_base),
            )
            if response.status_code == 404:
                raise ZoteroError("Zotero 中不存在该附件。")
            response.raise_for_status()
            item = response.json()
            if not isinstance(item, dict) or not isinstance(item.get("data"), dict):
                raise ZoteroError("Zotero 附件响应格式异常。")
            data = dict(item["data"])
            data["key"] = str(item.get("key") or data.get("key") or key).strip()
            if str(data.get("itemType") or "") != "attachment":
                raise ZoteroError("请传入 PDF/EPUB 附件自身的 attachmentKey，而不是父条目 key。")
            parent_key = str(data.get("parentItem") or "").strip()
            parent_title: str | None = None
            if parent_key and is_valid_item_key(parent_key):
                titles = await _fetch_parent_titles(client, cfg, [parent_key])
                parent_title = titles.get(parent_key)
            return data, parent_title
    except ZoteroError:
        raise
    except httpx.HTTPStatusError as exc:
        raise ZoteroUnavailable(
            f"Zotero 本地 API 返回 HTTP {exc.response.status_code}。"
        ) from exc
    except httpx.HTTPError as exc:
        raise ZoteroUnavailable(
            f"无法连接本机 Zotero（{cfg.api_base}），请确认 Zotero 已运行并启用本地 API。"
        ) from exc


__all__ = [
    "DEFAULT_API_BASE",
    "ZoteroConfig",
    "ZoteroError",
    "ZoteroPathError",
    "ZoteroUnavailable",
    "describe",
    "detect_attachment_format",
    "fetch_attachment",
    "is_valid_item_key",
    "list_attachments",
    "open_pdf_url",
    "probe",
    "read_attachment_bytes",
    "resolve_attachment_path",
    "scan_attachments",
    "settings",
]
