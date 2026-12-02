"""Spatial whiteboards.

The graph is client-owned: React Flow supplies nodes with positions and edges
between them. The server validates the shape, rejects broken references, and
stores the normalized JSON. Layout and rendering stay in the browser.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any
from uuid import uuid4

from . import db

MAX_TITLE = 120
MAX_NODES = 200
MAX_EDGES = 400
MAX_NODE_TEXT = 2_000
MAX_NODE_TITLE = 120
MAX_ID = 100
MAX_LABEL = 120
NODE_KINDS = ("concept", "source")
_BOARD_ID_RE = re.compile(r"^[a-f0-9]{12}$")
DEFAULT_GRAPH = {"nodes": [], "edges": []}


class BoardNotFound(Exception):
    pass


class BoardError(ValueError):
    pass


def is_valid_board_id(board_id: str) -> bool:
    return bool(_BOARD_ID_RE.fullmatch(str(board_id or "")))


# --- validation -------------------------------------------------------------


def normalize_title(value: str | None, *, fallback: str = "未命名白板") -> str:
    title = " ".join(str(value or "").split()).strip()
    if not title:
        title = fallback
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE].rstrip()
    return title


def normalize_graph(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BoardError("白板图必须是 JSON 对象。")
    raw_nodes = value.get("nodes", [])
    raw_edges = value.get("edges", [])
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        raise BoardError("nodes 与 edges 必须是数组。")
    if len(raw_nodes) > MAX_NODES:
        raise BoardError(f"白板最多 {MAX_NODES} 个节点。")
    if len(raw_edges) > MAX_EDGES:
        raise BoardError(f"白板最多 {MAX_EDGES} 条连线。")

    nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    for raw in raw_nodes:
        if not isinstance(raw, dict):
            raise BoardError("每个节点必须是对象。")
        node_id = _identifier(raw.get("id"), "节点")
        if node_id in node_ids:
            raise BoardError(f"节点 id 重复：{node_id}")
        node_ids.add(node_id)

        kind = str(raw.get("type") or "concept").strip()
        if kind not in NODE_KINDS:
            raise BoardError(f"未知节点类型：{kind}")
        position = raw.get("position")
        if not isinstance(position, dict):
            raise BoardError(f"节点 {node_id} 缺少 position。")
        data = raw.get("data")
        if not isinstance(data, dict):
            raise BoardError(f"节点 {node_id} 缺少 data。")
        text = str(data.get("text") or "").strip()
        if not text:
            raise BoardError(f"节点 {node_id} 的文本不能为空。")
        if len(text) > MAX_NODE_TEXT:
            raise BoardError(f"节点 {node_id} 的文本超过 {MAX_NODE_TEXT} 字。")

        normalized_data: dict[str, Any] = {"text": text}
        title = str(data.get("title") or "").strip()
        if title:
            normalized_data["title"] = title[:MAX_NODE_TITLE]
        if kind == "source":
            for field, limit in (("chunk_id", 128), ("doc_id", 64), ("doc_name", 200)):
                field_value = str(data.get(field) or "").strip()
                if field_value:
                    normalized_data[field] = field_value[:limit]
            page = data.get("page")
            if isinstance(page, bool) or not isinstance(page, int):
                page = None
            if page is not None and 1 <= page <= 100_000:
                normalized_data["page"] = page

        nodes.append(
            {
                "id": node_id,
                "type": kind,
                "position": {"x": _coordinate(position.get("x"), "x"), "y": _coordinate(position.get("y"), "y")},
                "data": normalized_data,
            }
        )

    edges: list[dict[str, Any]] = []
    edge_ids: set[str] = set()
    for raw in raw_edges:
        if not isinstance(raw, dict):
            raise BoardError("每条连线必须是对象。")
        edge_id = _identifier(raw.get("id"), "连线")
        if edge_id in edge_ids:
            raise BoardError(f"连线 id 重复：{edge_id}")
        edge_ids.add(edge_id)
        source = str(raw.get("source") or "").strip()
        target = str(raw.get("target") or "").strip()
        if source not in node_ids or target not in node_ids:
            raise BoardError(f"连线 {edge_id} 指向不存在的节点。")
        edge: dict[str, Any] = {"id": edge_id, "source": source, "target": target}
        label = str(raw.get("label") or "").strip()
        if label:
            edge["label"] = label[:MAX_LABEL]
        edges.append(edge)

    return {"nodes": nodes, "edges": edges}


def _identifier(value: Any, kind: str) -> str:
    identifier = str(value or "").strip()
    if not identifier:
        raise BoardError(f"{kind} id 不能为空。")
    if len(identifier) > MAX_ID:
        raise BoardError(f"{kind} id 超过 {MAX_ID} 个字符。")
    return identifier


def _coordinate(value: Any, axis: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BoardError(f"节点坐标 {axis} 必须是数字。")
    number = float(value)
    if not math.isfinite(number) or abs(number) > 1_000_000:
        raise BoardError(f"节点坐标 {axis} 超出范围。")
    return round(number, 2)


# --- persistence ------------------------------------------------------------


def list_boards() -> list[dict[str, Any]]:
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT id, title, graph_json, created_at, updated_at FROM boards ORDER BY updated_at DESC, id"
        ).fetchall()
    summaries: list[dict[str, Any]] = []
    for row in rows:
        graph = _load_graph(str(row["graph_json"]))
        summaries.append(
            {
                "id": str(row["id"]),
                "title": str(row["title"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "node_count": len(graph["nodes"]),
                "edge_count": len(graph["edges"]),
            }
        )
    return summaries


def create_board(title: str | None = None) -> dict[str, Any]:
    board_id = uuid4().hex[:12]
    now = db.utcnow()
    graph = json.dumps(DEFAULT_GRAPH, ensure_ascii=False, separators=(",", ":"))
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO boards (id, title, graph_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (board_id, normalize_title(title), graph, now, now),
        )
    return load_board(board_id)


def load_board(board_id: str) -> dict[str, Any]:
    if not is_valid_board_id(board_id):
        raise BoardNotFound(board_id)
    with db.connect() as connection:
        row = connection.execute(
            "SELECT id, title, graph_json, created_at, updated_at FROM boards WHERE id = ?",
            (board_id,),
        ).fetchone()
    if row is None:
        raise BoardNotFound(board_id)
    graph = _load_graph(str(row["graph_json"]))
    return {
        "id": str(row["id"]),
        "title": str(row["title"]),
        "graph": graph,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def save_board(board_id: str, *, title: str | None, graph: Any) -> dict[str, Any]:
    existing = load_board(board_id)
    normalized = normalize_graph(graph)
    next_title = existing["title"] if title is None else normalize_title(title)
    with db.transaction() as connection:
        connection.execute(
            "UPDATE boards SET title = ?, graph_json = ?, updated_at = ? WHERE id = ?",
            (
                next_title,
                json.dumps(normalized, ensure_ascii=False, separators=(",", ":")),
                db.utcnow(),
                board_id,
            ),
        )
    return load_board(board_id)


def delete_board(board_id: str) -> bool:
    if not is_valid_board_id(board_id):
        return False
    with db.transaction() as connection:
        cursor = connection.execute("DELETE FROM boards WHERE id = ?", (board_id,))
    return cursor.rowcount > 0


def _load_graph(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {"nodes": [], "edges": []}
    if not isinstance(parsed, dict):
        return {"nodes": [], "edges": []}
    nodes = parsed.get("nodes")
    edges = parsed.get("edges")
    return {
        "nodes": nodes if isinstance(nodes, list) else [],
        "edges": edges if isinstance(edges, list) else [],
    }


__all__ = [
    "BoardError",
    "BoardNotFound",
    "create_board",
    "delete_board",
    "is_valid_board_id",
    "list_boards",
    "load_board",
    "normalize_graph",
    "normalize_title",
    "save_board",
]
