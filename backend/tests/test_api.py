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
PNG_1X1 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lK3Q6wAAAABJRU5ErkJggg=="
)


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


def sse_events(
    client: TestClient,
    body: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with client.stream("POST", "/api/chat", json=body, headers=headers) as response:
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


def test_chunk_endpoint_returns_locators(client: TestClient) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    chunk_id = f"{document['id']}_p1_0"
    response = client.get(f"/api/chunks/{chunk_id}")
    assert response.status_code == 200
    chunk = response.json()["chunk"]
    assert chunk["id"] == chunk_id and chunk["page"] == 1
    assert chunk["bboxes"] and chunk["selectors"]
    assert client.get("/api/chunks/does-not-exist").status_code == 404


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


def test_chat_without_model_config_is_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    retrieval_calls: list[int] = []

    async def fail_if_retrieval_runs(*args, **kwargs):
        retrieval_calls.append(1)
        raise AssertionError("retrieval must not run without a model endpoint")

    monkeypatch.setattr(main_module, "retrieve_top_chunks", fail_if_retrieval_runs)

    response = client.post("/api/chat", json={"doc_ids": [document["id"]], "question": "候鸟"})
    assert response.status_code == 400
    assert "未配置模型" in response.json()["detail"]

    # The default cloud URL with no key is still "not configured"; calling it
    # would send local document text to a third party before the 401.
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    response = client.post("/api/chat", json={"doc_ids": [document["id"]], "question": "候鸟"})
    assert response.status_code == 400
    assert "未配置模型" in response.json()["detail"]

    # The "local" placeholder is only meaningful with a non-default base URL.
    monkeypatch.setenv("OPENAI_API_KEY", "local")
    response = client.post("/api/chat", json={"doc_ids": [document["id"]], "question": "候鸟"})
    assert response.status_code == 400
    assert "未配置模型" in response.json()["detail"]
    assert retrieval_calls == []


def test_model_config_accepts_local_key_with_a_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "local")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:3425/v1")
    assert main_module.model_config_is_set(
        body_api_key=None,
        body_base_url=None,
        header_api_key=None,
        header_base_url=None,
    )


@pytest.mark.parametrize(
    "base_url,api_key",
    [
        ("https://api.openai.com", ""),
        ("https://API.OPENAI.COM:443/v1/", ""),
        ("https://api.openai.com/v1", "ollama"),
        ("https://api.openai.com/v1", "sk-no-key-required"),
    ],
)
def test_model_config_rejects_near_default_cloud_urls_and_placeholder_keys(
    monkeypatch: pytest.MonkeyPatch, base_url: str, api_key: str
) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", base_url)
    monkeypatch.setenv("OPENAI_API_KEY", api_key)
    assert not main_module.model_config_is_set(
        body_api_key=None,
        body_base_url=None,
        header_api_key=None,
        header_base_url=None,
    )


