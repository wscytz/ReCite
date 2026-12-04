"""Read-only exports: a restorable backup archive, cards, and portable copies.

The archive is a restore unit: a consistent SQLite snapshot plus the original
documents. LanceDB is deliberately excluded; it is rebuilt from ``app.db`` on
the next start, and copying it while the worker writes is not useful.

Alongside it sit the formats meant to be read elsewhere: cards as Markdown or
an Anki package, every annotation as Markdown with links back to its page, and
the whole learning library as one JSON document.
"""

from __future__ import annotations

import dataclasses
import html
import json
import re
import sqlite3
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import genanki

from . import annotations, cards, db, paths, store, zotero
from .markdown import markdown_text, quote_block

EXPORT_FORMAT = "recite-backup"
EXPORT_VERSION = 1
ANKI_MODEL_ID = 1_759_328_101
ANKI_MODEL_NAME = "ReCite"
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

RESTORE_NOTE = """ReCite — 本地备份

1. 停止正在运行的服务。
2. 把本压缩包中的 app.db 与 docs/ 解压到 backend/data/，覆盖同名内容。
3. 启动 ./start.sh；检索索引会自动重建。

lancedb/ 不在备份中，它是可重建缓存。
备份包含用户资料与学习数据，请妥善保管，不要上传到公开位置。
"""


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def backup_filename() -> str:
    return f"recite-backup-{_stamp()}.zip"


def cards_filename() -> str:
    return f"recite-cards-{_stamp()}.md"


def anki_filename() -> str:
    return f"recite-cards-{_stamp()}.apkg"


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
                tags=["recite", card["status"]],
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


# --- portable exports -------------------------------------------------------

LIBRARY_FORMAT = "recite-library"
LIBRARY_VERSION = 1
MOTIVATION_LABELS = {
    "highlighting": "高亮",
    "commenting": "备注",
    "note-taking": "笔记",
    "bookmarking": "书签",
}
def library_filename() -> str:
    return f"recite-library-{_stamp()}.json"


def annotations_filename() -> str:
    return f"recite-annotations-{_stamp()}.md"


def _load(raw: Any, default: Any) -> Any:
    try:
        value = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


_ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\[^\s\"'<>|]+|/(?:Users|home|private|var|tmp|opt|etc|Volumes|root|srv|mnt)/[^\s\"'<>|,;:)]+)"
)


