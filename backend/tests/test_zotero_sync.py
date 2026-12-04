"""Zotero auto-import of newly saved attachments (opt-in, read-only toward Zotero)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import db, store, worker, zotero, zotero_sync

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"
ORIGINAL = FIXTURE_PDF.read_bytes()


def stamp(offset: timedelta) -> str:
    """A Zotero-style UTC stamp relative to now."""

    return zotero_sync._zotero_stamp(datetime.now(timezone.utc) + offset)


class FakeZotero:
    """Stands in for the local Zotero API: attachments with real files on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.items: dict[str, dict[str, Any]] = {}
        self.available = True
        self.scan_since: list[str | None] = []

    def add(
        self,
        key: str,
        title: str,
        *,
        added: str,
        content: bytes | None = ORIGINAL,
    ) -> dict[str, Any]:
        if content is not None:
            folder = self.root / "storage" / key
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "paper.pdf").write_bytes(content)
        item = {
            "attachment_key": key,
            "parent_key": "PARENT01",
            "title": title,
            "filename": "paper.pdf",
            "link_mode": "imported_file",
            "format": "pdf",
            "content_type": "application/pdf",
            "resolvable": content is not None,
            "error": None if content is not None else "未找到 Zotero 本地附件文件（可能尚未下载到本地）。",
            "zotero_url": f"zotero://open-pdf/library/items/{key}",
            "added_at": added,
            "modified_at": added,
        }
        self.items[key] = item
        return item

    def install(self, monkeypatch: pytest.MonkeyPatch) -> "FakeZotero":
        async def scan(*, since: str | None = None, config: Any = None) -> list[dict[str, Any]]:
            self.scan_since.append(since)
            if not self.available:
                raise zotero.ZoteroUnavailable("无法连接本机 Zotero，请确认 Zotero 已运行并启用本地 API。")
            return [dict(item) for item in self.items.values()]

        async def fetch(attachment_key: str, *, config: Any = None) -> tuple[dict[str, Any], str]:
            if attachment_key not in self.items:
                raise zotero.ZoteroError("Zotero 中不存在该附件。")
            item = self.items[attachment_key]
            return (
                {
                    "key": attachment_key,
                    "itemType": "attachment",
                    "parentItem": item["parent_key"],
                    "linkMode": item["link_mode"],
                    "filename": item["filename"],
                    "contentType": item["content_type"],
                },
                item["title"],
            )

        monkeypatch.setattr(zotero, "scan_attachments", scan)
        monkeypatch.setattr(zotero, "fetch_attachment", fetch)
        monkeypatch.setenv("ZOTERO_DATA_DIR", str(self.root))
        return self


@pytest.fixture()
def fake_zotero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeZotero:
    return FakeZotero(tmp_path / "Zotero").install(monkeypatch)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def zotero_docs() -> list[dict[str, Any]]:
    return zotero_sync._zotero_documents()


def queued_parse_jobs(doc_id: str) -> list[str]:
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT status FROM jobs WHERE type = 'parse' AND dedupe_key = ?",
            (f"parse:{doc_id}",),
        ).fetchall()
    return [str(row["status"]) for row in rows]


# --- off by default ---------------------------------------------------------


def test_auto_import_is_off_until_switched_on(fake_zotero: FakeZotero) -> None:
    fake_zotero.add("OLD00001", "Existing paper", added=stamp(timedelta(days=-3)))

    assert zotero_sync.status()["enabled"] is False
    # While off, a check neither scans Zotero nor touches the library.
    assert run(zotero_sync.check_once()) == []
    assert fake_zotero.scan_since == []
    assert zotero_docs() == []

    # The endpoint that forces a check refuses rather than doing anything.
    with TestClient(main_module.app) as client:
        assert client.post("/api/integrations/zotero/auto-import/check").status_code == 409
        assert client.get("/api/integrations/zotero/auto-import").json()["enabled"] is False


