"""Queue semantics: dedupe, leasing, checkpoints, retry with backoff, recovery."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from app import db, jobs


def test_enqueue_dedupes_pending_twins() -> None:
    first = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    again = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    assert first == again and jobs.pending_count() == 1
    # A different type or key is a different job.
    assert jobs.enqueue("index", {"doc_id": "a"}, dedupe_key="index:a") != first
    # After completion, a new enqueue creates a fresh job.
    job = jobs.claim()
    assert job is not None and job.id == first
    jobs.complete(first)
    assert jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a") != first


def test_claim_leases_and_requeues_only_expired_leases() -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    claimed = jobs.claim(lease_seconds=60)
    assert claimed is not None and claimed.id == job_id and claimed.attempts == 1
    assert jobs.claim() is None  # already leased

    assert jobs.requeue_stale() == 0  # lease is still valid
    with db.transaction() as connection:
        expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        connection.execute("UPDATE jobs SET lease_until = ? WHERE id = ?", (expired, job_id))
    assert jobs.requeue_stale() == 1
    reclaimed = jobs.claim()
    assert reclaimed is not None and reclaimed.attempts == 2


def test_force_requeue_returns_running_jobs_regardless_of_lease() -> None:
    jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    jobs.claim(lease_seconds=600)
    assert jobs.requeue_stale(force=True) == 1
    assert jobs.claim() is not None


def test_checkpoint_merges_state_and_progress() -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    jobs.claim()
    jobs.checkpoint(job_id, progress=40, state={"next_page": 3})
    jobs.checkpoint(job_id, progress=55, state={"next_page": 5, "note": "x"})
    job = jobs.get(job_id)
    assert job is not None
    assert job.checkpoint == {"next_page": 5, "note": "x"}
    with db.connect() as connection:
        assert connection.execute("SELECT progress FROM jobs WHERE id = ?", (job_id,)).fetchone()[0] == 55


def test_retry_with_backoff_then_give_up() -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a", max_attempts=2)
    jobs.claim()
    assert jobs.fail(job_id, "第一次失败", retryable=True) == "queued"
    with db.connect() as connection:
        not_before = connection.execute("SELECT not_before, error FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert not_before["error"] == "第一次失败"
    # Backoff puts it in the future; make it runnable now.
    with db.transaction() as connection:
        connection.execute("UPDATE jobs SET not_before = ? WHERE id = ?", (db.utcnow(), job_id))
    assert jobs.claim() is not None
    assert jobs.fail(job_id, "第二次失败", retryable=True) == "failed"
    stored = jobs.get(job_id)
    assert stored is not None
    with db.connect() as connection:
        status = connection.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
    assert status == "failed"


def test_non_retryable_failure_fails_immediately() -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a", max_attempts=5)
    jobs.claim()
    assert jobs.fail(job_id, "文件损坏", retryable=False) == "failed"
    stored = jobs.get(job_id)
    assert stored is not None and stored.error == "文件损坏"
    with db.connect() as connection:
        assert connection.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0] == "failed"


def test_expired_running_job_with_no_attempts_left_is_failed() -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a", max_attempts=1)
    jobs.claim()
    with db.transaction() as connection:
        expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        connection.execute("UPDATE jobs SET lease_until = ? WHERE id = ?", (expired, job_id))
    jobs.requeue_stale()
    with db.connect() as connection:
        row = connection.execute("SELECT status, error FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert row["status"] == "failed" and "意外退出" in row["error"]


def test_worker_heartbeat() -> None:
    assert jobs.worker_alive() is False
    jobs.touch_worker()
    assert jobs.worker_alive() is True
    with db.transaction() as connection:
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        connection.execute("UPDATE worker_heartbeat SET seen_at = ?", (old,))
    assert jobs.worker_alive() is False


def test_prune_keeps_recent_and_pending() -> None:
    done = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    jobs.claim()
    jobs.complete(done)
    pending = jobs.enqueue("index", {"doc_id": "b"}, dedupe_key="index:b")
    old = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat().replace("+00:00", "Z")
    with db.transaction() as connection:
        connection.execute("UPDATE jobs SET created_at = ? WHERE id = ?", (old, done))
    assert jobs.prune_finished(keep_hours=72) == 1
    assert jobs.get(done) is None and jobs.get(pending) is not None


@pytest.mark.parametrize("seconds", [0.0])
def test_has_queued_respects_not_before(seconds: float) -> None:
    job_id = jobs.enqueue("parse", {"doc_id": "a"}, dedupe_key="parse:a")
    with db.transaction() as connection:
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        connection.execute("UPDATE jobs SET not_before = ? WHERE id = ?", (future, job_id))
    assert jobs.has_queued() is False and jobs.claim() is None
    assert jobs.pending_count() == 1
    time.sleep(seconds)
