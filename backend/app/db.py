"""SQLite (WAL) as the transactional source of truth.

Both the API process and the worker process call :func:`initialize`; the
migration is serialized with BEGIN IMMEDIATE so concurrent startups are safe.
Connections are opened per operation: opening costs a fraction of a
millisecond and avoids sharing a connection across threads.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import paths

SCHEMA_VERSION = 6
BUSY_TIMEOUT_MS = 5_000

_migrate_lock = threading.Lock()
_migrated_dbs: set[Path] = set()
_init_guard = threading.local()

_MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE documents (
            id           TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            kind         TEXT NOT NULL DEFAULT 'textbook',
            format       TEXT NOT NULL DEFAULT 'pdf',
            pages        INTEGER NOT NULL DEFAULT 0,
            chunk_count  INTEGER NOT NULL DEFAULT 0,
            size         INTEGER NOT NULL DEFAULT 0,
            created_at   TEXT NOT NULL,
            content_hash TEXT NOT NULL DEFAULT '',
            status       TEXT NOT NULL DEFAULT 'queued',
            error        TEXT,
            parser       TEXT,
            -- none: not in the search index; fts: full-text only; vector: with embeddings
            index_state  TEXT NOT NULL DEFAULT 'none',
            toc_json     TEXT NOT NULL DEFAULT '[]',
            revision     INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE chunks (
            id             TEXT PRIMARY KEY,
            doc_id         TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            page           INTEGER NOT NULL,
            idx            INTEGER NOT NULL,
            text           TEXT NOT NULL,
            bboxes_json    TEXT NOT NULL DEFAULT '[]',
            cfi            TEXT,
            heading        TEXT,
            selectors_json TEXT NOT NULL DEFAULT '[]',
            UNIQUE (doc_id, page, idx)
        );
        CREATE INDEX chunks_doc ON chunks (doc_id, page, idx);

        CREATE TABLE annotations (
            id              TEXT PRIMARY KEY,
            doc_id          TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL,
            annotation_json TEXT NOT NULL
        );
        CREATE INDEX annotations_doc ON annotations (doc_id);

        CREATE TABLE jobs (
            id              TEXT PRIMARY KEY,
            type            TEXT NOT NULL,
            dedupe_key      TEXT,
            payload_json    TEXT NOT NULL DEFAULT '{}',
            status          TEXT NOT NULL DEFAULT 'queued',
            attempts        INTEGER NOT NULL DEFAULT 0,
            max_attempts    INTEGER NOT NULL DEFAULT 3,
            error           TEXT,
            progress        INTEGER NOT NULL DEFAULT 0,
            checkpoint_json TEXT NOT NULL DEFAULT '{}',
            created_at      TEXT NOT NULL,
            not_before      TEXT NOT NULL,
            started_at      TEXT,
            finished_at     TEXT,
            lease_until     TEXT
        );
        CREATE INDEX jobs_ready ON jobs (status, not_before, created_at);
        -- At most one pending job of a given type per dedupe key.
        CREATE UNIQUE INDEX jobs_dedupe
            ON jobs (type, dedupe_key)
            WHERE dedupe_key IS NOT NULL AND status IN ('queued', 'running');
        CREATE INDEX jobs_doc ON jobs (dedupe_key);

        CREATE TABLE settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE worker_heartbeat (
            id      INTEGER PRIMARY KEY CHECK (id = 1),
            seen_at TEXT NOT NULL
        );
        """,
    ),
    (
        2,
        """
        CREATE TABLE tutor_sessions (
            id            TEXT PRIMARY KEY,
            doc_ids_json  TEXT NOT NULL DEFAULT '[]',
            state         TEXT NOT NULL DEFAULT 'diagnostic',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            turns         INTEGER NOT NULL DEFAULT 0,
            topic         TEXT NOT NULL DEFAULT '',
            probe         TEXT NOT NULL DEFAULT '',
            misconception TEXT,
            source_json   TEXT NOT NULL DEFAULT '{}',
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        );

        CREATE TABLE decks (
            id                TEXT PRIMARY KEY,
            name              TEXT NOT NULL,
            exam_date         TEXT,
            desired_retention REAL NOT NULL DEFAULT 0.85,
            created_at        TEXT NOT NULL
        );

        CREATE TABLE cards (
            id          TEXT PRIMARY KEY,
            deck_id     TEXT NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
            front       TEXT NOT NULL,
            back        TEXT NOT NULL,
            source_json TEXT NOT NULL DEFAULT '{}',
            status      TEXT NOT NULL DEFAULT 'pending',
            created_at  TEXT NOT NULL,
            updated_at  TEXT NOT NULL,
            fsrs_json   TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX cards_status ON cards (status, created_at);

        -- Append-only review log. An undo row never mutates the review it
        -- voids; replay skips reviews targeted by a later undo row.
        CREATE TABLE reviews (
            seq          INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id      TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            op           TEXT NOT NULL DEFAULT 'review',
            target_seq   INTEGER,
            rating       INTEGER,
            reviewed_at  TEXT NOT NULL,
            duration_ms  INTEGER,
            context_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX reviews_card ON reviews (card_id, seq);

        INSERT INTO decks (id, name, exam_date, desired_retention, created_at)
        VALUES ('default', '默认牌组', NULL, 0.85, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
        """,
    ),
    (
        3,
        """
        -- Contextual Retrieval: a short, generated scene-setting prefix per
        -- chunk. It is indexed and embedded, never sent to the answer model.
        ALTER TABLE chunks ADD COLUMN context TEXT NOT NULL DEFAULT '';
        ALTER TABLE documents ADD COLUMN context_state TEXT NOT NULL DEFAULT 'none';
        ALTER TABLE documents ADD COLUMN context_model TEXT;
        ALTER TABLE documents ADD COLUMN context_error TEXT;
        ALTER TABLE documents ADD COLUMN context_updated_at TEXT;

        -- Reuse generated contexts after a re-parse when the chunk text has
        -- not changed. Keyed per document: the same sentence elsewhere has a
        -- different place in the argument.
        CREATE TABLE chunk_context_cache (
            doc_id     TEXT NOT NULL,
            text_hash  TEXT NOT NULL,
            context    TEXT NOT NULL,
            model      TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (doc_id, text_hash)
        );

        -- Token accounting for background model calls. Only provider-reported
        -- cached tokens are stored; nothing here is estimated.
        CREATE TABLE llm_usage (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            purpose           TEXT NOT NULL,
            doc_id            TEXT,
            model             TEXT NOT NULL,
            prompt_tokens     INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            cached_tokens     INTEGER NOT NULL DEFAULT 0,
            created_at        TEXT NOT NULL
        );
        CREATE INDEX llm_usage_purpose ON llm_usage (purpose, created_at);
        """,
    ),
    (
        4,
        """
        -- Spatial whiteboard. The graph is client-owned JSON; the server only
        -- validates its shape and stores it. Layout runs in the browser.
        CREATE TABLE boards (
            id         TEXT PRIMARY KEY,
            title      TEXT NOT NULL,
            graph_json TEXT NOT NULL DEFAULT '{"nodes":[],"edges":[]}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX boards_updated ON boards (updated_at DESC);
        """,
    ),
    (
        5,
        """
        -- Two-host audio overview. The script and timeline are durable user
        -- data; the MP3 is a regenerable cache on disk.
        CREATE TABLE podcasts (
            id            TEXT PRIMARY KEY,
            title         TEXT NOT NULL,
            doc_ids_json  TEXT NOT NULL DEFAULT '[]',
            focus         TEXT NOT NULL DEFAULT '',
            status        TEXT NOT NULL DEFAULT 'queued',
            script_json   TEXT NOT NULL DEFAULT '{}',
            timeline_json TEXT NOT NULL DEFAULT '[]',
            audio_path    TEXT,
            error         TEXT,
            duration_ms   INTEGER NOT NULL DEFAULT 0,
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        );
        CREATE INDEX podcasts_created ON podcasts (created_at DESC);
        """,
    ),
    (
        6,
        """
        -- Phase 4 external provenance (e.g. Zotero local attachment key and link mode).
        -- Stored as JSON so native uploads keep '{}' with zero overhead.
        ALTER TABLE documents ADD COLUMN external_source_json TEXT NOT NULL DEFAULT '{}';
        """,
    ),
]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a short-lived autocommit connection with foreign keys enabled.

    The first connection in a process brings the database up to date, so no
    caller has to remember to initialize it.
    """

    if not getattr(_init_guard, "active", False) and paths.DB_PATH not in _migrated_dbs:
        initialize()
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        paths.DB_PATH,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,  # autocommit; transactions are opened explicitly
    )
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        yield connection
    finally:
        connection.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Run writes inside one immediate (write-locked from the start) transaction."""

    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")


