"""MCP server: local tools, no network, pending-only writes."""

from __future__ import annotations

import asyncio
import json

import pytest

from app import cards, mcp_server, store

DOC_ID = "abcdefabcdef"
ZOTERO_DOC_ID = "feedfacefeed"
ZOTERO_KEY = "AB12CD34"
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


def seed_zotero_document() -> None:
    """A ready PDF that the reader imported from the local Zotero library."""

    store.create_document(
        doc_id=ZOTERO_DOC_ID,
        source_bytes=PDF_BYTES,
        name="Zotero 迁徙研究.pdf",
        status="ready",
        external_source={
            "provider": "zotero",
            "attachment_key": ZOTERO_KEY,
            "parent_key": "PAR00001",
            "link_mode": "imported_url",
        },
    )
    store.replace_page(
        ZOTERO_DOC_ID,
        1,
        [
            {
                "id": f"{ZOTERO_DOC_ID}_p1_0",
                "page": 1,
                "idx": 0,
                "text": "滨海湿地是候鸟迁徙途中的重要停歇地",
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
            }
        ],
    )
    store.refresh_counts(ZOTERO_DOC_ID)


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


def test_results_link_back_to_the_reader_page() -> None:
    seed()
    payload = json.loads(asyncio.run(mcp_server.search_library("候鸟迁徙", limit=2)))
    first = payload["results"][0]
    assert first["reader_url"] == (
        "http://127.0.0.1:8000/?doc=abcdefabcdef&chunk=abcdefabcdef_p1_0&page=1"
    )
    assert first["zotero_url"] is None

    chunk = json.loads(mcp_server.get_chunk(first["id"]))
    assert chunk["reader_url"] == first["reader_url"]

    documents = json.loads(mcp_server.list_documents())
    assert documents[0]["reader_url"] == "http://127.0.0.1:8000/?doc=abcdefabcdef"
    assert documents[0]["source"] is None


def test_results_from_zotero_also_link_back_to_zotero() -> None:
    seed_zotero_document()
    payload = json.loads(asyncio.run(mcp_server.search_library("候鸟迁徙停歇地", limit=4)))
    result = next(item for item in payload["results"] if item["doc_id"] == ZOTERO_DOC_ID)
    # The attachment's own key, never the parent item's.
    assert result["zotero_url"] == f"zotero://open-pdf/library/items/{ZOTERO_KEY}?page=1"
    assert result["reader_url"] == (
        f"http://127.0.0.1:8000/?doc={ZOTERO_DOC_ID}&chunk={ZOTERO_DOC_ID}_p1_0&page=1"
    )
    document = next(
        item for item in json.loads(mcp_server.list_documents()) if item["id"] == ZOTERO_DOC_ID
    )
    assert document["source"] == "zotero"


def test_reader_links_follow_the_configured_loopback_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("READER_URL", "http://localhost:5173/")
    assert mcp_server.reader_link("abcdefabcdef", page=3) == (
        "http://localhost:5173/?doc=abcdefabcdef&page=3"
    )
    assert mcp_server.reader_link("abcdefabcdef", chunk_id="abcdefabcdef_p3_0", page=3) == (
        "http://localhost:5173/?doc=abcdefabcdef&chunk=abcdefabcdef_p3_0&page=3"
    )

    # Links must never lead off this machine or carry credentials and query parts.
    credentialed = "http://user:" + "x@127.0.0.1:8000"
    for unsafe in (
        "https://reader.example.com",
        "http://192.168.1.10:8000",
        credentialed,
        "http://127.0.0.1:8000/?token=1",
        "http://127.0.0.1:8000/#section",
        "file:///tmp/reader",
    ):
        monkeypatch.setenv("READER_URL", unsafe)
        assert mcp_server.reader_link("abcdefabcdef") is None, unsafe

    monkeypatch.delenv("READER_URL")
    assert mcp_server.reader_base_url() == mcp_server.DEFAULT_READER_URL


def test_search_miss_returns_no_results() -> None:
    seed()
    payload = json.loads(asyncio.run(mcp_server.search_library("zzzzxxyyqq12345", limit=3)))
    assert payload["results"] == []
