"""Backup archive and Markdown card export."""

from __future__ import annotations

import json
import sqlite3
import zipfile

from fastapi.testclient import TestClient

import app.main as main_module
from app import annotations, boards, cards, db, export, podcasts, store, tutor

DOC_ID = "abcdefabcdef"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"


def seed() -> None:
    store.save_document(
        doc_id=DOC_ID,
        source_bytes=PDF_BYTES,
        meta={"name": "导出手册.pdf", "pages": 1},
        chunks=[
            {
                "id": f"{DOC_ID}_p1_0",
                "page": 1,
                "idx": 0,
                "text": "候鸟迁徙",
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
            }
        ],
    )
    card = cards.create_card(
        front="候鸟靠什么定位？",
        back="太阳与地磁场",
        source={"doc_id": DOC_ID, "doc_name": "导出手册.pdf", "page": 1},
    )
    cards.update_card(card["id"], status="active")


def test_cards_markdown_groups_and_includes_source() -> None:
    seed()
    text = export.cards_markdown()
    assert "# 复习卡片" in text
    assert "候鸟靠什么定位？" in text
    assert "太阳与地磁场" in text
    assert "导出手册.pdf · 第 1 页" in text
    assert "## 已启用（1）" in text


def test_backup_archive_is_consistent_and_restorable(tmp_path) -> None:
    seed()
    destination = tmp_path / "backup.zip"
    manifest = export.write_backup_archive(destination)

    assert manifest["format"] == export.EXPORT_FORMAT
    assert manifest["counts"]["documents"] == 1
    assert manifest["counts"]["cards"] == 1

    with zipfile.ZipFile(destination) as archive:
        names = set(archive.namelist())
        assert {"app.db", "manifest.json", "README.txt"} <= names
        assert f"docs/{DOC_ID}/source.pdf" in names
        restored = tmp_path / "restored"
        archive.extract("app.db", restored)

    with sqlite3.connect(restored / "app.db") as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0


def test_cards_apkg_contains_front_back_and_source(tmp_path) -> None:
    seed()
    destination = tmp_path / "cards.apkg"
    assert export.write_cards_apkg(destination) == 1

    with zipfile.ZipFile(destination) as archive:
        names = archive.namelist()
        collection = (
            "collection.anki21"
            if "collection.anki21" in names
            else "collection.anki2"
        )
        assert collection in names
        archive.extract(collection, tmp_path / "anki")

    with sqlite3.connect(tmp_path / "anki" / collection) as connection:
        fields = connection.execute("SELECT flds FROM notes").fetchone()[0]
    assert "候鸟靠什么定位？" in fields
    assert "太阳与地磁场" in fields
    assert "导出手册.pdf" in fields


def test_export_endpoints_are_downloads() -> None:
    seed()
    with TestClient(main_module.app) as client:
        markdown = client.get("/api/export/cards.md")
        assert markdown.status_code == 200
        assert "attachment" in markdown.headers["content-disposition"]
        assert "justasimple-reader-cards-" in markdown.headers["content-disposition"]
        assert "候鸟靠什么定位？" in markdown.text

        backup = client.get("/api/export/backup.zip")
        assert backup.status_code == 200
        assert backup.headers["content-type"] == "application/zip"
        assert "justasimple-reader-backup-" in backup.headers["content-disposition"]
        assert backup.content[:2] == b"PK"

        apkg = client.get("/api/export/cards.apkg")
        assert apkg.status_code == 200
        assert apkg.headers["content-type"] == "application/octet-stream"
        assert "justasimple-reader-cards-" in apkg.headers["content-disposition"]
        assert apkg.content[:2] == b"PK"
        assert client.get("/api/export/cards.apkg?status=nope").status_code == 422


def test_portable_export_endpoints_are_downloads() -> None:
    seed_library()
    with TestClient(main_module.app) as client:
        notes = client.get("/api/export/annotations.md")
        assert notes.status_code == 200
        assert notes.headers["content-type"].startswith("text/markdown")
        assert "attachment" in notes.headers["content-disposition"]
        assert "justasimple-reader-annotations-" in notes.headers["content-disposition"]
        assert "## 导出手册.pdf" in notes.text
        # Links point at the address the page was opened from.
        assert "(http://testserver/?doc=abcdefabcdef&page=1)" in notes.text

        library = client.get("/api/export/library.json")
        assert library.status_code == 200
        assert library.headers["content-type"].startswith("application/json")
        assert "attachment" in library.headers["content-disposition"]
        assert "justasimple-reader-library-" in library.headers["content-disposition"]
        assert library.json()["counts"]["documents"] == 3

        # Both only read: the exports themselves queue nothing.
        def job_count() -> int:
            with sqlite3.connect(db.paths.DB_PATH) as connection:
                return connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

        before = job_count()
        client.get("/api/export/annotations.md")
        client.get("/api/export/library.json")
        assert job_count() == before


