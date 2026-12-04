"""Isolated Obsidian export: one configured folder, one file per document."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import annotations, cards, obsidian, store

DOC_ID = "abcdefabcdef"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"
CREATED_AT = "2026-12-04T02:00:00Z"


def seed_document() -> None:
    store.save_document(
        doc_id=DOC_ID,
        source_bytes=PDF_BYTES,
        meta={"name": "迁徙笔记.pdf", "pages": 1},
        chunks=[
            {
                "id": f"{DOC_ID}_p1_0",
                "page": 1,
                "idx": 0,
                "text": "候鸟迁徙依靠地磁场与太阳",
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
            }
        ],
    )


def save_annotation(
    annotation_id: str,
    *,
    quote: str,
    note: str = "",
    fragment: str = "page=1",
    doc_format: str = "pdf",
) -> None:
    payload = {
        "motivation": "commenting" if note else "highlighting",
        "target": {
            "source": DOC_ID,
            "selector": [
                {"type": "FragmentSelector", "value": fragment},
                {"type": "TextQuoteSelector", "exact": quote, "prefix": "", "suffix": ""},
            ],
        },
        "body": note,
    }
    store.save_annotation(
        DOC_ID,
        annotations.normalize_annotation(
            payload,
            doc_id=DOC_ID,
            doc_format=doc_format,
            annotation_id=annotation_id,
            now=CREATED_AT,
            page_count=1,
        ),
        annotation_id=annotation_id,
        created_at=CREATED_AT,
    )


def seed_card() -> dict:
    return cards.create_card(
        front="候鸟靠什么定位？",
        back="太阳与地磁场",
        source={
            "doc_id": DOC_ID,
            "doc_name": "迁徙笔记.pdf",
            "page": 1,
            "chunk_id": f"{DOC_ID}_p1_0",
        },
        status="active",
    )


@pytest.fixture()
def export_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "vault" / "jsr-export"
    folder.mkdir(parents=True)
    monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", str(folder))
    monkeypatch.setenv("READER_URL", "http://127.0.0.1:8000")
    return folder


# --- configuration ----------------------------------------------------------


def test_export_is_disabled_without_a_configured_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OBSIDIAN_EXPORT_DIR", raising=False)
    state = obsidian.describe()
    assert state["configured"] is False and state["available"] is False
    assert "OBSIDIAN_EXPORT_DIR" in state["reason"]
    with pytest.raises(obsidian.ObsidianDisabled):
        obsidian.settings()


def test_configuration_must_be_an_existing_absolute_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_file = tmp_path / "note.md"
    a_file.write_text("x")
    for raw, reason in (
        (str(a_file), "不是目录"),
        (str(tmp_path / "missing"), "不存在"),
        ("relative/folder", "绝对路径"),
    ):
        monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", raw)
        state = obsidian.describe()
        assert state["available"] is False
        assert reason in state["reason"]

    folder = tmp_path / "ok"
    folder.mkdir()
    monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", str(folder))
    assert obsidian.describe()["available"] is True


# --- generated Markdown -----------------------------------------------------


def test_markdown_carries_yaml_ids_links_quotes_notes_and_cards() -> None:
    seed_document()
    save_annotation("a1", quote="候鸟迁徙", note="<script>alert(1)</script>\n- 不是列表")
    save_annotation("a2", quote="湿地的春秋两季", fragment="epubcfi(/6/4!/4/2,/1:0,/1:10)", doc_format="epub")
    seed_card()
    document = store.load_document(DOC_ID)
    text = obsidian.build_document_markdown(
        document=document,
        annotations=store.list_annotations(DOC_ID),
        cards_list=cards.list_cards(None, limit=100),
        deck_names={deck.id: deck.name for deck in cards.list_decks()},
    )

    assert text.startswith("---\n")
    assert 'title: "迁徙笔记.pdf"' in text
    assert "jsr_generated: true" in text
    assert f'jsr_doc_id: "{DOC_ID}"' in text
    assert f'jsr_reader_url: "http://127.0.0.1:8000/?doc={DOC_ID}"' in text
    assert "jsr_annotation_count: 2" in text and "jsr_card_count: 1" in text

    assert "## 标注（2）" in text
    assert "### 第 1 页 · 备注" in text
    assert "> 候鸟迁徙" in text
    # User text stays text.
    assert "<script>" not in text
    assert "备注：\\<script\\>alert(1)\\</script\\>" in text
    assert "\\- 不是列表" in text
    assert f"[回到原文](http://127.0.0.1:8000/?doc={DOC_ID}&page=1)" in text
    assert "<!-- jsr:annotation:urn:justasimple-reader:annotation:a1 -->" in text

    # An EPUB annotation has no page number but still links to the document.
    assert "### 位置 · 高亮" in text
    assert "> 湿地的春秋两季" in text

    assert "## 卡片（1）" in text
    assert "**正面**" in text and "候鸟靠什么定位？" in text
    assert "**背面**" in text and "太阳与地磁场" in text
    assert "已启用 · 牌组：默认牌组 · 来源：第 1 页" in text
    assert f"[回到原文](http://127.0.0.1:8000/?doc={DOC_ID}&chunk={DOC_ID}_p1_0&page=1)" in text
    assert "<!-- jsr:card:card_" in text


def test_markdown_without_entries_says_so() -> None:
    seed_document()
    text = obsidian.build_document_markdown(
        document=store.load_document(DOC_ID),
        annotations=[],
        cards_list=[],
        deck_names={},
    )
    assert "这份资料还没有标注或关联卡片" in text
    assert "jsr_annotation_count: 0" in text and "jsr_card_count: 0" in text


def test_an_unsafe_reader_base_emits_no_links(monkeypatch: pytest.MonkeyPatch) -> None:
    seed_document()
    monkeypatch.setenv("READER_URL", "https://reader.example.com")
    save_annotation("a1", quote="候鸟迁徙")
    text = obsidian.build_document_markdown(
        document=store.load_document(DOC_ID),
        annotations=store.list_annotations(DOC_ID),
        cards_list=[],
        deck_names={},
    )
    assert 'jsr_reader_url: ""' in text
    assert "reader.example.com" not in text
    assert "回到原文" not in text


# --- writing ----------------------------------------------------------------


def test_export_writes_one_file_and_updates_it_in_place(export_dir: Path) -> None:
    seed_document()
    save_annotation("a1", quote="候鸟迁徙")
    unrelated = export_dir / "my-own-note.md"
    unrelated.write_text("# 我的笔记\n", encoding="utf-8")

    first = obsidian.export_document(DOC_ID)
    target = export_dir / f"jsr-{DOC_ID}.md"
    assert first["filename"] == f"jsr-{DOC_ID}.md"
    assert first["annotations"] == 1 and first["cards"] == 0
    assert target.is_file()
    before = target.read_text(encoding="utf-8")
    assert "> 候鸟迁徙" in before

    # Exporting again without changes reproduces the same bytes and adds no file.
    obsidian.export_document(DOC_ID)
    assert target.read_text(encoding="utf-8") == before
    assert sorted(path.name for path in export_dir.iterdir()) == sorted(
        [f"jsr-{DOC_ID}.md", "my-own-note.md"]
    )
    # A hand-written file in the same folder is never touched.
    assert unrelated.read_text(encoding="utf-8") == "# 我的笔记\n"

    # New annotation: same file, refreshed in place.
    save_annotation("a2", quote="湿地停歇影响迁徙时间")
    second = obsidian.export_document(DOC_ID)
    assert second["annotations"] == 2
    updated = target.read_text(encoding="utf-8")
    assert "> 湿地停歇影响迁徙时间" in updated
    assert len(list(export_dir.glob("jsr-*.md"))) == 1
    assert unrelated.read_text(encoding="utf-8") == "# 我的笔记\n"


def test_export_refuses_to_overwrite_a_file_it_did_not_generate(export_dir: Path) -> None:
    seed_document()
    target = export_dir / f"jsr-{DOC_ID}.md"
    target.write_text("# 自己写的同名笔记\n", encoding="utf-8")

    with pytest.raises(obsidian.ObsidianConflict, match="不是本工具生成"):
        obsidian.export_document(DOC_ID)
    assert target.read_text(encoding="utf-8") == "# 自己写的同名笔记\n"


def test_export_refuses_a_symlinked_target(export_dir: Path, tmp_path: Path) -> None:
    seed_document()
    outside = tmp_path / "outside.md"
    outside.write_text("outside\n", encoding="utf-8")
    (export_dir / f"jsr-{DOC_ID}.md").symlink_to(outside)

    with pytest.raises(obsidian.ObsidianConflict, match="符号链接"):
        obsidian.export_document(DOC_ID)
    assert outside.read_text(encoding="utf-8") == "outside\n"


def test_export_only_ever_creates_the_document_file(export_dir: Path) -> None:
    seed_document()
    save_annotation("a1", quote="候鸟迁徙")
    seed_card()
    obsidian.export_document(DOC_ID)
    names = sorted(path.name for path in export_dir.iterdir())
    assert names == [f"jsr-{DOC_ID}.md"]
    assert not list(export_dir.glob(".*.tmp"))


# --- API --------------------------------------------------------------------


def test_obsidian_endpoints(
    export_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_document()
    save_annotation("a1", quote="候鸟迁徙")
    seed_card()
    with TestClient(main_module.app) as client:
        status = client.get("/api/integrations/obsidian").json()
        assert status["available"] is True and status["dir"] == str(export_dir)
        integrations = client.get("/api/integrations/status").json()
        assert integrations["obsidian"]["available"] is True

        exported = client.post(f"/api/documents/{DOC_ID}/export/obsidian")
        assert exported.status_code == 200
        payload = exported.json()
        assert payload["filename"] == f"jsr-{DOC_ID}.md"
        assert payload["annotations"] == 1 and payload["cards"] == 1
        assert (export_dir / payload["filename"]).is_file()

        # Exporting twice is still one file.
        assert client.post(f"/api/documents/{DOC_ID}/export/obsidian").status_code == 200
        assert len(list(export_dir.glob("jsr-*.md"))) == 1

        assert client.post("/api/documents/deadbeefdead/export/obsidian").status_code == 404

    monkeypatch.delenv("OBSIDIAN_EXPORT_DIR", raising=False)
    with TestClient(main_module.app) as client:
        assert client.get("/api/integrations/obsidian").json()["available"] is False
        disabled = client.post(f"/api/documents/{DOC_ID}/export/obsidian")
        assert disabled.status_code == 409
        assert "OBSIDIAN_EXPORT_DIR" in disabled.json()["detail"]
        assert json.loads(disabled.text)["detail"]
