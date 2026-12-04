"""SQLite-backed persistent job queue: enqueue, lease, checkpoint, retry.

Every state change is one short transaction, so the API process, the worker
supervisor and per-job child processes can all touch the queue safely.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from . import db

DEFAULT_LEASE_SECONDS = 90
MAX_ERROR_CHARS = 600


@dataclass(slots=True)
class Job:
    id: str
    type: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    checkpoint: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


class JobFailed(Exception):
    """A handler's failure. ``retryable=False`` fails the job immediately."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _from_now(seconds: float) -> str:
    return _iso(datetime.now(timezone.utc) + timedelta(seconds=seconds))


def _job_from_row(row: Any) -> Job:
    return Job(
        id=str(row["id"]),
        type=str(row["type"]),
        payload=_loads(row["payload_json"]),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        checkpoint=_loads(row["checkpoint_json"]),
        error=row["error"],
    )


def _loads(value: Any) -> dict[str, Any]:
    try:
        parsed = json.loads(value) if value else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def enqueue(
    job_type: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    max_attempts: int = 3,
) -> str:
    """Queue a job. With a dedupe key, a pending twin is reused instead."""

    job_id = uuid4().hex
    now = db.utcnow()
    try:
        with db.transaction() as connection:
            connection.execute(
                "INSERT INTO jobs (id, type, dedupe_key, payload_json, status, attempts, max_attempts,"
                " created_at, not_before) VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?)",
                (job_id, job_type, dedupe_key, json.dumps(payload, ensure_ascii=False), max_attempts, now, now),
            )
        return job_id
    except sqlite3.IntegrityError:
        with db.connect() as connection:
            row = connection.execute(
                "SELECT id FROM jobs WHERE type = ? AND dedupe_key = ? AND status IN ('queued', 'running')",
                (job_type, dedupe_key),
            ).fetchone()
        if row is None:
            # The twin finished between our INSERT and this SELECT; queue anew.
            return enqueue(job_type, payload, dedupe_key=dedupe_key, max_attempts=max_attempts)
        return str(row["id"])


def get(job_id: str) -> Job | None:
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job_from_row(row) if row is not None else None


def has_queued() -> bool:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT 1 FROM jobs WHERE status = 'queued' AND not_before <= ? LIMIT 1", (db.utcnow(),)
        ).fetchone()
    return row is not None


def pending_count() -> int:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM jobs WHERE status IN ('queued', 'running')"
        ).fetchone()
    return int(row["total"])


def claim(*, lease_seconds: int = DEFAULT_LEASE_SECONDS) -> Job | None:
    """Lease the oldest runnable job, or return None when the queue is empty."""

    now = db.utcnow()
    lease_until = _from_now(lease_seconds)
    with db.transaction() as connection:
        row = connection.execute(
            "SELECT * FROM jobs WHERE status = 'queued' AND not_before <= ? ORDER BY created_at, id LIMIT 1",
            (now,),
        ).fetchone()
        if row is None:
            return None
        connection.execute(
            "UPDATE jobs SET status = 'running', attempts = attempts + 1, started_at = ?,"
            " lease_until = ?, error = NULL WHERE id = ?",
            (now, lease_until, row["id"]),
        )
        job = _job_from_row(row)
    job.attempts += 1
    return job


