"""Backup archive and Markdown card export."""

from __future__ import annotations

import sqlite3
import zipfile

from fastapi.testclient import TestClient

import app.main as main_module
from app import cards, export, store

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
