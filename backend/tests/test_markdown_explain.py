"""Tests for native Markdown parsing, annotations, save-as-md and anchored AI explain."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import (
    annotations,
    explain,
    export,
    llm,
    main as main_module,
    mcp_server,
    obsidian,
    store,
    worker,
)
from app.parsers import markdown_doc

SAMPLE_MD = """---
title: 速通笔记
---

# 算法速通表

> 核心心法：先拆结构，再记边界。

## 一、常用数据结构

| 名称 | 查询复杂度 | 适用场景 | 备注 |
| :--- | :--- | :--- | :--- |
| 有序集合 | O(log n) | 前驱后继查询与动态维护有序序列 | 支持 multiset，注意删除单个元素用 find 迭代器 |
| 哈希表 | O(1) 均摊 | 滑动窗口频次统计与快速去重 | 评测数据可能构造冲突，需防卡哈希或改用有序容器 |
| 前缀和 | O(1) | 静态数组或二维网格的区间和查询 | 预处理时间 O(n)，适合不带修改的多次区间查询 |
| 差分数组 | O(1) 修改 | 离线区间加减与覆盖计数统计 | 所有区间操作结束后做一次前缀和即可还原结果 |
| 单调队列 | O(1) 均摊 | 固定长度滑动窗口内的最大值最小值 | 队头维护当前最优下标，超出窗口左端及时出队 |
| 并查集 | 近 O(1) | 动态连通性维护与最小生成树判定 | 路径压缩配合按秩合并，查询合并几乎常数时间 |
| 树状数组 | O(log n) | 单点修改与前缀区间和动态查询 | 代码短、常数极小，机试优先于复杂数据结构 |
| 线段树 | O(log n) | 任意区间修改与复杂区间信息合并 | 支持懒标记下传，适合区间加乘与极值维护 |
| 优先队列 | O(log n) | 极值贪心、反悔贪心与 Dijkstra 最短路 | 默认大根堆，求最小值需用 greater 或取负 |
| 字典树 | O(L) | 字符串公共前缀统计与异或最大值 | 注意节点数组的空间开销，避免超内存限制 |
| 双向链表 | O(1) | 频繁在任意已知位置插入删除元素 | 竞赛中可用左右指针数组模拟，避开动态分配 |
| 单调栈 | O(1) 均摊 | 求每个元素左侧或右侧首个更大更小值 | 经典用于直方图最大矩形与区间贡献计数问题 |

## 二、样例代码

### 1. 快读模板

