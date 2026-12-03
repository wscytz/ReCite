"""Phase 4 local bridges: Zotero local API (23119) and AnkiConnect (8765)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import ankiconnect, cards, doctor, store, worker, zotero

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"


@pytest.fixture()
def client() -> TestClient:
    with TestClient(main_module.app) as test_client:
        yield test_client


# --- Zotero security, path containment & deep links -------------------------


def test_zotero_open_pdf_url_uses_attachment_key() -> None:
    assert zotero.open_pdf_url("AB12CD34") == "zotero://open-pdf/library/items/AB12CD34"
    assert zotero.open_pdf_url("AB12CD34", 7) == "zotero://open-pdf/library/items/AB12CD34?page=7"
    with pytest.raises(zotero.ZoteroError):
        zotero.open_pdf_url("not-a-valid-key!")


def test_zotero_rejects_remote_api_base_and_sets_docker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOTERO_API_BASE", "https://api.zotero.org")
    with pytest.raises(zotero.ZoteroError, match="本机地址"):
        zotero.settings()

    monkeypatch.setenv("ZOTERO_API_BASE", "http://host.docker.internal:23119")
    cfg = zotero.settings()
    headers = zotero._request_headers(cfg.api_base)
    assert headers["Host"] == "localhost:23119"
    assert headers["Zotero-API-Version"] == "3"


def test_zotero_imported_file_resolution_and_containment(tmp_path: Path) -> None:
    data_dir = tmp_path / "Zotero"
    storage_item = data_dir / "storage" / "AB12CD34"
    storage_item.mkdir(parents=True)
    pdf = storage_item / "paper.pdf"
    pdf.write_bytes(FIXTURE_PDF.read_bytes())

    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4 secret")
    escape_link = storage_item / "escape.pdf"
    escape_link.symlink_to(outside)

    cfg = zotero.ZoteroConfig(
        api_base="http://127.0.0.1:23119",
        data_dir=data_dir,
        linked_base_dir=None,
        allowed_roots=(),
    )

    resolved, fmt = zotero.resolve_attachment_path(
        {
            "key": "AB12CD34",
            "linkMode": "imported_file",
            "filename": "paper.pdf",
            "contentType": "application/pdf",
        },
        config=cfg,
    )
    assert resolved == pdf.resolve() and fmt == "pdf"

    # imported_url (browser "save to Zotero" snapshot) is also a stored copy.
    resolved_url, fmt_url = zotero.resolve_attachment_path(
        {
            "key": "AB12CD34",
            "linkMode": "imported_url",
            "filename": "paper.pdf",
            "contentType": "application/pdf",
        },
        config=cfg,
    )
    assert resolved_url == pdf.resolve() and fmt_url == "pdf"

    # Path traversal in filename is rejected.
    with pytest.raises(zotero.ZoteroPathError, match="文件名无效"):
        zotero.resolve_attachment_path(
            {
                "key": "AB12CD34",
                "linkMode": "imported_file",
                "filename": "../secret.pdf",
                "contentType": "application/pdf",
            },
            config=cfg,
        )

    # Symlink escaping storage/ is rejected.
    with pytest.raises(zotero.ZoteroPathError, match="越界"):
        zotero.resolve_attachment_path(
            {
                "key": "AB12CD34",
                "linkMode": "imported_file",
                "filename": "escape.pdf",
                "contentType": "application/pdf",
            },
            config=cfg,
        )

    # Missing file yields readable error.
    with pytest.raises(zotero.ZoteroPathError, match="未找到"):
        zotero.resolve_attachment_path(
            {
                "key": "AB12CD34",
                "linkMode": "imported_file",
                "filename": "missing.pdf",
                "contentType": "application/pdf",
            },
            config=cfg,
        )


def test_zotero_linked_file_attachments_prefix_and_containment(tmp_path: Path) -> None:
    linked_root = tmp_path / "ZotMoov"
    nested = linked_root / "2026"
    nested.mkdir(parents=True)
    linked_pdf = nested / "circuits.pdf"
    linked_pdf.write_bytes(FIXTURE_PDF.read_bytes())

    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4 outside")
    escape_symlink = nested / "sym.pdf"
    escape_symlink.symlink_to(outside)

    cfg_no_base = zotero.ZoteroConfig(
        api_base="http://127.0.0.1:23119",
        data_dir=tmp_path / "Zotero",
        linked_base_dir=None,
        allowed_roots=(),
    )
    with pytest.raises(zotero.ZoteroPathError, match="ZOTERO_LINKED_ATTACHMENT_BASE_DIR"):
        zotero.resolve_attachment_path(
            {
                "key": "LK123456",
                "linkMode": "linked_file",
                "path": "attachments:2026/circuits.pdf",
                "contentType": "application/pdf",
            },
            config=cfg_no_base,
        )

    cfg = zotero.ZoteroConfig(
        api_base="http://127.0.0.1:23119",
        data_dir=tmp_path / "Zotero",
        linked_base_dir=linked_root,
        allowed_roots=(),
    )
    # Supports both POSIX and Windows backslash separators after attachments:.
    for rel in ("attachments:2026/circuits.pdf", r"attachments:2026\circuits.pdf"):
        resolved, fmt = zotero.resolve_attachment_path(
            {
                "key": "LK123456",
                "linkMode": "linked_file",
                "path": rel,
                "contentType": "application/pdf",
            },
            config=cfg,
        )
        assert resolved == linked_pdf.resolve() and fmt == "pdf"

    # Absolute path inside allowed root succeeds; outside is rejected.
    resolved_abs, _ = zotero.resolve_attachment_path(
        {
            "key": "LK123456",
            "linkMode": "linked_file",
            "path": str(linked_pdf),
            "contentType": "application/pdf",
        },
        config=cfg,
    )
    assert resolved_abs == linked_pdf.resolve()

    for bad_path in (
        "attachments:../outside.pdf",
        "attachments:2026/sym.pdf",
        str(outside),
    ):
        with pytest.raises(zotero.ZoteroPathError, match="越界|超出"):
            zotero.resolve_attachment_path(
                {
                    "key": "LK123456",
                    "linkMode": "linked_file",
                    "path": bad_path,
                    "contentType": "application/pdf",
                },
                config=cfg,
            )

    # Unsupported linkMode fails clearly.
    with pytest.raises(zotero.ZoteroPathError, match="imported_file / imported_url / linked_file"):
        zotero.resolve_attachment_path(
            {
                "key": "LK123456",
                "linkMode": "linked_url",
                "url": "https://example.com/a.pdf",
                "contentType": "application/pdf",
            },
            config=cfg,
        )


def test_zotero_api_list_and_idempotent_import(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linked_root = tmp_path / "ZotMoov"
    linked_root.mkdir()
    pdf_file = linked_root / "migratory-birds.pdf"
    original_bytes = FIXTURE_PDF.read_bytes()
    pdf_file.write_bytes(original_bytes)

    monkeypatch.setenv("ZOTERO_DATA_DIR", str(tmp_path / "Zotero"))
    monkeypatch.setenv("ZOTERO_LINKED_ATTACHMENT_BASE_DIR", str(linked_root))

    async def fake_list(*, query: str = "", limit: int = 30, config=None):
        return [
            {
                "attachment_key": "ATT12345",
                "parent_key": "PAR99999",
                "title": "Urban Birdwatching Notes",
                "filename": "migratory-birds.pdf",
                "link_mode": "linked_file",
                "format": "pdf",
                "content_type": "application/pdf",
                "resolvable": True,
                "error": None,
                "zotero_url": "zotero://open-pdf/library/items/ATT12345",
            }
        ]

    async def fake_fetch(attachment_key: str, *, config=None):
        assert attachment_key == "ATT12345"
        return (
            {
                "key": "ATT12345",
                "itemType": "attachment",
                "parentItem": "PAR99999",
                "linkMode": "linked_file",
                "path": "attachments:migratory-birds.pdf",
                "contentType": "application/pdf",
            },
            "Urban Birdwatching Notes",
        )

    monkeypatch.setattr(zotero, "list_attachments", fake_list)
    monkeypatch.setattr(zotero, "fetch_attachment", fake_fetch)

    listed = client.get("/api/integrations/zotero/items")
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 1 and items[0]["already_imported_doc_id"] is None

    # Import once -> 201 queued with external_source pointing to attachmentKey.
    imported = client.post(
        "/api/integrations/zotero/import",
        json={"attachment_key": "ATT12345", "kind": "reference"},
    )
    assert imported.status_code == 201
    payload = imported.json()
    assert payload["already_imported"] is False
    doc = payload["document"]
    assert doc["name"] == "Urban Birdwatching Notes.pdf"
    assert doc["kind"] == "reference"
    assert doc["external_source"] == {
        "provider": "zotero",
        "attachment_key": "ATT12345",
        "parent_key": "PAR99999",
        "link_mode": "linked_file",
    }
    # Zotero's original file was never modified or moved.
    assert pdf_file.is_file() and pdf_file.read_bytes() == original_bytes

    # Worker parses imported document normally.
    worker.main(["--drain"])
    ready = store.load_document(doc["id"])
    assert ready["status"] == "ready" and ready["chunk_count"] > 0

    # Re-importing the same attachmentKey is idempotent (200, no duplicate).
    again = client.post(
        "/api/integrations/zotero/import",
        json={"attachment_key": "ATT12345", "kind": "reference"},
    )
    assert again.status_code == 200
    assert again.json()["already_imported"] is True
    assert again.json()["document"]["id"] == doc["id"]

    # Listing now reflects already_imported_doc_id.
    listed_after = client.get("/api/integrations/zotero/items").json()["items"]
    assert listed_after[0]["already_imported_doc_id"] == doc["id"]


# --- AnkiConnect manual push & idempotency ----------------------------------


def test_ankiconnect_rejects_remote_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANKI_CONNECT_URL", "https://anki.example.com:8765")
    with pytest.raises(ankiconnect.AnkiConnectError, match="本机地址"):
        ankiconnect.settings()


def test_ankiconnect_formats_html_and_zotero_backlink() -> None:
    front, back = ankiconnect.format_note_fields(
        {
            "id": "card_123",
            "front": "<b>欧姆定律</b>\n是什么？",
            "back": "U = RI",
            "source": {"doc_id": "doc1", "doc_name": "电工学.pdf", "page": 5},
        },
        zotero_keys_by_doc={"doc1": "AB12CD34"},
    )
    assert "&lt;b&gt;欧姆定律&lt;/b&gt;<br>是什么？" == front
    assert "电工学.pdf · 第 5 页" in back
    assert 'href="zotero://open-pdf/library/items/AB12CD34?page=5"' in back


def test_ankiconnect_push_is_idempotent_and_explicit(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seed one active card and one pending card.
    active = cards.create_card(
        front="什么是梯度消失？",
        back="反向传播连乘导致浅层梯度趋近于零。",
        source={"doc_name": "深度学习.pdf", "page": 12},
        status="active",
    )
    cards.create_card(
        front="待审草稿",
        back="尚未启用，不应默认推送。",
        status="pending",
    )

    notes_by_tag: dict[str, tuple[int, dict[str, str]]] = {}
    next_id = 1000
    seen_actions: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal next_id
        body = request.read()
        import json

        data = json.loads(body)
        action = data["action"]
        params = data.get("params") or {}
        seen_actions.append(action)

        if action == "createDeck":
            return httpx.Response(200, json={"result": 1, "error": None})
        if action == "modelNames":
            return httpx.Response(200, json={"result": ["Basic", "Just a Simple Reader"], "error": None})
        if action == "modelFieldNames":
            return httpx.Response(200, json={"result": ["Front", "Back"], "error": None})
        if action == "notesInfo":
            notes = params.get("notes") or []
            return httpx.Response(
                200, json={"result": [{"noteId": nid, "cards": [nid]} for nid in notes], "error": None}
            )
        if action == "changeDeck":
            return httpx.Response(200, json={"result": None, "error": None})
        if action == "findNotes":
            query = str(params.get("query", ""))
            matched = [nid for tag, (nid, _fields) in notes_by_tag.items() if tag in query]
            return httpx.Response(200, json={"result": matched, "error": None})
        if action == "addNote":
            note = params["note"]
            next_id += 1
            for tag in note.get("tags", []):
                if tag.startswith("jsr::card::"):
                    notes_by_tag[tag] = (next_id, dict(note["fields"]))
            return httpx.Response(200, json={"result": next_id, "error": None})
        if action == "updateNoteFields":
            note = params["note"]
            for tag, (nid, _fields) in list(notes_by_tag.items()):
                if nid == note["id"]:
                    notes_by_tag[tag] = (nid, dict(note["fields"]))
            return httpx.Response(200, json={"result": None, "error": None})
        return httpx.Response(200, json={"result": None, "error": f"unexpected {action}"})

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(ankiconnect.httpx, "AsyncClient", patched_client)

    # First push creates only the active card (pending excluded by default).
    res1 = client.post("/api/integrations/anki/push", json={"deck_name": "考研电工"})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1 == {
        "deck": "考研电工",
        "created": 1,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "errors": [],
    }
    assert "createDeck" in seen_actions and "addNote" in seen_actions

    # Second push finds the existing note by card tag and updates instead of duplicating.
    res2 = client.post("/api/integrations/anki/push", json={"deck_name": "考研电工"})
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["created"] == 0 and body2["updated"] == 1 and body2["failed"] == 0

    # Local FSRS state & review log were never mutated by pushing.
    reloaded = cards.get_card(active["id"])
    assert reloaded["status"] == "active" and reloaded["fsrs"]["reps"] == 0


def test_integrations_status_and_doctor_handle_offline_gracefully(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Point at an unreachable local port so probe never hangs or touches a live app.
    monkeypatch.setenv("ZOTERO_API_BASE", "http://127.0.0.1:1")
    monkeypatch.setenv("ANKI_CONNECT_URL", "http://127.0.0.1:1")

    status = client.get("/api/integrations/status")
    assert status.status_code == 200
    data = status.json()
    assert data["zotero"]["available"] is False and data["zotero"]["reason"]
    assert data["anki"]["available"] is False and data["anki"]["reason"]

    # Endpoints return 503 with readable Chinese detail when external apps are closed.
    assert client.get("/api/integrations/zotero/items").status_code == 503
    assert client.post("/api/integrations/zotero/import", json={"attachment_key": "AB12CD34"}).status_code == 503

    # Doctor accepts valid loopback bridge config without adding issues or fallbacks.
    info = doctor.snapshot()
    assert not info["issues"]
    assert "Zotero 本地 API" in doctor.render(info)

    # Invalid remote bridge URL is caught by doctor.
    monkeypatch.setenv("ZOTERO_API_BASE", "https://api.zotero.org")
    bad_info = doctor.snapshot()
    assert any("Zotero" in issue for issue in bad_info["issues"])
    assert doctor.exit_code(bad_info) == 1


# --- AnkiConnect note-type resolution and deck migration (regressions) -------


class _FakeAnki:
    """Minimal AnkiConnect collection for the push bridge.

    Mirrors the documented legacy action contract: ``model was not found`` /
    ``deck was not found`` / ``cannot create note because it is a duplicate``.
    """

    def __init__(self, models: dict[str, list[str]] | None = None) -> None:
        self.models = dict(models or {"Basic": ["Front", "Back"]})
        self.decks: dict[str, int] = {"Default": 1}
        self.notes: dict[int, dict[str, Any]] = {}
        self.actions: list[str] = []
        self.pushes: list[dict[str, Any]] = []
        self.created_models: list[str] = []
        self.next_id = 1000

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        import json

        data = json.loads(request.read())
        action = str(data.get("action"))
        params = data.get("params") or {}
        self.actions.append(action)

        def reply(result: Any = None, error: str | None = None) -> httpx.Response:
            return httpx.Response(200, json={"result": result, "error": error})

        try:
            if action == "version":
                return reply(6)
            if action == "deckNames":
                return reply(sorted(self.decks))
            if action == "createDeck":
                deck = str(params["deck"])
                if deck not in self.decks:
                    self.next_id += 1
                    self.decks[deck] = self.next_id
                return reply(self.decks[deck])
            if action == "modelNames":
                return reply(list(self.models))
            if action == "modelFieldNames":
                model = str(params["modelName"])
                if model not in self.models:
                    return reply(error=f"model was not found: {model}")
                return reply(self.models[model])
            if action == "createModel":
                model = str(params["modelName"])
                if model in self.models:
                    return reply(error="model already exists")
                self.models[model] = [str(name) for name in params["inOrderFields"]]
                self.created_models.append(model)
                return reply(None)
            if action == "findNotes":
                query = str(params.get("query") or "")
                matched = [
                    note_id
                    for note_id, note in self.notes.items()
                    if all(f"jsr::card::{tag[11:]}" in query for tag in note["tags"] if tag.startswith("jsr::card::"))
                ]
                return reply(matched)
            if action == "addNote":
                note = params["note"]
                model = str(note["modelName"])
                deck = str(note["deckName"])
                if model not in self.models:
                    return reply(error=f"model was not found: {model}")
                if deck not in self.decks:
                    return reply(error=f"deck was not found: {deck}")
                fields = note.get("fields") or {}
                known = {name.lower() for name in self.models[model]}
                for name in fields:
                    if name.lower() not in known:
                        return reply(error=f"field name {name} is invalid")
                options = note.get("options") or {}
                if not options.get("allowDuplicate"):
                    first = self.models[model][0]
                    for existing in self.notes.values():
                        if existing["deck"] == deck and existing["model"] == model and \
                                existing["fields"].get(first) == fields.get(first):
                            return reply(error="cannot create note because it is a duplicate")
                self.next_id += 1
                self.notes[self.next_id] = {
                    "model": model, "deck": deck, "fields": dict(fields), "tags": list(note.get("tags") or []),
                }
                self.pushes.append({"action": "addNote", "note_id": self.next_id, "model": model,
                                    "deck": deck, "fields": dict(fields)})
                return reply(self.next_id)
            if action == "notesInfo":
                result = []
                for note_id in params.get("notes") or []:
                    note = self.notes.get(int(note_id))
                    if note is None:
                        continue
                    result.append({
                        "noteId": int(note_id), "modelName": note["model"], "tags": list(note["tags"]),
                        "fields": dict(note["fields"]), "cards": [int(note_id)],
                    })
                return reply(result)
            if action == "changeDeck":
                deck = str(params["deck"])
                if deck not in self.decks:
                    return reply(error=f"deck was not found: {deck}")
                for card_id in params.get("cards") or []:
                    if int(card_id) in self.notes:
                        self.notes[int(card_id)]["deck"] = deck
                return reply(None)
            if action == "updateNoteFields":
                note = params["note"]
                target = self.notes.get(int(note["id"]))
                if target is None:
                    return reply(error="note was not found")
                target["fields"].update(note.get("fields") or {})
                self.pushes.append({"action": "update", "note_id": int(note["id"]),
                                    "fields": dict(note.get("fields") or {})})
                return reply(None)
        except KeyError as exc:
            return reply(error=f"parameter {exc} is missing")
        return reply(error=f"unexpected {action}")


@pytest.fixture()
def fake_anki(monkeypatch: pytest.MonkeyPatch) -> Any:
    def install(fake: _FakeAnki) -> _FakeAnki:
        real = httpx.AsyncClient

        def patched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = fake.transport()
            return real(*args, **kwargs)

        monkeypatch.setattr(ankiconnect.httpx, "AsyncClient", patched)
        return fake

    return install


def test_ankiconnect_creates_a_locale_independent_note_type(client: TestClient, fake_anki: Any) -> None:
    """A zh-CN collection has 问答题/正面/背面 and no Basic/Front/Back: push still works."""

    cards.create_card(front="什么是梯度消失？", back="连乘导致梯度趋近于零。", status="active")
    fake = fake_anki(_FakeAnki(models={"问答题": ["正面", "背面"]}))

    first = client.post("/api/integrations/anki/push", json={"deck_name": "考研电工"})
    assert first.status_code == 200, first.text
    assert first.json()["created"] == 1 and first.json()["failed"] == 0
    assert fake.created_models == ["Just a Simple Reader"]
    assert fake.models["Just a Simple Reader"] == ["Front", "Back"]
    assert fake.pushes[0]["model"] == "Just a Simple Reader"
    assert fake.pushes[0]["fields"]["Front"] == "什么是梯度消失？"

    second = client.post("/api/integrations/anki/push", json={"deck_name": "考研电工"})
    assert second.json()["updated"] == 1 and second.json()["created"] == 0
    assert fake.created_models == ["Just a Simple Reader"], "an existing note type must be reused"


def test_ankiconnect_maps_a_configured_existing_note_type(
    client: TestClient, fake_anki: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANKI_NOTE_TYPE", "问答题")
    cards.create_card(front="欧姆定律是什么？", back="U = RI", status="active")
    fake = fake_anki(_FakeAnki(models={"问答题": ["正面", "背面"]}))

    res = client.post("/api/integrations/anki/push", json={})
    assert res.json()["created"] == 1, res.text
    assert fake.created_models == [], "a configured existing note type must not be created"
    assert fake.pushes[0]["model"] == "问答题"
    assert fake.pushes[0]["fields"] == {"正面": "欧姆定律是什么？", "背面": "U = RI"}


def test_ankiconnect_repush_moves_pushed_notes_to_the_target_deck(
    client: TestClient, fake_anki: Any
) -> None:
    cards.create_card(front="A", back="a", status="active")
    fake = fake_anki(_FakeAnki())

    first = client.post("/api/integrations/anki/push", json={"deck_name": "旧牌组"}).json()
    assert first["created"] == 1
    note_id = fake.pushes[0]["note_id"]
    assert fake.notes[note_id]["deck"] == "旧牌组"

    second = client.post("/api/integrations/anki/push", json={"deck_name": "新牌组"})
    assert second.status_code == 200, second.text
    assert second.json() == {"deck": "新牌组", "created": 0, "updated": 1, "skipped": 0, "failed": 0, "errors": []}
    assert fake.notes[note_id]["deck"] == "新牌组", "changing the target deck must move the pushed note"
    assert "changeDeck" in fake.actions and "updateNoteFields" in fake.actions