def test_enabling_needs_zotero_running_and_leaves_nothing_half_set(fake_zotero: FakeZotero) -> None:
    fake_zotero.available = False
    with pytest.raises(zotero.ZoteroUnavailable):
        run(zotero_sync.enable())
    state = zotero_sync.status()
    assert state["enabled"] is False and state["known_count"] == 0

    with TestClient(main_module.app) as client:
        response = client.put("/api/integrations/zotero/auto-import", json={"enabled": True})
        assert response.status_code == 503
        assert "Zotero" in response.json()["detail"]
        assert client.get("/api/integrations/zotero/auto-import").json()["enabled"] is False


# --- baseline: only what is saved afterwards comes in -----------------------


def test_only_attachments_saved_after_switching_on_are_imported(fake_zotero: FakeZotero) -> None:
    old = fake_zotero.add("OLD00001", "Already in Zotero", added=stamp(timedelta(days=-3)))

    state = run(zotero_sync.enable())
    assert state["enabled"] is True
    assert state["known_count"] == 1 and state["auto_imported_count"] == 0
    # The baseline lists everything once; it never imports what is already there.
    assert zotero_docs() == []
    assert run(zotero_sync.check_once()) == []
    assert zotero_docs() == []

    # The user saves a new PDF in Zotero.
    new = fake_zotero.add("NEW00001", "Freshly saved paper", added=stamp(timedelta(minutes=1)))
    imported = run(zotero_sync.check_once())
    assert [document["external_source"]["attachment_key"] for document in imported] == ["NEW00001"]

    document = store.load_document(imported[0]["id"])
    assert document["name"] == "Freshly saved paper.pdf"
    assert document["kind"] == "reference" and document["status"] == "queued"
    assert document["external_source"] == {
        "provider": "zotero",
        "attachment_key": "NEW00001",
        "parent_key": "PARENT01",
        "link_mode": "imported_file",
        "auto": True,
    }
    # Parsing goes through the queue like any other document.
    assert queued_parse_jobs(document["id"]) == ["queued"]
    # A copy was taken into the reader; Zotero's own files are untouched.
    assert store.source_path(document["id"], "pdf").read_bytes() == ORIGINAL
    assert (fake_zotero.root / "storage" / "NEW00001" / "paper.pdf").read_bytes() == ORIGINAL
    assert old["attachment_key"] not in {
        item["external_source"]["attachment_key"] for item in zotero_docs()
    }

    # Seen once is enough: later checks do not import it again.
    assert run(zotero_sync.check_once()) == []
    assert len(zotero_docs()) == 1

    # Deleting the document in the reader does not make it come back.
    store.delete_document(document["id"])
    assert run(zotero_sync.check_once()) == []
    assert zotero_docs() == []


def test_manual_and_automatic_import_share_one_idempotent_path(fake_zotero: FakeZotero) -> None:
    run(zotero_sync.enable())
    fake_zotero.add("NEW00001", "Shared path", added=stamp(timedelta(minutes=1)))

    document, already = run(zotero_sync.import_attachment("NEW00001"))
    assert already is False and "auto" not in document["external_source"]
    again, already_again = run(zotero_sync.import_attachment("NEW00001", automatic=True))
    assert already_again is True and again["id"] == document["id"]
    assert len(zotero_docs()) == 1
    # The automatic check now sees the key as imported and leaves it alone.
    assert run(zotero_sync.check_once()) == []
    assert len(zotero_docs()) == 1

    with pytest.raises(zotero.ZoteroError, match="无效"):
        run(zotero_sync.import_attachment("not a key"))


# --- bounds -----------------------------------------------------------------