```cpp
# include <iostream>
// # 这不是标题，必须在代码块里保持完整
int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    return 0;
}
```
"""

PDF_BYTES = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"


def _drain() -> None:
    assert worker.run_child(max_jobs=50, idle_exit_seconds=0.05) == 0


def test_detect_format_supports_markdown_and_rejects_binary() -> None:
    assert store.detect_format("notes.md", SAMPLE_MD.encode("utf-8")) == "md"
    assert store.detect_format("NOTES.MARKDOWN", b"# Title\nhello\n") == "md"
    with pytest.raises(store.DocumentFormatError):
        store.detect_format("bad.md", b"# hi\x00binary")
    with pytest.raises(store.DocumentFormatError):
        store.detect_format("bad.md", b"\xff\xfe\xfd")


def test_markdown_parser_preserves_tables_code_fences_and_breadcrumbs(tmp_path: Path) -> None:
    md_file = tmp_path / "sample.md"
    md_file.write_text(SAMPLE_MD, encoding="utf-8")

    sections = markdown_doc.parse_sections(SAMPLE_MD, fallback_title="sample")
    # Heading inside ```cpp fence must NOT split into a section.
    titles = [sec.title for sec in sections]
    assert titles == ["算法速通表", "一、常用数据结构", "二、样例代码", "1. 快读模板"]
    assert sections[-1].breadcrumb == "算法速通表 > 二、样例代码 > 1. 快读模板"
    assert sections[0].line_start == 5  # line 1..3 is YAML frontmatter, line 4 blank

    pages = list(markdown_doc.iter_pages(md_file, doc_id="a1b2c3d4e5f6", doc_name="sample.md"))
    assert len(pages) == 4

    # Table section should split into >1 chunk, EVERY table chunk repeating header + delimiter.
    table_chunks = [c for c in pages[1].chunks if "| 名称 |" in c["text"] or "| 有序集合 |" in c["text"] or "| 字典树 |" in c["text"]]
    assert len(table_chunks) >= 2
    for chunk in table_chunks:
        assert "| 名称 | 查询复杂度 | 适用场景 | 备注 |" in chunk["text"]
        assert "| :--- | :--- | :--- | :--- |" in chunk["text"]
        assert chunk["heading"] == "算法速通表 > 一、常用数据结构"
        assert any(s["type"] == "FragmentSelector" and s["value"].startswith("section=2;line=") for s in chunk["selectors"])
        assert any(s["type"] == "TextQuoteSelector" for s in chunk["selectors"])

    # Code fence section keeps code intact in one chunk.
    code_chunks = pages[3].chunks
    assert any("std::ios::sync_with_stdio(false);" in c["text"] and "# 这不是标题" in c["text"] for c in code_chunks)


def test_markdown_upload_parse_search_view_annotate_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(main_module.app) as client:
        uploaded = client.post(
            "/api/documents",
            files={"file": ("algo-notes.md", SAMPLE_MD.encode("utf-8"), "text/markdown")},
            data={"kind": "reference"},
        )
        assert uploaded.status_code == 201
        doc = uploaded.json()["document"]
        assert doc["format"] == "md"
        assert doc["status"] == "queued"

        _drain()

        detail = client.get(f"/api/documents/{doc['id']}").json()
        assert detail["document"]["status"] == "ready"
        assert detail["document"]["pages"] == 4
        assert len(detail["toc"]) == 4

        # Viewer endpoint returns sections with first_chunk_id.
        md_view = client.get(f"/api/documents/{doc['id']}/markdown")
        assert md_view.status_code == 200
        payload = md_view.json()
        assert len(payload["sections"]) == 4
        assert payload["sections"][1]["first_chunk_id"].startswith(f"{doc['id']}_p2_")

        # Instant Chinese 2-char search hits table content without calling a chat model.
        searched = client.get("/api/search", params={"q": "差分", "doc_ids": doc["id"]})
        assert searched.status_code == 200
        results = searched.json()["results"]
        assert results and any("差分数组" in item["text"] for item in results)

        # MCP search also finds the Markdown chunk locally.
        mcp_hits = json.loads(asyncio.run(mcp_server.search_library("线段树")))
        assert mcp_hits["results"] and mcp_hits["results"][0]["doc_id"] == doc["id"]

        # Create W3C annotation anchored to section 2 + line range.
        created_ann = client.post(
            f"/api/documents/{doc['id']}/annotations",
            json={
                "motivation": "note-taking",
                "target": {
                    "selector": [
                        {"type": "FragmentSelector", "value": "section=2;line=13-16"},
                        {"type": "TextQuoteSelector", "exact": "差分数组", "prefix": "", "suffix": ""},
                    ]
                },
                "body": "离线区间修改首选差分，查询前做一次前缀和。",
            },
        )
        assert created_ann.status_code == 201
        assert annotations.page_from_selectors(created_ann.json()["annotation"]["target"]["selector"]) == 2

        # Invalid line range or out-of-range section is rejected.
        bad_ann = client.post(
            f"/api/documents/{doc['id']}/annotations",
            json={
                "motivation": "highlighting",
                "target": {
                    "selector": [
                        {"type": "FragmentSelector", "value": "section=99"},
                        {"type": "TextQuoteSelector", "exact": "x"},
                    ]
                },
            },
        )
        assert bad_ann.status_code == 422

        # Exports render "第 2 节" for Markdown documents.
        ann_md = export.annotations_markdown("http://127.0.0.1:8000")
        assert "第 2 节" in ann_md
        export_dir = tmp_path / "obsidian"
        export_dir.mkdir()
        monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", str(export_dir))
        obs = obsidian.export_document(doc["id"])
        obs_body = (export_dir / obs["filename"]).read_text(encoding="utf-8")
        assert "第 2 节" in obs_body


def test_save_ai_markdown_note_into_library() -> None:
    textbook = store.save_document(
        doc_id="a1b2c3d4e5f6",
        source_bytes=PDF_BYTES,
        meta={"name": "textbook.pdf", "kind": "textbook", "format": "pdf", "pages": 1, "parser": "pymupdf"},
        chunks=[{"page": 1, "text": "梯度下降沿负梯度方向迭代。", "bboxes": [[0.1, 0.1, 0.8, 0.2]]}],
    )
    with TestClient(main_module.app) as client:
        resp = client.post(
            "/api/documents/markdown",
            json={
                "title": "梯度下降速记",
                "content": "# 梯度下降速记\n\n核心公式：沿着负梯度更新参数。",
                "kind": "reference",
                "source_doc_ids": [textbook["id"], "invalid-id"],
            },
        )
        assert resp.status_code == 201
        doc = resp.json()["document"]
        assert doc["format"] == "md"
        assert doc["name"] == "梯度下降速记.md"
        assert doc["external_source"] == {"provider": "ai_note", "source_doc_ids": [textbook["id"]]}

        _drain()
        loaded = store.load_document(doc["id"])
        assert loaded["status"] == "ready"
        assert loaded["chunk_count"] >= 1


def test_explain_endpoint_hint_expand_and_cross_source_verify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    textbook = store.save_document(
        doc_id="111111111111",
        source_bytes=PDF_BYTES,
        meta={"name": "美学教材.pdf", "kind": "textbook", "format": "pdf", "pages": 1, "parser": "pymupdf"},
        chunks=[{"page": 1, "text": "普列汉诺夫是最早把马克思主义美学系统引入俄国的思想家。", "bboxes": [[0.1, 0.1, 0.9, 0.2]]}],
    )
    note = store.save_document(
        doc_id="222222222222",
        source_bytes=b"# Note\n\n\xe6\x99\xae\xe6\x9e\x97\xe6\xb1\x89\xe8\xaf\xba\xe5\xa4\xab\xe6\x98\xaf\xe4\xbf\x84\xe5\x9b\xbd\xe9\xa9\xac\xe5\x85\x8b\xe6\x80\x9d\xe4\xb8\xbb\xe4\xb9\x89\xe4\xb9\x8b\xe7\x88\xb6\xe3\x80\x82\n",
        meta={"name": "447.md", "kind": "reference", "format": "md", "pages": 1, "parser": "markdown"},
        chunks=[{"page": 1, "text": "普林汉诺夫是俄国马克思主义之父。", "bboxes": []}],
    )

    with TestClient(main_module.app) as client:
        # Without model config, fail cleanly before calling LLM.
        unconfigured = client.post(
            "/api/explain",
            json={"doc_id": note["id"], "section": 1, "quote": "普林汉诺夫", "mode": "verify"},
        )
        assert unconfigured.status_code == 400

        captured_messages: list[list[dict[str, str]]] = []

        async def fake_complete(config: llm.LlmConfig, messages: list[dict[str, str]], **kwargs: Any) -> str:
            captured_messages.append(messages)
            return (
                "```json\n"
                + json.dumps(
                    {
                        "verdict": "partial",
                        "summary": "人名存在题库错字，应为普列汉诺夫。",
                        "layers": [
                            {"title": "核查依据与判断", "body": "对照原书 [c1]，正确译名为普列汉诺夫。"},
                            {"title": "修订建议", "body": "考试如见原错字可识别，正式写作请用“普列汉诺夫”。"},
                        ],
                        "caveats": ["原笔记“普林汉诺夫”为常见错字。"],
                        "check_question": None,
                    },
                    ensure_ascii=False,
                )
                + "\n```"
            )

        monkeypatch.setattr(llm, "complete", fake_complete)
        monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9999/v1")
        monkeypatch.setenv("OPENAI_MODEL", "demo")

        verified = client.post(
            "/api/explain",
            json={
                "doc_id": note["id"],
                "section": 1,
                "quote": "普林汉诺夫：俄国马克思主义之父",
                "mode": "verify",
                "compare_doc_ids": [note["id"], textbook["id"]],
            },
        )
        assert verified.status_code == 200
        body = verified.json()
        assert body["mode"] == "verify"
        assert body["verdict"] == "partial"
        assert len(body["layers"]) == 2
        assert body["caveats"] == ["原笔记“普林汉诺夫”为常见错字。"]
        # Cross-source citation came strictly from the textbook, NOT from the note itself.
        assert "c1" in body["citations"]
        assert body["citations"]["c1"]["doc_id"] == textbook["id"]
        assert body["compared_docs"] == ["美学教材.pdf"]
        assert "<reference_sources>" in captured_messages[0][1]["content"]

    # Non-JSON model response degrades gracefully instead of crashing.
    degraded = explain.parse_explain_payload("第一句提示：试试先排序再用双指针。", "hint")
    assert degraded["mode"] == "hint"
    assert degraded["verdict"] is None
    assert len(degraded["layers"]) == 1
    assert "双指针" in degraded["layers"][0]["body"]
