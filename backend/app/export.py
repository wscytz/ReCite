"""Read-only exports: a restorable backup archive and Markdown cards.

The archive is a restore unit: a consistent SQLite snapshot plus the original
documents. LanceDB is deliberately excluded; it is rebuilt from ``app.db`` on
the next start, and copying it while the worker writes is not useful.
"""

from __future__ import annotations

import html
import json
import sqlite3
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import genanki

from . import cards, db, paths

EXPORT_FORMAT = "justasimple-reader-backup"
EXPORT_VERSION = 1
ANKI_MODEL_ID = 1_759_328_101
ANKI_MODEL_NAME = "Just a Simple Reader"
ANKI_MODEL_CSS = """
.card {
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  font-size: 16px;
  line-height: 1.65;
  color: #222;
  text-align: left;
}
.jssr-source {
  margin-top: 12px;
  padding-top: 8px;
  border-top: 1px solid #ddd;
  color: #777;
  font-size: 12px;
}
"""
CARD_STATUS_LABELS = {
    "pending": "待审",
    "active": "已启用",
    "suspended": "已暂停",
}

RESTORE_NOTE = """Just a Simple Reader — 本地备份

1. 停止正在运行的服务。
2. 把本压缩包中的 app.db 与 docs/ 解压到 backend/data/，覆盖同名内容。
3. 启动 ./start.sh；检索索引会自动重建。

lancedb/ 不在备份中，它是可重建缓存。
备份包含用户资料与学习数据，请妥善保管，不要上传到公开位置。
"""


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def backup_filename() -> str:
    return f"justasimple-reader-backup-{_stamp()}.zip"


def cards_filename() -> str:
    return f"justasimple-reader-cards-{_stamp()}.md"


def anki_filename() -> str:
    return f"justasimple-reader-cards-{_stamp()}.apkg"


def cards_markdown() -> str:
    all_cards = cards.list_cards(limit=2000)
    lines: list[str] = [
        "# 复习卡片",
        "",
        f"> 导出时间：{db.utcnow()} · 共 {len(all_cards)} 张",
    ]

    for status in ("pending", "active", "suspended"):
        group = [card for card in all_cards if card["status"] == status]
        if not group:
            continue
        lines += ["", f"## {CARD_STATUS_LABELS[status]}（{len(group)}）"]
        for card in group:
            lines += [
                "",
                "**正面**",
                "",
                card["front"],
                "",
                "**背面**",
                "",
                card["back"],
            ]
            meta: list[str] = []
            source = card["source"]
            if source.get("doc_name"):
                location = str(source["doc_name"])
                if source.get("page"):
                    location += f" · 第 {source['page']} 页"
                meta.append(f"来源：{location}")
            if card["fsrs"] and card["fsrs"]["due"]:
                meta.append(f"下次到期：{card['fsrs']['due']}")
            if meta:
                lines += ["", "> " + " · ".join(meta)]
            lines += ["", "---"]

    return "\n".join(lines).rstrip() + "\n"


def _anki_field(text: str) -> str:
    return html.escape(text, quote=False).replace("\r\n", "\n").replace("\n", "<br>")


def _anki_deck_id(deck_id: str) -> int:
    value = zlib.crc32(f"justasimple-reader:{deck_id}".encode("utf-8")) & 0x7FFFFFFF
    return value or 1


def _anki_model() -> genanki.Model:
    return genanki.Model(
        ANKI_MODEL_ID,
        ANKI_MODEL_NAME,
        fields=[{"name": "Front"}, {"name": "Back"}, {"name": "Source"}],
        templates=[
            {
                "name": "Card 1",
                "qfmt": "{{Front}}",
                "afmt": (
                    '{{FrontSide}}<hr id="answer"><div>{{Back}}</div>'
                    '{{#Source}}<div class="jssr-source">{{Source}}</div>{{/Source}}'
                ),
            }
        ],
        css=ANKI_MODEL_CSS,
    )


def write_cards_apkg(destination: Path, *, status: str = "active") -> int:
    """Write an Anki package and return the number of exported cards.

    The package carries card text only. FSRS scheduling stays in this app;
    Anki treats the notes as new cards and applies its own scheduler.
    """

    if status not in {"active", "pending", "suspended", "all"}:
        raise ValueError("status 只能是 active / pending / suspended / all。")

    selected = cards.list_cards(None if status == "all" else status, limit=2000)
    decks = {deck.id: deck for deck in cards.list_decks()}
    model = _anki_model()
    packages: dict[str, genanki.Deck] = {}

    for card in selected:
        deck = decks.get(card["deck_id"])
        if deck is None:
            continue
        anki_deck = packages.get(deck.id)
        if anki_deck is None:
            anki_deck = genanki.Deck(_anki_deck_id(deck.id), deck.name)
            packages[deck.id] = anki_deck

        source = card["source"]
        source_text = ""
        if source.get("doc_name"):
            source_text = str(source["doc_name"])
            if source.get("page"):
                source_text += f" · 第 {source['page']} 页"
        elif source.get("session_id"):
            source_text = "来自深学会话"

        anki_deck.add_note(
            genanki.Note(
                model=model,
                fields=[
                    _anki_field(card["front"]),
                    _anki_field(card["back"]),
                    _anki_field(source_text),
                ],
                tags=["justasimple-reader", card["status"]],
                guid=card["id"],
            )
        )

    if not packages:
        default_deck = cards.load_deck(cards.DEFAULT_DECK_ID)
        packages[default_deck.id] = genanki.Deck(
            _anki_deck_id(default_deck.id), default_deck.name
        )

    genanki.Package(list(packages.values())).write_to_file(str(destination))
    return len(selected)


def write_backup_archive(destination: Path) -> dict[str, Any]:
    """Write a zip beside ``destination`` and return its manifest."""

    if not paths.DB_PATH.is_file():
        raise FileNotFoundError("app.db 尚未创建，没有可备份的数据。")

    snapshot = destination.with_suffix(".snapshot.db")
    if snapshot.exists():
        snapshot.unlink()
    source = sqlite3.connect(paths.DB_PATH, timeout=db.BUSY_TIMEOUT_MS / 1000)
    target = sqlite3.connect(snapshot)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()

    try:
        with sqlite3.connect(snapshot) as copy:
            copy.row_factory = sqlite3.Row
            counts = {
                table: int(copy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in (
                    "documents",
                    "chunks",
                    "annotations",
                    "cards",
                    "reviews",
                    "tutor_sessions",
                )
            }
            documents = [
                dict(row)
                for row in copy.execute(
                    "SELECT id, name, kind, format, pages, chunk_count, size, status "
                    "FROM documents ORDER BY created_at"
                )
            ]
        manifest = {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "exported_at": db.utcnow(),
            "schema_version": db.SCHEMA_VERSION,
            "counts": counts,
            "documents": documents,
        }

        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "app.db")
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("README.txt", RESTORE_NOTE)
            if paths.DOCS_DIR.is_dir():
                for file in sorted(paths.DOCS_DIR.rglob("*")):
                    if not file.is_file() or file.name.startswith("."):
                        continue
                    archive.write(file, file.relative_to(paths.DATA_DIR).as_posix())
    finally:
        snapshot.unlink(missing_ok=True)

    return manifest
