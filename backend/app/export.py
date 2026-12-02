"""Read-only exports: a restorable backup archive and Markdown cards.

The archive is a restore unit: a consistent SQLite snapshot plus the original
documents. LanceDB is deliberately excluded; it is rebuilt from ``app.db`` on
the next start, and copying it while the worker writes is not useful.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import cards, db, paths

EXPORT_FORMAT = "justasimple-reader-backup"
EXPORT_VERSION = 1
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