def test_each_check_imports_at_most_three_and_waits_for_the_rest(fake_zotero: FakeZotero) -> None:
    run(zotero_sync.enable())
    for index in range(5):
        fake_zotero.add(f"NEW0000{index + 1}", f"Paper {index + 1}", added=stamp(timedelta(minutes=1)))

    first = run(zotero_sync.check_once())
    second = run(zotero_sync.check_once())
    third = run(zotero_sync.check_once())
    assert (len(first), len(second), len(third)) == (3, 2, 0)
    # Oldest saved first, so the reading queue follows the order of saving.
    assert [document["name"] for document in first + second] == [
        f"Paper {index}.pdf" for index in range(1, 6)
    ]


def test_a_file_that_never_arrives_is_reported_instead_of_retried_forever(
    fake_zotero: FakeZotero,
) -> None:
    run(zotero_sync.enable())
    # Saved in Zotero, but its file is not on disk yet.
    late = fake_zotero.add("LATE0001", "Still downloading", added=stamp(timedelta(minutes=1)), content=None)

    for _ in range(zotero_sync.MAX_UNRESOLVED_CHECKS - 1):
        assert run(zotero_sync.check_once()) == []
    assert zotero_sync.status()["errors"] == []

    assert run(zotero_sync.check_once()) == []
    errors = zotero_sync.status()["errors"]
    assert errors == [{"attachment_key": "LATE0001", "error": late["error"]}]

    # Giving up is final for automatic import, even once the file shows up.
    fake_zotero.add("LATE0001", "Still downloading", added=stamp(timedelta(minutes=1)))
    assert run(zotero_sync.check_once()) == []
    assert zotero_docs() == []
    # The file is there now, so importing it by hand works and clears the report.
    document, _ = run(zotero_sync.import_attachment("LATE0001"))
    assert document["external_source"]["attachment_key"] == "LATE0001"
    assert run(zotero_sync.check_once()) == []
    assert zotero_sync.status()["errors"] == []


