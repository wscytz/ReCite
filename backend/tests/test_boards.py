"""Spatial whiteboards: graph validation and CRUD."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import boards


def board_graph(*, text: str = "梯度下降") -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "n1",
                "type": "concept",
                "position": {"x": 10, "y": 20},
                "data": {"text": text, "title": "核心概念"},
            },
            {
                "id": "n2",
                "type": "source",
                "position": {"x": 300, "y": 20},
                "data": {
                    "text": "原文片段",
                    "chunk_id": "aaaaaaaaaaaa_p1_0",
                    "doc_id": "aaaaaaaaaaaa",
                    "doc_name": "资料.pdf",
                    "page": 1,
                },
            },
        ],
        "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": "依据"}],
    }


@pytest.fixture()
def client() -> TestClient:
    with TestClient(main_module.app) as test_client:
        yield test_client


def test_normalize_graph_keeps_only_the_contract_fields() -> None:
    graph = board_graph()
    graph["nodes"][0]["selected"] = True
    graph["nodes"][0]["positionAbsolute"] = {"x": 1, "y": 2}
    graph["nodes"][1]["data"]["unexpected"] = "ignored"
    graph["viewport"] = {"x": 999}

    normalized = boards.normalize_graph(graph)

    assert normalized["nodes"][0] == {
        "id": "n1",
        "type": "concept",
        "position": {"x": 10.0, "y": 20.0},
        "data": {"text": "梯度下降", "title": "核心概念"},
    }
    assert normalized["nodes"][1]["data"] == {
        "text": "原文片段",
        "chunk_id": "aaaaaaaaaaaa_p1_0",
        "doc_id": "aaaaaaaaaaaa",
        "doc_name": "资料.pdf",
        "page": 1,
    }
    assert normalized["edges"] == [{"id": "e1", "source": "n1", "target": "n2", "label": "依据"}]
    assert "viewport" not in normalized


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda graph: graph["nodes"].append(graph["nodes"][0]), "重复"),
        (lambda graph: graph["nodes"][0].update(position={"x": "a", "y": 0}), "坐标"),
        (lambda graph: graph["nodes"][0].update(position={"x": 1, "y": 0}), "文本"),
        (lambda graph: graph["edges"][0].update(target="missing"), "不存在"),
        (lambda graph: graph["nodes"][0].update(type="html"), "节点类型"),
        (lambda graph: graph.update(nodes=[{"id": "n", "position": {"x": 0, "y": 0}, "data": {"text": "x" * 2001}}]), "超过"),
    ],
)
def test_normalize_graph_rejects_bad_shapes(mutate, message: str) -> None:
    graph = board_graph()
    if "文本" in message:
        # Remove the valid text first so the empty-text check fires.
        graph["nodes"][0]["data"]["text"] = ""
    mutate(graph)
    with pytest.raises(boards.BoardError) as error:
        boards.normalize_graph(graph)
    assert message in str(error.value)


def test_normalize_graph_enforces_edge_endpoints() -> None:
    graph = board_graph()
    graph["edges"] = [{"id": "e1", "source": "n1", "target": "n1"}]
    normalized = boards.normalize_graph(graph)
    assert normalized["edges"][0]["source"] == "n1"


def test_board_lifecycle(client: TestClient) -> None:
    created = client.post("/api/boards", json={"title": "  梯度  "})
    assert created.status_code == 201
    board = created.json()["board"]
    assert board["title"] == "梯度"
    assert board["graph"] == {"nodes": [], "edges": []}

    board_id = board["id"]
    listed = client.get("/api/boards").json()["boards"]
    assert [item["id"] for item in listed] == [board_id]
    assert listed[0]["node_count"] == 0 and listed[0]["edge_count"] == 0

    saved = client.put(f"/api/boards/{board_id}", json={"title": "新标题", "graph": board_graph()})
    assert saved.status_code == 200
    saved_board = saved.json()["board"]
    assert saved_board["title"] == "新标题"
    assert saved_board["graph"]["nodes"][0]["id"] == "n1"
    assert saved_board["updated_at"] >= saved_board["created_at"]

    loaded = client.get(f"/api/boards/{board_id}").json()["board"]
    assert loaded["graph"] == saved_board["graph"]

    assert client.delete(f"/api/boards/{board_id}").status_code == 204
    assert client.get(f"/api/boards/{board_id}").status_code == 404
    assert client.delete(f"/api/boards/{board_id}").status_code == 404


def test_save_rejects_a_broken_graph(client: TestClient) -> None:
    board_id = client.post("/api/boards", json={}).json()["board"]["id"]
    broken = board_graph()
    broken["edges"][0]["target"] = "missing"
    response = client.put(f"/api/boards/{board_id}", json={"graph": broken})
    assert response.status_code == 422
    assert "不存在的节点" in response.json()["detail"]

    # The rejected save left the empty graph untouched.
    assert client.get(f"/api/boards/{board_id}").json()["board"]["graph"] == {
        "nodes": [],
        "edges": [],
    }


def test_board_endpoints_do_not_touch_documents_or_jobs(client: TestClient) -> None:
    board_id = client.post("/api/boards", json={}).json()["board"]["id"]
    client.put(f"/api/boards/{board_id}", json={"graph": board_graph()})
    assert client.get("/api/documents").json()["documents"] == []
    assert client.get("/api/status").json()["pending_jobs"] == 0
