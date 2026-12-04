"""Loopback links back into the reader's web UI.

Shared by the MCP server and the exports so a link produced anywhere points at
the same page: ``?doc=<doc>&chunk=<chunk>&page=<n>``. The base comes from
``READER_URL`` and must stay on this machine.
"""

from __future__ import annotations

import os
from urllib.parse import urlencode, urlparse

DEFAULT_READER_URL = "http://127.0.0.1:8000"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def reader_base_url() -> str | None:
    """Loopback base URL of the reader's web UI; ``None`` when unsafe to emit."""

    raw = os.getenv("READER_URL", "").strip() or DEFAULT_READER_URL
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOOPBACK_HOSTS:
        return None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    return raw.rstrip("/")


def reader_link(
    doc_id: str,
    *,
    chunk_id: str | None = None,
    page: int | None = None,
) -> str | None:
    """Link that opens the reader on ``page`` with ``chunk_id`` highlighted."""

    base = reader_base_url()
    if base is None:
        return None
    params: dict[str, str] = {"doc": doc_id}
    if chunk_id:
        params["chunk"] = chunk_id
    if page:
        params["page"] = str(int(page))
    return f"{base}/?{urlencode(params)}"