def checkpoint(
    job_id: str,
    *,
    progress: int | None = None,
    state: dict[str, Any] | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> None:
    """Persist progress and renew the lease in one write."""

    assignments = ["lease_until = ?"]
    values: list[Any] = [_from_now(lease_seconds)]
    if progress is not None:
        assignments.append("progress = ?")
        values.append(max(0, min(100, int(progress))))
    if state is not None:
        assignments.append("checkpoint_json = ?")
        values.append(json.dumps(state, ensure_ascii=False))
    values.append(job_id)
    with db.transaction() as connection:
        connection.execute(
            "UPDATE jobs SET " + ", ".join(assignments) + " WHERE id = ?", values
        )


def complete(job_id: str) -> None:
    with db.transaction() as connection:
        connection.execute(
            "UPDATE jobs SET status = 'done', progress = 100, finished_at = ?, lease_until = NULL,"
            " error = NULL WHERE id = ?",
            (db.utcnow(), job_id),
        )


def fail(
    job_id: str,
    error: str,
    *,
    retryable: bool = True,
    backoff_seconds: float | None = None,
) -> str:
    """Requeue with backoff while attempts remain; otherwise give up."""

    job = get(job_id)
    attempts = job.attempts if job is not None else 0
    max_attempts = job.max_attempts if job is not None else 0
    error = error.strip()[:MAX_ERROR_CHARS] or "未知错误"
    now = db.utcnow()

    if retryable and attempts < max_attempts:
        delay = backoff_seconds if backoff_seconds is not None else min(2.0 * (2**attempts), 60.0)
        with db.transaction() as connection:
            connection.execute(
                "UPDATE jobs SET status = 'queued', not_before = ?, error = ?, lease_until = NULL WHERE id = ?",
                (_from_now(delay), error, job_id),
            )
        return "queued"

    with db.transaction() as connection:
        connection.execute(
            "UPDATE jobs SET status = 'failed', finished_at = ?, error = ?, lease_until = NULL WHERE id = ?",
            (now, error, job_id),
        )
    return "failed"


def requeue_stale_with_failed(*, force: bool = False) -> tuple[int, list[Job]]:
    """Return abandoned jobs to the queue, plus any jobs that exhausted retries."""

    now = db.utcnow()
    failed_jobs: list[Job] = []
    with db.transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM jobs WHERE status = 'running'"
            + ("" if force else " AND lease_until < ?"),
            () if force else (now,),
        ).fetchall()
        for row in rows:
            if int(row["attempts"]) >= int(row["max_attempts"]):
                connection.execute(
                    "UPDATE jobs SET status = 'failed', finished_at = ?, lease_until = NULL,"
                    " error = COALESCE(error, '处理进程意外退出。') WHERE id = ?",
                    (now, row["id"]),
                )
                updated = connection.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
                if updated is not None:
                    failed_jobs.append(_job_from_row(updated))
            else:
                connection.execute(
                    "UPDATE jobs SET status = 'queued', not_before = ?, lease_until = NULL WHERE id = ?",
                    (now, row["id"]),
                )
    return len(rows), failed_jobs


def requeue_stale(*, force: bool = False) -> int:
    """Return abandoned jobs to the queue.

    Normally only jobs whose lease expired move. ``force`` is for the moment a
    job process has just exited: nothing can be running then, whatever the
    leases say.
    """

    count, _ = requeue_stale_with_failed(force=force)
    return count


def prune_finished(*, keep_hours: int = 72) -> int:
    cutoff = _from_now(-keep_hours * 3600)
    with db.transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM jobs WHERE status IN ('done', 'failed') AND created_at < ?", (cutoff,)
        )
    return cursor.rowcount


def pending_jobs(dedupe_key: str) -> list[Job]:
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT * FROM jobs WHERE dedupe_key = ? AND status IN ('queued', 'running')", (dedupe_key,)
        ).fetchall()
    return [_job_from_row(row) for row in rows]


# --- worker heartbeat -------------------------------------------------------


def touch_worker() -> None:
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO worker_heartbeat (id, seen_at) VALUES (1, ?)"
            " ON CONFLICT(id) DO UPDATE SET seen_at = ?",
            (db.utcnow(), db.utcnow()),
        )


def worker_alive(*, max_age_seconds: float = 20.0) -> bool:
    with db.connect() as connection:
        row = connection.execute("SELECT seen_at FROM worker_heartbeat WHERE id = 1").fetchone()
    if row is None:
        return False
    try:
        seen = datetime.fromisoformat(str(row["seen_at"]).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (datetime.now(timezone.utc) - seen).total_seconds() <= max_age_seconds
