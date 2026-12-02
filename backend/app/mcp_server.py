"""MCP server: expose the local library to external agents.

Run it over stdio:

    cd backend && uv run python -m app.mcp_server

It reads the same SQLite file as the API, never calls a model, and never
writes anything except an explicitly requested pending card.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import cards, retrieval, store

MAX_DOC_TEXT_CHARS = 24_000
MAX_PAGE_SPAN = 50

mcp = MCPServer(
    "justasimple-reader",
    title="Just a Simple Reader",
    version="0.3.0",
    instructions=(
        "本地学习资料库。先用 search_library 检索，引用时带上 doc_name 与 page；"
        "需要原文时用 get_chunk 或 get_document_text。"
        "create_card 只会创建待审卡片，用户仍须在应用里审核，才会进入复习队列。"
    ),
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _doc_scope(doc_ids: list[str] | None) -> list[str]:
    if doc_ids:
        return [doc_id for doc_id in dict.fromkeys(doc_ids) if doc_id]
    return [document["id"] for document in store.list_documents(ready_only=True)]


async def search_library(
    query: str,
    limit: int = 6,
    doc_ids: list[str] | None = None,
) -> str:
    """Search the local library and return page-accurate text chunks."""

    query = query.strip()
    if not query:
        return _json({"query": query, "results": [], "message": "查询不能为空。"})
    limit = max(1, min(int(limit), 20))
    scope = _doc_scope(doc_ids)
    if not scope:
        return _json(
            {
                "query": query,
                "results": [],
                "message": "资料库为空，或没有已就绪的资料。",
            }
        )
    chunks = await retrieval.retrieve_top_chunks(scope, query, top_k=limit)
    return _json({"query": query, "results": chunks})


def list_documents() -> str:
    """List documents with status, format, pages and chunk counts."""

    documents = [
        {
            "id": document["id"],
            "name": document["name"],
            "kind": document["kind"],
            "format": document["format"],
            "pages": document["pages"],
            "chunk_count": document["chunk_count"],
            "status": document["status"],
        }
        for document in store.list_documents()
    ]
    return _json(documents)


def get_chunk(chunk_id: str) -> str:
    """Read one chunk with its page, bboxes and W3C selectors."""

    chunk = store.load_chunk(chunk_id)
    if chunk is None:
        return _json({"error": "chunk 不存在。"})
    return _json(chunk)


def get_document_text(doc_id: str, page_from: int = 1, page_to: int = 20) -> str:
    """Read a page range (1-based, at most 50 pages) as plain text."""

    page_from = max(1, int(page_from))
    page_to = max(page_from, min(int(page_to), page_from + MAX_PAGE_SPAN - 1))
    try:
        document = store.load_document(doc_id)
        chunks = [
            chunk
            for chunk in store.load_chunks(doc_id)
            if page_from <= chunk["page"] <= page_to
        ]
    except store.DocumentNotFound:
        return _json({"error": "资料不存在。"})

    lines = [f"# {document['name']}（第 {page_from}-{page_to} 页）"]
    total = 0
    for chunk in chunks:
        text = chunk["text"]
        if total + len(text) > MAX_DOC_TEXT_CHARS:
            lines += ["", "……（达到单次读取上限，请缩小页范围）"]
            break
        lines += ["", f"[第 {chunk['page']} 页 · {chunk['id']}]", text]
        total += len(text)
    return "\n".join(lines)


def list_cards(status: str = "pending", limit: int = 50) -> str:
    """List cards. status: pending, active, suspended or all."""

    status = status.strip().lower()
    if status not in {"pending", "active", "suspended", "all"}:
        return _json({"error": "status 只能是 pending / active / suspended / all。"})
    limit = max(1, min(int(limit), 200))
    items = cards.list_cards(None if status == "all" else status, limit=limit)
    return _json(items)


def create_card(
    front: str,
    back: str,
    doc_id: str | None = None,
    page: int | None = None,
) -> str:
    """Create a pending card. It must be approved in the app before review."""

    source: dict[str, Any] = {}
    if doc_id:
        try:
            document = store.load_document(doc_id)
        except store.DocumentNotFound:
            return _json({"error": "资料不存在。"})
        source = {"doc_id": doc_id, "doc_name": document["name"]}
        if page:
            source["page"] = int(page)
    try:
        card = cards.create_card(
            front=front,
            back=back,
            source=source,
            status="pending",
        )
    except ValueError as exc:
        return _json({"error": str(exc)})
    return _json(card)


def get_weak_cards(limit: int = 10) -> str:
    """Active cards with the lowest predicted recall, for review planning."""

    limit = max(1, min(int(limit), 50))
    active = cards.list_cards("active", limit=2000)
    ranked = sorted(
        active,
        key=lambda card: (
            card["fsrs"]["retrievability"]
            if card["fsrs"] and card["fsrs"]["retrievability"] is not None
            else 0.0,
            card["fsrs"]["reps"] if card["fsrs"] else 0,
        ),
    )
    return _json(ranked[:limit])


def get_review_summary() -> str:
    """Deck readiness, due counts and the pending inbox size."""

    return _json(cards.summary())


for _tool in (
    search_library,
    list_documents,
    get_chunk,
    get_document_text,
    list_cards,
    create_card,
    get_weak_cards,
    get_review_summary,
):
    mcp.add_tool(_tool)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