# --- portable exports: one JSON document, annotations as Markdown -----------


ZOTERO_DOC_ID = "feedfacefeed"
EPUB_DOC_ID = "0badcafe0bad"
ZOTERO_KEY = "AB12CD34"
ANNOTATED_AT = "2026-12-04T02:00:00Z"


def _annotation(doc_id: str, annotation_id: str, quote: str, note: str, *, fragment: str, fmt: str = "pdf") -> None:
    store.save_annotation(
        doc_id,
        annotations.normalize_annotation(
            {
                "motivation": "commenting" if note else "highlighting",
                "target": {
                    "source": doc_id,
                    "selector": [
                        {"type": "FragmentSelector", "value": fragment},
                        {"type": "TextQuoteSelector", "exact": quote, "prefix": "", "suffix": ""},
                    ],
                },
                "body": note,
            },
            doc_id=doc_id,
            doc_format=fmt,
            annotation_id=annotation_id,
            now=ANNOTATED_AT,
            page_count=1,
        ),
        annotation_id=annotation_id,
        created_at=ANNOTATED_AT,
    )


def seed_library() -> dict:
    """A library with a bit of everything: three documents, annotations, a
    reviewed-and-undone card, a board, a tutor session and a podcast."""

    seed()
    # Text that exists only as a chunk: the portable export must not carry it.
    store.replace_page(
        DOC_ID,
        1,
        [
            {
                "id": f"{DOC_ID}_p1_0",
                "page": 1,
                "idx": 0,
                "text": "这段文字只存在于检索片段里ZEBRA",
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
            }
        ],
    )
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
    store.create_document(
        doc_id=EPUB_DOC_ID,
        source_bytes=b"PK\x03\x04 not really an epub",
        name="迁徙手册.epub",
        fmt="epub",
        status="ready",
    )

    _annotation(DOC_ID, "a1", "候鸟迁徙", "<script>alert(1)</script>\n- 不是列表\n# 不是标题", fragment="page=1")
    _annotation(ZOTERO_DOC_ID, "z1", "滨海湿地是候鸟迁徙途中的重要停歇地", "停歇地很关键", fragment="page=1")
    _annotation(
        EPUB_DOC_ID,
        "e1",
        "湿地的春秋两季",
        "书签备注",
        fragment="epubcfi(/6/4!/4/2,/1:0,/1:10)",
        fmt="epub",
    )

    card = cards.list_cards("active")[0]
    cards.review_card(card["id"], 3)
    cards.undo_review(card["id"])

    board = boards.create_board("迁徙白板")
    boards.save_board(
        board["id"],
        title="迁徙白板",
        graph={
            "nodes": [
                {"id": "n1", "type": "concept", "position": {"x": 0, "y": 0}, "data": {"text": "地磁场"}}
            ],
            "edges": [],
        },
    )
    tutor.create_session([DOC_ID], "候鸟迁徙")
    podcasts.create_podcast([DOC_ID], title="迁徙播客", focus="路线与停歇地")
    db.set_setting("zotero.auto_import.seen", '["SEENKEY1"]')
    return {"card_id": card["id"], "board_id": board["id"]}