def test_an_attachment_that_cannot_be_read_is_reported_once(
    fake_zotero: FakeZotero, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(zotero_sync.enable())
    fake_zotero.add("HUGE0001", "Too large", added=stamp(timedelta(minutes=1)))

    async def refuse(attachment_key: str, *, config: Any = None) -> tuple[dict[str, Any], str]:
        raise zotero.ZoteroPathError("Zotero 附件超过 60 MB 限制。")

    monkeypatch.setattr(zotero, "fetch_attachment", refuse)

    assert run(zotero_sync.check_once()) == []
    assert run(zotero_sync.check_once()) == []
    # One attempt, one report: the file is not re-read on every check.
    assert zotero_sync.status()["errors"] == [
        {"attachment_key": "HUGE0001", "error": "Zotero 附件超过 60 MB 限制。"}
    ]
    assert zotero_docs() == []


def test_full_scan_never_pulls_in_attachments_older_than_the_switch_on(
    fake_zotero: FakeZotero,
) -> None:
    # Only what the baseline saw is "known"; anything older that a full scan
    # later comes across must still be left alone.
    fake_zotero.add("KNOWN001", "Seen when switching on", added=stamp(timedelta(days=-2)))
    run(zotero_sync.enable())

    fake_zotero.add(
        "BEYOND01",
        "Older than the switch-on but outside the baseline",
        added=stamp(timedelta(minutes=-1)),
    )
    fake_zotero.add("AFTER001", "Saved afterwards", added=stamp(timedelta(minutes=1)))

    imported = run(zotero_sync.check_once(force_full=True))
    assert [document["external_source"]["attachment_key"] for document in imported] == ["AFTER001"]
    assert zotero_sync.status()["auto_imported_count"] == 1


# --- robustness -------------------------------------------------------------


def test_checks_are_quiet_while_zotero_is_down_and_explain_why(
    fake_zotero: FakeZotero,
) -> None:
    fake_zotero.add("OLD00001", "Baseline", added=stamp(timedelta(days=-1)))
    run(zotero_sync.enable())

    fake_zotero.available = False
    assert run(zotero_sync.check_once()) == []
    assert "Zotero" in zotero_sync.status()["last_error"]

    # Zotero comes back; anything saved in the meantime is picked up.
    fake_zotero.available = True
    fake_zotero.add("NEW00001", "Saved while away", added=stamp(timedelta(minutes=1)))
    assert len(run(zotero_sync.check_once())) == 1
    assert zotero_sync.status()["last_error"] is None


def test_switching_off_forgets_the_baseline_but_keeps_documents(
    fake_zotero: FakeZotero,
) -> None:
    run(zotero_sync.enable())
    fake_zotero.add("NEW00001", "Saved afterwards", added=stamp(timedelta(minutes=1)))
    document = run(zotero_sync.check_once())[0]

    state = run(zotero_sync.disable())
    assert state["enabled"] is False and state["known_count"] == 0
    assert state["auto_imported_count"] == 1
    assert store.load_document(document["id"])["status"] in {"queued", "parsing", "ready"}
    assert run(zotero_sync.check_once()) == []

    # Switching on again starts from a fresh baseline that includes that attachment.
    assert run(zotero_sync.enable())["known_count"] == 1
    assert run(zotero_sync.check_once()) == []


def test_state_lives_in_sqlite_so_a_restart_resumes_where_it_left_off(
    fake_zotero: FakeZotero,
) -> None:
    fake_zotero.add("OLD00001", "Baseline", added=stamp(timedelta(days=-1)))
    run(zotero_sync.enable())
    # Saved while the app was not running.
    fake_zotero.add("NEW00001", "Saved while the app was closed", added=stamp(timedelta(minutes=1)))

    # A fresh API process: another event loop and no in-memory state at all.
    zotero_sync._lock = None
    zotero_sync._lock_loop = None
    resumed = run(zotero_sync.check_once())
    assert [document["external_source"]["attachment_key"] for document in resumed] == ["NEW00001"]
    assert zotero_sync.status()["enabled"] is True


# --- API surface ------------------------------------------------------------


def test_auto_import_endpoints(
    fake_zotero: FakeZotero, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_zotero.add("OLD00001", "Baseline", added=stamp(timedelta(days=-1)))
    with TestClient(main_module.app) as client:
        switched_on = client.put("/api/integrations/zotero/auto-import", json={"enabled": True})
        assert switched_on.status_code == 200
        assert switched_on.json()["enabled"] is True
        assert switched_on.json()["known_count"] == 1

        fake_zotero.add("NEW00001", "Endpoint paper", added=stamp(timedelta(minutes=1)))
        checked = client.post("/api/integrations/zotero/auto-import/check")
        assert checked.status_code == 200
        payload = checked.json()
        assert [document["name"] for document in payload["imported"]] == ["Endpoint paper.pdf"]
        assert payload["status"]["auto_imported_count"] == 1

        # Forced checks read the whole library.
        assert fake_zotero.scan_since[-1] is None

        # The document is listed like any other and parses through the worker.
        listed = client.get("/api/documents").json()["documents"]
        imported = next(item for item in listed if item["name"] == "Endpoint paper.pdf")
        assert imported["external_source"]["auto"] is True
        worker.main(["--drain"])
        assert store.load_document(imported["id"])["status"] == "ready"

        switched_off = client.put("/api/integrations/zotero/auto-import", json={"enabled": False})
        assert switched_off.status_code == 200 and switched_off.json()["enabled"] is False
        assert client.post("/api/integrations/zotero/auto-import/check").status_code == 409


# --- paging against the real scan code --------------------------------------


def note(index: int, modified: str) -> dict[str, Any]:
    return {"key": f"NOTE{index:04d}", "data": {"itemType": "note", "dateModified": modified}}


def attachment(key: str, modified: str, added: str) -> dict[str, Any]:
    return {
        "key": key,
        "data": {
            "itemType": "attachment",
            "linkMode": "imported_file",
            "filename": "paper.pdf",
            "contentType": "application/pdf",
            "parentItem": "PARENT01",
            "dateModified": modified,
            "dateAdded": added,
        },
    }


def install_pages(monkeypatch: pytest.MonkeyPatch, pages: dict[int, list[dict[str, Any]]]) -> list[int]:
    requested: list[int] = []
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        params = httpx.QueryParams(request.url.query)
        if "itemKey" in params:
            return httpx.Response(200, json=[{"key": "PARENT01", "data": {"title": "A paper"}}])
        start = int(params.get("start", "0"))
        requested.append(start)
        return httpx.Response(200, json=pages.get(start, []))

    def patched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(zotero.httpx, "AsyncClient", patched)
    return requested


NEWER = "2026-12-04 02:10:00"
OLDER = "2026-12-03 23:00:00"
CUTOFF = "2026-12-04 00:00:00"


def test_scan_stops_at_the_first_page_that_predates_the_cutoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = {
        0: [attachment("NEW00001", NEWER, NEWER)] + [note(index, NEWER) for index in range(99)],
        100: [attachment("OLD00001", OLDER, OLDER)] + [note(100 + index, OLDER) for index in range(99)],
        # Hidden past the cutoff page: an older attachment a full scan would find.
        200: [attachment("OLD00002", OLDER, OLDER)],
    }
    requested = install_pages(monkeypatch, pages)

    found = run(zotero.scan_attachments(since=CUTOFF))
    # The page that proves everything is older is still read; the next is not.
    assert [item["attachment_key"] for item in found] == ["NEW00001", "OLD00001"]
    assert found[0]["added_at"] == NEWER
    assert requested == [0, 100]

    # Without a cutoff the whole library is read.
    requested.clear()
    everything = run(zotero.scan_attachments())
    assert [item["attachment_key"] for item in everything] == ["NEW00001", "OLD00001", "OLD00002"]
    assert requested == [0, 100, 200]


def test_scan_keeps_reading_when_the_server_did_not_sort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Page 1 looks like a clean cutoff page, but its newest note is newer than
    # the oldest note on page 0: the server did not sort, so the proof does not
    # hold and stopping there would lose NEW00002 on page 2.
    unsorted = {
        0: [attachment("NEW00001", NEWER, NEWER)]
        + [note(index, NEWER if index < 50 else "2026-12-03 12:00:00") for index in range(99)],
        100: [note(100 + index, OLDER) for index in range(100)],
        200: [attachment("NEW00002", "2026-12-04 01:00:00", "2026-12-04 01:00:00")],
    }
    requested = install_pages(monkeypatch, unsorted)
    found = run(zotero.scan_attachments(since=CUTOFF))
    assert [item["attachment_key"] for item in found] == ["NEW00001", "NEW00002"]
    assert requested == [0, 100, 200]


def test_scan_keeps_reading_when_a_page_has_undated_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without a date on every item the page proves nothing about later pages.
    undated = {
        0: [{"key": "X1", "data": {"itemType": "note"}}] + [note(index, OLDER) for index in range(99)],
        100: [attachment("NEW00004", NEWER, NEWER)],
    }
    requested = install_pages(monkeypatch, undated)
    found = run(zotero.scan_attachments(since=CUTOFF))
    assert [item["attachment_key"] for item in found] == ["NEW00004"]
    assert requested == [0, 100]


def test_periodic_full_scan_catches_what_early_stopping_would_miss(
    monkeypatch: pytest.MonkeyPatch, fake_zotero: FakeZotero
) -> None:
    run(zotero_sync.enable())
    # The first check after switching on reads everything.
    assert run(zotero_sync.check_once()) == []
    assert fake_zotero.scan_since[-1] is None
    # Later checks stop at the cutoff...
    assert run(zotero_sync.check_once()) == []
    assert fake_zotero.scan_since[-1] is not None
    # ...until the safety interval has passed.
    later = datetime.now(timezone.utc) + zotero_sync.FULL_SCAN_EVERY
    assert run(zotero_sync.check_once(now=later)) == []
    assert fake_zotero.scan_since[-1] is None