def _strip_local_paths(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    cleaned = value
    for root in (paths.DATA_DIR, paths.PROJECT_DIR):
        cleaned = cleaned.replace(str(root), "<local>")
    return _ABS_PATH_RE.sub("<path>", cleaned)


def _inline_markdown(value: Any) -> str:
    return markdown_text(str(value or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip())


def library_export() -> dict[str, Any]:
    """Everything the user made or learned, as readable JSON.

    A portable companion to the restorable backup archive: documents with
    their tables of contents and annotations, decks, cards with their replayed
    FSRS state, the append-only review log, tutor sessions, whiteboards and
    podcast scripts. Chunk text is left out (it is rebuilt from the source
    files), and so are settings, usage accounting and local filesystem paths.
    """

    store.ensure_data_dirs()
    with db.connect() as connection:
        # One read transaction, so every table shows the same moment.
        connection.execute("BEGIN")
        doc_metas = store.list_documents_in(connection)
        tocs = store.load_tocs_in(connection)
        decks = cards.list_decks(connection)
        annotation_rows = connection.execute(
            "SELECT doc_id, annotation_json FROM annotations ORDER BY created_at, id"
        ).fetchall()
        reviews = [
            {
                "seq": int(row["seq"]),
                "card_id": str(row["card_id"]),
                "op": str(row["op"]),
                "target_seq": row["target_seq"],
                "rating": row["rating"],
                "reviewed_at": str(row["reviewed_at"]),
                "duration_ms": row["duration_ms"],
                "context": _load(row["context_json"], {}),
            }
            for row in connection.execute(
                "SELECT seq, card_id, op, target_seq, rating, reviewed_at, duration_ms,"
                " context_json FROM reviews ORDER BY seq"
            )
        ]
        all_cards = cards.all_cards(connection)
        boards = [
            {
                "id": str(row["id"]),
                "title": str(row["title"]),
                "graph": _load(row["graph_json"], {"nodes": [], "edges": []}),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in connection.execute("SELECT * FROM boards ORDER BY created_at, id")
        ]
        podcasts = [
            {
                "id": str(row["id"]),
                "title": str(row["title"]),
                "doc_ids": _load(row["doc_ids_json"], []),
                "focus": str(row["focus"]),
                "status": str(row["status"]),
                "script": _load(row["script_json"], {}),
                "timeline": _load(row["timeline_json"], []),
                "duration_ms": int(row["duration_ms"]),
                "error": _strip_local_paths(row["error"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in connection.execute("SELECT * FROM podcasts ORDER BY created_at, id")
        ]
        tutor_sessions = [
            {
                "id": str(row["id"]),
                "doc_ids": _load(row["doc_ids_json"], []),
                "state": str(row["state"]),
                "attempt_count": int(row["attempt_count"]),
                "turns": int(row["turns"]),
                "topic": str(row["topic"]),
                "probe": str(row["probe"]),
                "misconception": row["misconception"],
                "source": _load(row["source_json"], {}),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in connection.execute("SELECT * FROM tutor_sessions ORDER BY created_at, id")
        ]
        connection.execute("COMMIT")

    annotations_by_doc: dict[str, list[dict[str, Any]]] = {}
    for row in annotation_rows:
        annotation = _load(row["annotation_json"], {})
        if annotation:
            annotations_by_doc.setdefault(str(row["doc_id"]), []).append(annotation)

    documents = []
    for meta in reversed(doc_metas):
        entry = dict(meta)
        entry["error"] = _strip_local_paths(entry.get("error"))
        entry["context_error"] = _strip_local_paths(entry.get("context_error"))
        entry["toc"] = tocs.get(meta["id"], [])
        entry["annotations"] = annotations_by_doc.get(meta["id"], [])
        documents.append(entry)

    return {
        "format": LIBRARY_FORMAT,
        "version": LIBRARY_VERSION,
        "exported_at": db.utcnow(),
        "schema_version": db.SCHEMA_VERSION,
        "counts": {
            "documents": len(documents),
            "annotations": sum(len(entry["annotations"]) for entry in documents),
            "decks": len(decks),
            "cards": len(all_cards),
            "reviews": len(reviews),
            "tutor_sessions": len(tutor_sessions),
            "boards": len(boards),
            "podcasts": len(podcasts),
        },
        "documents": documents,
        "decks": [dataclasses.asdict(deck) for deck in decks],
        "cards": all_cards,
        "reviews": reviews,
        "tutor_sessions": tutor_sessions,
        "boards": boards,
        "podcasts": podcasts,
    }


def library_json() -> str:
    return json.dumps(library_export(), ensure_ascii=False, indent=2)


def _local_time(value: Any) -> str:
    raw = str(value or "").strip()
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _back_links(document: dict[str, Any], page: int | None, reader_base: str) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    doc_id = str(document["id"])
    if reader_base:
        params: dict[str, str] = {"doc": doc_id}
        if page:
            params["page"] = str(page)
        links.append(("回到原文", f"{reader_base}/?{urlencode(params)}"))

    external = document.get("external_source")
    if document.get("format") == "pdf" and isinstance(external, dict) and external.get("provider") == "zotero":
        try:
            links.append(
                ("在 Zotero 中打开", zotero.open_pdf_url(str(external.get("attachment_key") or ""), page))
            )
        except zotero.ZoteroError:
            pass
    return links


def _annotation_block(
    annotation: dict[str, Any],
    document: dict[str, Any],
    reader_base: str,
) -> list[str]:
    target = annotation.get("target") if isinstance(annotation.get("target"), dict) else {}
    selectors = [item for item in (target.get("selector") or []) if isinstance(item, dict)]
    page = annotations.page_from_selectors(selectors)
    quote = next(
        (str(item.get("exact")) for item in selectors if item.get("type") == "TextQuoteSelector" and item.get("exact")),
        "",
    )
    bodies = [
        item
        for item in (annotation.get("body") or [])
        if isinstance(item, dict) and item.get("type") == "TextualBody" and str(item.get("value") or "").strip()
    ]
    notes = [str(item["value"]).strip() for item in bodies if item.get("purpose") != "tagging"]
    tags = [str(item["value"]).strip() for item in bodies if item.get("purpose") == "tagging"]

    motivation = str(annotation.get("motivation") or "highlighting")
    unit = "节" if document.get("format") == "md" else "页"
    header = " · ".join(
        part
        for part in (
            f"**第 {page} {unit}**" if page else "",
            MOTIVATION_LABELS.get(motivation, motivation),
            _inline_markdown(_local_time(annotation.get("created"))),
        )
        if part
    )

    lines = [f"- {header}"]
    if quote:
        lines += quote_block(quote, indent="  ")
        lines.append("")

    blocks: list[list[str]] = []
    for note in notes:
        note_lines = markdown_text(note).split("\n")
        blocks.append(["  备注：" + note_lines[0]] + ["  " + line for line in note_lines[1:]])
    if tags:
        escaped_tags = [
            _inline_markdown(tag if tag.startswith("#") else f"#{tag}")
            for tag in tags
        ]
        blocks.append(["  标签：" + " ".join(tag for tag in escaped_tags if tag)])
    for block in blocks:
        lines += block + [""]

    links = _back_links(document, page, reader_base)
    if links:
        lines.append("  " + " · ".join(f"[{label}]({url})" for label, url in links))
    lines.append("")
    return lines


def annotations_markdown(reader_base: str = "") -> str:
    """Every annotation as Markdown, grouped by document.

    Each entry keeps the quote that locates it again when the layout moves,
    the note, and links back to the page in the reader and (for PDFs imported
    from Zotero) in Zotero.
    """

    documents = {document["id"]: document for document in store.list_documents()}
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT doc_id, annotation_json FROM annotations ORDER BY created_at, id"
        ).fetchall()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        annotation = _load(row["annotation_json"], {})
        if annotation and str(row["doc_id"]) in documents:
            grouped.setdefault(str(row["doc_id"]), []).append(annotation)

    total = sum(len(items) for items in grouped.values())
    lines = ["# 标注与笔记", "", f"> 导出时间：{db.utcnow()} · 共 {total} 条", ""]
    ordered = sorted(
        (document for document in documents.values() if grouped.get(document["id"])),
        key=lambda document: (document["created_at"], document["id"]),
    )
    for document in ordered:
        items = grouped[document["id"]]
        lines += [f"## {markdown_text(document['name'])}", "", f"共 {len(items)} 条", ""]
        for annotation in items:
            lines += _annotation_block(annotation, document, reader_base)

    if not ordered:
        lines += ["还没有标注。在阅读器里框选原文即可添加。", ""]
    return "\n".join(lines).rstrip() + "\n"