# --- key/value settings shared by the API and the worker ----------------------


def get_setting(key: str, default: str | None = None) -> str | None:
    with connect() as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else default


def set_setting(key: str, value: str | None) -> None:
    """Store one setting; ``None`` removes it."""

    with transaction() as connection:
        if value is None:
            connection.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            connection.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = ?",
                (key, value, value),
            )


def _enable_wal(connection: sqlite3.Connection) -> None:
    """Switch to WAL, tolerating another process doing the same switch.

    Two processes starting at once both issue ``PRAGMA journal_mode = WAL``;
    SQLite can refuse one with "database is locked" while the other holds its
    write lock. The setting only needs to be applied once, so retry briefly
    and then accept an already-WAL database.
    """

    for attempt in range(10):
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            try:
                mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            except sqlite3.OperationalError:
                mode = ""
            if mode == "wal":
                connection.execute("PRAGMA synchronous = NORMAL")
                return
            if attempt == 9:
                raise
            time.sleep(0.02 * (attempt + 1))


def initialize() -> None:
    """Create the data directory, enable WAL, and apply pending migrations."""

    if paths.DB_PATH in _migrated_dbs:
        return
    previous = getattr(_init_guard, "active", False)
    _init_guard.active = True
    try:
        paths.DOCS_DIR.mkdir(parents=True, exist_ok=True)
        with connect() as connection:
            _enable_wal(connection)

        with _migrate_lock:
            if paths.DB_PATH in _migrated_dbs:
                return
            _migrate()
            _migrated_dbs.add(paths.DB_PATH)
    finally:
        _init_guard.active = previous


def _migrate() -> None:
    with connect() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        for version, script in _MIGRATIONS:
            connection.execute("BEGIN IMMEDIATE")
            try:
                # Re-read inside the write lock: another process may have
                # applied this version between our startups.
                applied = {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
                if version not in applied:
                    # executescript() would implicitly COMMIT the open
                    # transaction, so the statements are run one by one.
                    for statement in _split_statements(script):
                        connection.execute(statement)
                    connection.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, utcnow()),
                    )
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")


def _split_statements(script: str) -> list[str]:
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            text = buffer.strip()
            if text:
                statements.append(text)
            buffer = ""
    if buffer.strip():
        statements.append(buffer.strip())
    return statements


def reset_migration_cache() -> None:
    """Forget initialized databases (tests swap DATA_DIR between cases)."""

    with _migrate_lock:
        _migrated_dbs.clear()
