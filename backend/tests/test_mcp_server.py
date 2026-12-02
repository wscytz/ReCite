"""MCP server: local tools, no network, pending-only writes."""

from __future__ import annotations

import asyncio
import json

from app import cards, mcp_server, store

DOC_ID = "abcdefabcdef"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"


def seed() -> None:
    store.save_document(
        doc_id=DOC_ID,
        source_bytes=PDF_BYTES,
        meta={"name": "MCP 手册.pdf", "pages": 2},
        chunks=[
            {
                "id": f"{DOC_ID}_p1_0",
                "page": 1,
                "idx": 0,
                "text": "候鸟迁徙依靠地磁场与太阳",
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
            },
            {
                "id": f"{DOC_ID}_p2_0",
                "page": 2,
                "idx": 0,
                "text": "湿地停歇影响迁徙时间",
                "bboxes": [[0.1, 0.3, 0.9, 0.4]],
            },
        ],
    )


def test_tools_are_registered() -> None:
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {tool.name for tool in tools}
    assert {
        "search_library",
        "list_documents",
        "get_chunk",
        "get_document_text",
        "create_card",
        "get_weak_cards",
        "get_review_summary",
    } <= names


def test_search_and_read_tools() -> None:
    seed()
    payload = json.loads(asyncio.run(mcp_server.search_library("候鸟迁徙", limit=2)))
    assert payload["results"]
    first = payload["results"][0]
    assert first["doc_name"] == "MCP 手册.pdf"
    assert first["page"] == 1

    chunk = json.loads(mcp_server.get_chunk(first["id"]))
    assert chunk["text"].startswith("候鸟迁徙")
    assert any(
        selector["type"] == "FragmentSelector" for selector in chunk["selectors"]
    )

    text = mcp_server.get_document_text(DOC_ID, page_from=1, page_to=2)
    assert "第 1 页" in text and "第 2 页" in text

    documents = json.loads(mcp_server.list_documents())
    assert documents[0]["name"] == "MCP 手册.pdf"


def test_create_card_is_pending_only() -> None:
    seed()
    result = json.loads(mcp_server.create_card("Q", "A", DOC_ID, 1))
    assert result["status"] == "pending"
    assert result["source"]["doc_name"] == "MCP 手册.pdf"
    assert cards.list_cards("active") == []
