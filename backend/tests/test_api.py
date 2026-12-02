"""API: upload -> queue -> worker -> index -> SSE chat, plus annotations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import handlers, jobs, store, worker

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"


@pytest.fixture()
def client() -> TestClient:
    with TestClient(main_module.app) as test_client:
        yield test_client


def upload(client: TestClient, name: str = "reader-smoke.pdf", kind: str = "textbook", data: bytes | None = None):
    return client.post(
        "/api/documents",
        files={"file": (name, data if data is not None else FIXTURE_PDF.read_bytes(), "application/pdf")},
        data={"kind": kind},
    )


def drain_queue() -> None:
    worker.main(["--drain"])


def sse_events(client: TestClient, body: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with client.stream("POST", "/api/chat", json=body) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


def test_health_and_status(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    status = client.get("/api/status").json()
    assert status["worker_alive"] is False and status["pending_jobs"] == 0
    assert status["parser"]["pdf"] == "pymupdf" and status["embedding"]["configured"] is False


def test_upload_returns_queued_then_worker_makes_it_ready(client: TestClient) -> None:
    response = upload(client)
    assert response.status_code == 201
    document = response.json()["document"]
    assert document["status"] == "queued" and document["format"] == "pdf" and document["kind"] == "textbook"
    assert jobs.pending_count() == 1

    drain_queue()

    listed = client.get("/api/documents").json()["documents"]
    ready = next(d for d in listed if d["id"] == document["id"])
    assert ready["status"] == "ready" and ready["chunk_count"] > 0 and ready["pages"] == 7
    assert ready["index_state"] == "fts" and ready["parser"] == "pymupdf"
    # The PDF itself is served back unchanged.
    served = client.get(f"/api/documents/{document['id']}/file")
    assert served.status_code == 200 and served.headers["content-type"] == "application/pdf"
    assert served.content.startswith(b"%PDF-")


def test_upload_validation(client: TestClient) -> None:
    assert upload(client, name="x.pdf", data=b"not a pdf").status_code == 400
    assert upload(client, name="x.pdf", data=b"").status_code == 400
    assert upload(client, kind="novel").status_code == 400
    big = b"%PDF-1.4" + b"0" * (60 * 1024 * 1024 + 1)
    assert upload(client, data=big).status_code == 413


def test_chat_streams_citations_first_and_done_last(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    document = upload(client).json()["document"]
    drain_queue()

    async def fake_stream(config, messages):
        assert any("候鸟" in str(message.get("content")) for message in messages)
        for piece in ["候鸟", "迁徙", " [c1]"]:
            yield piece

    monkeypatch.setattr(main_module, "stream_completion", fake_stream)
    events = sse_events(
        client,
        {
            "doc_ids": [document["id"]],
            "question": "候鸟迁徙",
            "base_url": "http://127.0.0.1:9/v1",
            "model": "stub-model",
        },
    )
    assert events[0]["type"] == "citations" and "c1" in events[0]["data"]
    chunk = events[0]["data"]["c1"]
    assert {"id", "doc_id", "doc_name", "page", "text", "bboxes"} <= set(chunk)
    assert [event["type"] for event in events[1:-1]] == ["delta", "delta", "delta"]
    assert "".join(event["content"] for event in events[1:-1]) == "候鸟迁徙 [c1]"
    assert events[-1] == {"type": "done"}


def test_chat_reports_model_errors_after_content(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    document = upload(client).json()["document"]
    drain_queue()

    async def failing_stream(config, messages):
        yield "部分回答"
        raise RuntimeError("upstream exploded")

    monkeypatch.setattr(main_module, "stream_completion", failing_stream)
    events = sse_events(
        client,
        {"doc_ids": [document["id"]], "question": "候鸟", "base_url": "http://127.0.0.1:9/v1", "model": "m"},
    )
    assert [event["type"] for event in events] == ["citations", "delta", "error", "done"]
    assert events[2]["message"].startswith("模型调用失败：")


def test_chat_requires_ready_documents_and_a_valid_base_url(client: TestClient) -> None:
    document = upload(client).json()["document"]
    pending = client.post("/api/chat", json={"doc_ids": [document["id"]], "question": "q"})
    assert pending.status_code == 409 and "解析中" in pending.json()["detail"]

    assert client.post("/api/chat", json={"doc_ids": [], "question": "q"}).status_code == 400
    assert client.post("/api/chat", json={"doc_ids": ["ffffffffffff"], "question": "q"}).status_code == 404

    drain_queue()
    bad_url = client.post(
        "/api/chat",
        json={"doc_ids": [document["id"]], "question": "q", "base_url": "ftp://x", "model": "m"},
    )
    assert bad_url.status_code == 400 and "Base URL" in bad_url.json()["detail"]


def test_annotations_crud(client: TestClient) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    doc_id = document["id"]
    payload = {
        "motivation": "highlighting",
        "target": {
            "selector": [
                {"type": "FragmentSelector", "value": "page=5"},
                {
                    "type": "SVGSelector",
                    "value": "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' "
                    "preserveAspectRatio='none'><rect x='10' y='20' width='300' height='40'/></svg>",
                },
                {"type": "TextQuoteSelector", "exact": "候鸟"},
            ]
        },
    }
    created = client.post(f"/api/documents/{doc_id}/annotations", json=payload)
    assert created.status_code == 201
    annotation_id = created.json()["id"]
    assert created.json()["annotation"]["target"]["source"] == doc_id

    listed = client.get(f"/api/documents/{doc_id}/annotations").json()["annotations"]
    assert [a["id"] for a in listed] == [created.json()["annotation"]["id"]]

    bad = client.post(f"/api/documents/{doc_id}/annotations", json={**payload, "motivation": "deleting"})
    assert bad.status_code == 422
    bad_page = client.post(
        f"/api/documents/{doc_id}/annotations",
        json={**payload, "target": {"selector": [
            {"type": "FragmentSelector", "value": "page=999"},
            {"type": "TextQuoteSelector", "exact": "x"},
        ]}},
    )
    assert bad_page.status_code == 422

    assert client.delete(f"/api/documents/{doc_id}/annotations/{annotation_id}").status_code == 204
    assert client.delete(f"/api/documents/{doc_id}/annotations/{annotation_id}").status_code == 404
    assert client.get("/api/documents/ffffffffffff/annotations").status_code == 404


def test_delete_and_reparse(client: TestClient) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    doc_id = document["id"]

    assert client.post(f"/api/documents/{doc_id}/reparse").status_code == 202
    assert store.load_document(doc_id)["status"] == "queued"
    drain_queue()
    assert store.load_document(doc_id)["status"] == "ready"

    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/documents/{doc_id}").status_code == 404
    assert client.get("/api/documents").json()["documents"] == []


def test_diagram_repair_strips_fences_and_detects_no_change(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_complete(config, messages, max_tokens=None):
        assert messages[0]["role"] == "system" and "图表语法修复器" in messages[0]["content"]
        return "```mermaid\nflowchart TD\n  A[\"梯度\"] --> B[\"收敛\"]\n```"

    monkeypatch.setattr(main_module, "complete", fake_complete)
    body = {"kind": "mermaid", "source": "flowchar TD\n A-->B", "error": "UnknownDiagramError", "base_url": "http://127.0.0.1:9/v1", "model": "m"}
    repaired = client.post("/api/diagrams/repair", json=body)
    assert repaired.status_code == 200
    assert repaired.json()["repaired"] == 'flowchart TD\n  A["梯度"] --> B["收敛"]'

    async def echo(config, messages, max_tokens=None):
        return body["source"]

    monkeypatch.setattr(main_module, "complete", echo)
    assert client.post("/api/diagrams/repair", json=body).json() == {"repaired": None}
    assert client.post("/api/diagrams/repair", json={**body, "kind": "graphviz"}).status_code == 422


def test_frontend_pages_carry_the_script_policy(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", dist)
    response = client.get("/")
    assert response.status_code == 200
    policy = response.headers["content-security-policy"]
    assert "script-src 'self'" in policy and "connect-src 'self'" in policy and "object-src 'none'" in policy
    assert "allow-same-origin" not in policy


def test_legacy_documents_are_imported_on_startup(tmp_path: Path) -> None:
    # Simulate a pre-SQLite layout, then start the app over it.
    store.ensure_data_dirs()
    legacy = store.paths.DOCS_DIR / "abcdefabcdef"
    legacy.mkdir()
    (legacy / "source.pdf").write_bytes(FIXTURE_PDF.read_bytes())
    (legacy / "meta.json").write_text(
        json.dumps({"id": "abcdefabcdef", "name": "旧资料.pdf", "kind": "textbook", "pages": 7, "chunk_count": 2}),
        encoding="utf-8",
    )
    (legacy / "chunks.json").write_text(
        json.dumps([{"id": "abcdefabcdef_p1_0", "doc_id": "abcdefabcdef", "doc_name": "旧资料.pdf", "page": 1,
                     "text": "候鸟迁徙", "bboxes": [[0.1, 0.1, 0.5, 0.2]]}]),
        encoding="utf-8",
    )
    with TestClient(main_module.app) as test_client:
        listed = test_client.get("/api/documents").json()["documents"]
    assert listed and listed[0]["name"] == "旧资料.pdf" and listed[0]["status"] == "ready"