def test_library_json_is_the_whole_learning_library() -> None:
    seeded = seed_library()
    payload = json.loads(export.library_json())

    assert payload["format"] == export.LIBRARY_FORMAT and payload["version"] == 1
    assert payload["counts"] == {
        "documents": 3,
        "annotations": 3,
        "decks": 1,
        "cards": 1,
        "reviews": 2,
        "tutor_sessions": 1,
        "boards": 1,
        "podcasts": 1,
    }

    documents = {document["id"]: document for document in payload["documents"]}
    assert documents[DOC_ID]["name"] == "导出手册.pdf" and documents[DOC_ID]["toc"] == []
    assert [item["id"] for item in documents[DOC_ID]["annotations"]] == [
        "urn:justasimple-reader:annotation:a1"
    ]
    # The stored W3C annotation is exported as is, selectors included.
    selector_types = [
        selector["type"] for selector in documents[DOC_ID]["annotations"][0]["target"]["selector"]
    ]
    assert selector_types == ["FragmentSelector", "TextQuoteSelector"]
    assert documents[ZOTERO_DOC_ID]["external_source"]["attachment_key"] == ZOTERO_KEY
    assert documents[EPUB_DOC_ID]["format"] == "epub"

    # The review log is complete and in order, the undo row included.
    assert [(row["op"], row["rating"]) for row in payload["reviews"]] == [("review", 3), ("undo", None)]
    assert payload["reviews"][1]["target_seq"] == payload["reviews"][0]["seq"]
    # The card carries the state the app computes from that log.
    card = payload["cards"][0]
    assert card["id"] == seeded["card_id"] and card["status"] == "active"
    assert card["fsrs"]["reps"] == 0

    assert payload["decks"][0]["id"] == "default" and payload["decks"][0]["name"] == "默认牌组"
    assert payload["boards"][0]["id"] == seeded["board_id"]
    assert payload["boards"][0]["graph"]["nodes"][0]["data"]["text"] == "地磁场"
    assert payload["tutor_sessions"][0]["topic"] == "候鸟迁徙"
    assert payload["tutor_sessions"][0]["state"] == "diagnostic"
    assert payload["podcasts"][0] == {
        "id": payload["podcasts"][0]["id"],
        "title": "迁徙播客",
        "doc_ids": [DOC_ID],
        "focus": "路线与停歇地",
        "status": "queued",
        "script": {},
        "timeline": [],
        "duration_ms": 0,
        "error": None,
        "created_at": payload["podcasts"][0]["created_at"],
        "updated_at": payload["podcasts"][0]["updated_at"],
    }

    # Portable learning data only: no chunk text, no settings, no file paths.
    raw = export.library_json()
    assert "只存在于检索片段里ZEBRA" not in raw
    assert "SEENKEY1" not in raw


def test_annotations_markdown_keeps_quotes_notes_and_way_back() -> None:
    seed_library()
    text = export.annotations_markdown("http://127.0.0.1:8000")
    lines = text.split("\n")

    assert lines[0] == "# 标注与笔记"
    assert "> 导出时间：" in lines[2] and lines[2].endswith("共 3 条")
    # One section per annotated document; documents without annotations have none.
    headings = [line for line in lines if line.startswith("## ")]
    assert sorted(headings) == sorted(
        ["## 导出手册.pdf", "## Zotero 迁徙研究.pdf", "## 迁徙手册.epub"]
    )
    sections = {}
    positions = [index for index, line in enumerate(lines) if line.startswith("## ")]
    for order, start in enumerate(positions):
        end = positions[order + 1] if order + 1 < len(positions) else len(lines)
        # heading, blank, "共 N 条", blank, then the entries
        sections[lines[start]] = lines[start + 4 : end]

    block = sections["## 导出手册.pdf"]
    header = block[0]
    assert header.startswith("- **第 1 页** · 备注 · 2026-12-04 ")
    # The quote that finds the highlight again, quoted inside the list item.
    assert block[1] == "  > 候鸟迁徙"
    # Notes stay notes: no HTML, no list or heading smuggled in by the text.
    assert "<script>" not in text
    assert "  备注：\\<script\\>alert(1)\\</script\\>" in block
    assert "  \\- 不是列表" in block and "  \\# 不是标题" in block
    assert f"  [回到原文](http://127.0.0.1:8000/?doc={DOC_ID}&page=1)" in block

    zotero_block = sections["## Zotero 迁徙研究.pdf"]
    assert zotero_block[0].startswith("- **第 1 页** · 备注 · ")
    assert "  > 滨海湿地是候鸟迁徙途中的重要停歇地" in zotero_block
    assert "  备注：停歇地很关键" in zotero_block
    # Zotero PDFs link on to the attachment itself, on the same page.
    assert (
        f"  [回到原文](http://127.0.0.1:8000/?doc={ZOTERO_DOC_ID}&page=1)"
        f" · [在 Zotero 中打开](zotero://open-pdf/library/items/{ZOTERO_KEY}?page=1)"
    ) in zotero_block
    assert text.count("在 Zotero 中打开") == 1

    # An EPUB annotation has no page: it links to the book and says so.
    epub_block = sections["## 迁徙手册.epub"]
    assert epub_block[0].startswith("- 备注 · 2026-12-04 ")
    assert f"  [回到原文](http://127.0.0.1:8000/?doc={EPUB_DOC_ID})" in epub_block

    # Without a reader address there is nothing to link back to.
    assert "回到原文" not in export.annotations_markdown("")


def test_annotations_markdown_on_an_empty_library_is_empty_but_valid() -> None:
    text = export.annotations_markdown("http://127.0.0.1:8000")
    assert "共 0 条" in text and "还没有标注" in text
    assert "## " not in text