def test_snip_uses_the_vision_model_only_without_a_request_endpoint(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("OPENAI_MODEL", "main-test")
    monkeypatch.setenv("OPENAI_VISION_MODEL", "vision-test")
    seen: list[str] = []

    async def fake_stream(config, messages):
        seen.append(config.model)
        yield "ok [c1]"

    monkeypatch.setattr(main_module, "stream_completion", fake_stream)
    base_body = {
        "doc_ids": [document["id"]],
        "question": "图中是什么？",
        "image_base64": PNG_1X1,
        "page": 1,
        "snip_doc_id": document["id"],
    }
    events = sse_events(client, base_body)
    assert [event["type"] for event in events] == ["citations", "delta", "done"]
    assert seen == ["vision-test"]

    # A browser endpoint owns its model name; the backend vision role must not
    # send that name to a different provider.
    events = sse_events(
        client,
        {**base_body, "base_url": "http://127.0.0.1:9/v1", "model": "request-model"},
    )
    assert [event["type"] for event in events] == ["citations", "delta", "done"]
    assert seen[-1] == "request-model"

    # Without the backend role, the request's model is used.
    monkeypatch.delenv("OPENAI_VISION_MODEL")
    events = sse_events(
        client,
        {**base_body, "base_url": "http://127.0.0.1:9/v1", "model": "request-model"},
    )
    assert [event["type"] for event in events] == ["citations", "delta", "done"]
    assert seen[-1] == "request-model"


def test_chat_accepts_model_configuration_from_headers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = upload(client).json()["document"]
    drain_queue()
    seen: list[str] = []

    async def fake_stream(config, messages):
        seen.append(config.model)
        yield "ok [c1]"

    monkeypatch.setattr(main_module, "stream_completion", fake_stream)
    events = sse_events(
        client,
        {"doc_ids": [document["id"]], "question": "候鸟"},
        headers={
            "X-API-Key": "header-key",
            "X-Base-URL": "http://127.0.0.1:9/v1",
            "X-Model": "header-model",
        },
    )
    assert [event["type"] for event in events] == ["citations", "delta", "done"]
    assert seen == ["header-model"]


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


def test_diagram_repair_without_model_returns_the_config_reason(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    response = client.post(
        "/api/diagrams/repair",
        json={"kind": "mermaid", "source": "bad", "error": "syntax"},
    )
    assert response.status_code == 400
    assert "未配置模型" in response.json()["detail"]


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


def test_socratic_chat_walks_the_state_machine_and_drafts_a_card(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = upload(client).json()["document"]
    drain_queue()

    async def fake_stream(config, messages):
        system = str(messages[0]["content"])
        if "本轮是诊断定级" in system:
            yield "先猜一下：候鸟靠什么判断方向？"
        elif "用户已作答" in system:
            yield "<<TUTOR verdict=wrong miscon"
            yield "ception=忽略地磁场>>\n\n先看提示："
            yield "太阳和星星都可能是线索。"
        else:
            yield "解析：候鸟利用地磁场与太阳定位。 [c1]"

    monkeypatch.setattr(main_module, "stream_completion", fake_stream)
    base = {
        "doc_ids": [document["id"]],
        "mode": "socratic",
        "base_url": "http://127.0.0.1:9/v1",
        "model": "stub-model",
    }

    # 1. The topic question produces a diagnostic probe, not an answer.
    probe_events = sse_events(client, {**base, "question": "候鸟迁徙"})
    assert [event["type"] for event in probe_events] == ["citations", "tutor", "delta", "done"]
    tutor_state = probe_events[1]["data"]
    assert tutor_state["state"] == "diagnostic" and tutor_state["attempt_count"] == 0
    session_id = tutor_state["session_id"]
    assert "靠什么判断方向" in probe_events[2]["content"]

    # 2. The answer turn carries the verdict line; the browser never sees it.
    answer_events = sse_events(
        client,
        {
            **base,
            "question": "靠太阳",
            "tutor_session_id": session_id,
            "history": [
                {"role": "user", "content": "候鸟迁徙"},
                {"role": "assistant", "content": "先猜一下：候鸟靠什么判断方向？"},
            ],
        },
    )
    assert [event["type"] for event in answer_events] == [
        "citations",
        "tutor",
        "delta",
        "delta",
        "done",
    ]
    answer_state = answer_events[1]["data"]
    assert answer_state["state"] == "scaffolding"
    assert answer_state["attempt_count"] == 1
    assert answer_state["verdict"] == "wrong"
    assert answer_state["misconception"] == "忽略地磁场"
    visible = "".join(
        event["content"] for event in answer_events if event["type"] == "delta"
    )
    assert "<<TUTOR" not in visible and visible.startswith("先看提示")

    # 3. Reveal writes the explanation into the pending triage inbox.
    reveal_events = sse_events(
        client,
        {
            **base,
            "question": "请查看解析并记入错题",
            "tutor_session_id": session_id,
            "force_reveal": True,
        },
    )
    assert reveal_events[1]["type"] == "tutor"
    assert reveal_events[1]["data"]["state"] == "consolidation"
    pending = client.get("/api/cards", params={"status": "pending"}).json()["cards"]
    assert len(pending) == 1
    assert "靠什么判断方向" in pending[0]["front"]
    assert "解析：候鸟利用地磁场" in pending[0]["back"]
    assert pending[0]["source"]["doc_id"] == document["id"]

    # 4. Approving the card makes it schedulable; the queue sees it as due.
    approved = client.patch(
        f"/api/cards/{pending[0]['id']}", json={"status": "active"}
    ).json()["card"]
    assert approved["status"] == "active" and approved["fsrs"]["reps"] == 0
    queue = client.get("/api/review/queue").json()["cards"]
    assert [item["id"] for item in queue] == [pending[0]["id"]]
    summary = client.get("/api/review/summary").json()
    assert summary["pending_cards"] == 0 and summary["active_cards"] == 1
    assert summary["due_cards"] == 1

    # 5. Rating moves the card; undo restores it by replaying the log.
    rated = client.post(f"/api/cards/{pending[0]['id']}/review", json={"rating": 3}).json()["card"]
    assert rated["fsrs"]["reps"] == 1
    restored = client.post(f"/api/cards/{pending[0]['id']}/undo").json()["card"]
    assert restored["fsrs"]["reps"] == 0


def test_tutor_session_endpoint_validates_scope(client: TestClient) -> None:
    document = upload(client).json()["document"]
    response = client.post(
        "/api/tutor/sessions",
        json={"doc_ids": [document["id"]], "question": "候鸟"},
    )
    assert response.status_code == 409
    assert client.post("/api/tutor/sessions", json={"doc_ids": ["nope"]}).status_code == 404


def test_deck_endpoints(client: TestClient) -> None:
    created = client.post("/api/decks", json={"name": "期末考试"})
    assert created.status_code == 201
    deck = created.json()["deck"]
    assert deck["name"] == "期末考试"

    listed = client.get("/api/decks").json()["decks"]
    assert any(item["id"] == deck["id"] for item in listed)

    assert client.delete(f"/api/decks/{deck['id']}").status_code == 204
    assert client.delete("/api/decks/default").status_code == 409
    assert client.delete("/api/decks/nope").status_code == 404


def test_annotation_patch_updates_note_and_validates(client: TestClient) -> None:
    document = upload(client).json()["document"]
    drain_queue()

    payload = {
        "motivation": "highlighting",
        "target": {
            "selector": [
                {"type": "FragmentSelector", "value": "page=1"},
                {
                    "type": "SVGSelector",
                    "value": (
                        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' "
                        "preserveAspectRatio='none'><rect x='10' y='20' width='200' height='50'/></svg>"
                    ),
                },
                {"type": "TextQuoteSelector", "exact": "候鸟迁徙"},
            ]
        },
        "body": "初版笔记",
    }
    created = client.post(f"/api/documents/{document['id']}/annotations", json=payload)
    assert created.status_code == 201
    ann_id = created.json()["id"]

    patched = client.patch(
        f"/api/documents/{document['id']}/annotations/{ann_id}",
        json={"body": "修订后的笔记", "motivation": "commenting"},
    )
    assert patched.status_code == 200
    body = patched.json()["annotation"]
    assert body["motivation"] == "commenting"
    assert body["body"][0]["value"] == "修订后的笔记"
    assert body["target"] == created.json()["annotation"]["target"]

    listed = client.get(f"/api/documents/{document['id']}/annotations").json()["annotations"]
    assert len(listed) == 1 and listed[0]["body"][0]["value"] == "修订后的笔记"

    cleared = client.patch(
        f"/api/documents/{document['id']}/annotations/{ann_id}",
        json={"body": ""},
    )
    assert cleared.status_code == 200
    assert "body" not in cleared.json()["annotation"]

    assert (
        client.patch(
            f"/api/documents/{document['id']}/annotations/{ann_id}",
            json={"motivation": "invalid"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/documents/{document['id']}/annotations/missing",
            json={"body": "x"},
        ).status_code
        == 404
    )


def test_search_endpoint_works_without_model_config(client: TestClient) -> None:
    document = upload(client).json()["document"]
    drain_queue()

    # Works with zero API key / model configured.
    res = client.get("/api/search", params={"q": "候鸟"})
    assert res.status_code == 200
    data = res.json()
    assert data["query"] == "候鸟"
    assert data["results"] and data["results"][0]["doc_id"] == document["id"]
    assert {"id", "doc_id", "doc_name", "page", "text", "bboxes"} <= set(data["results"][0])

    # Explicit doc_ids scoping (comma-separated and repeated).
    scoped = client.get("/api/search", params={"q": "候鸟", "doc_ids": f"{document['id']},{document['id']}"})
    assert scoped.status_code == 200 and scoped.json()["results"]

    # Non-matching term returns empty list (no fake zero-score hits).
    miss = client.get("/api/search", params={"q": "zzzzxxyyqq12345"})
    assert miss.status_code == 200 and miss.json()["results"] == []

    # Validation & unknown doc handling.
    assert client.get("/api/search", params={"q": "   "}).status_code == 400
    assert client.get("/api/search", params={"q": "候鸟", "doc_ids": "nope"}).status_code == 404



def test_internal_shutdown_requires_the_shell_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without a configured token the endpoint is closed.
    assert client.post("/api/internal/shutdown").status_code == 403

    token = "shell-" + "token"
    monkeypatch.setenv("READER_SHUTDOWN_TOKEN", token)
    assert client.post("/api/internal/shutdown").status_code == 403
    assert (
        client.post(
            "/api/internal/shutdown",
            headers={"X-Shutdown-Token": "wrong"},
        ).status_code
        == 403
    )

    called = []
    monkeypatch.setattr(main_module, "_terminate_self", lambda: called.append(True))
    accepted = client.post(
        "/api/internal/shutdown",
        headers={"X-Shutdown-Token": token},
    )
    assert accepted.status_code == 202
    for _ in range(20):
        if called:
            break
        import time

        time.sleep(0.05)
    assert called == [True]
