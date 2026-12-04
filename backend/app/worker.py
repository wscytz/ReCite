"""The worker: a supervisor process that runs jobs in a disposable child.

    app.worker            supervisor: starts and watches one child at a time
    app.worker --child    claims jobs until the batch limit or a short idle
    app.worker --drain    run everything queued in this process (scripts, tests)

Three properties come from this shape:

* the API process never parses, embeds, or writes the index;
* a job that corrupts memory or dies can only take down its batch child, and
  the supervisor restarts that child, which resumes from the last checkpoint;
* the child exits after ``WORKER_JOBS_PER_CHILD`` jobs or whenever the queue
  stays empty for a few seconds, so the operating system returns all memory
  the parsers and models were holding.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any

from . import handlers, index, jobs, store
from .jobs import Job
from .paths import BACKEND_DIR, DATA_DIR

logger = logging.getLogger(__name__)

POLL_SECONDS = float(os.environ.get("WORKER_POLL_SECONDS", "0.5"))
MAX_JOBS_PER_CHILD = int(os.environ.get("WORKER_JOBS_PER_CHILD", "10"))
CHILD_IDLE_EXIT_SECONDS = 3.0
CHILD_FAILURE_BACKOFF_SECONDS = 2.0
# A child that keeps dying within seconds is a bug, not a bad document: stop
# spinning and let a human read the log.
MAX_FAST_CHILD_FAILURES = 20
FAST_FAILURE_WINDOW_SECONDS = 5.0
JOB_TIMEOUT_SECONDS = float(os.environ.get("JOB_TIMEOUT_SECONDS", "1800"))

_CHILD_EXIT_TIMED_OUT = 3


class _Stop:
    def __init__(self) -> None:
        self.requested = False
        self._event = threading.Event()

    def request(self) -> None:
        self.requested = True
        self._event.set()

    def wait(self, seconds: float) -> None:
        self._event.wait(seconds)


# --- running one job --------------------------------------------------------


def execute(job: Job) -> str:
    """Run one job and record the outcome: ``done``, ``queued`` (retry) or ``failed``."""

    def report(progress: int | None = None, state: dict[str, Any] | None = None) -> None:
        jobs.checkpoint(job.id, progress=progress, state=state)

    watchdog = threading.Timer(JOB_TIMEOUT_SECONDS, _abort, args=(job,))
    watchdog.daemon = True
    watchdog.start()
    outcome = "failed"
    try:
        try:
            handlers.run(job, report)
        except jobs.JobFailed as exc:
            outcome = jobs.fail(job.id, str(exc), retryable=exc.retryable)
        except Exception as exc:  # a bug or an unexpected parser failure
            logger.exception("Job %s (%s) crashed", job.id, job.type)
            outcome = jobs.fail(job.id, f"{exc.__class__.__name__}: {exc}", retryable=True)
        else:
            jobs.complete(job.id)
            outcome = "done"
    finally:
        watchdog.cancel()

    _reflect(job, outcome)
    return outcome


def _abort(job: Job) -> None:
    # Runs on the watchdog thread while the handler is still on the main
    # thread; only a hard exit can interrupt a stuck native call.
    logger.error("Job %s (%s) exceeded %ss; terminating the job process", job.id, job.type, JOB_TIMEOUT_SECONDS)
    outcome = jobs.fail(job.id, f"处理超时（超过 {int(JOB_TIMEOUT_SECONDS)} 秒），已终止。", retryable=True)
    _reflect(job, outcome)
    os._exit(_CHILD_EXIT_TIMED_OUT)


def _reflect(job: Job, outcome: str) -> None:
    """Keep the document's own status in step with its job."""

    doc_id = str(job.payload.get("doc_id") or "")
    if not doc_id or not store.is_valid_doc_id(doc_id):
        return
    document = store.load_document_safe(doc_id)
    if document is None:
        return

    if job.type == "parse":
        if outcome == "queued":
            store.update_document(doc_id, status="queued", error=None)
        elif outcome == "failed":
            store.update_document(doc_id, status="failed", error=_job_error_text(job))
    elif job.type == "index" and outcome == "failed":
        # The chunks are safe in SQLite; questions fall back to in-memory BM25.
        store.update_document(doc_id, status="ready", index_state="none")


def _job_error_text(job: Job) -> str:
    stored = jobs.get(job.id)
    return str(stored.error or "处理失败。") if stored is not None and stored.error else "处理失败。"


# --- child ------------------------------------------------------------------


def run_child(max_jobs: int | None = None, idle_exit_seconds: float | None = None) -> int:
    """Claim and run jobs until the batch limit, or until the queue stays empty."""

    limit = MAX_JOBS_PER_CHILD if max_jobs is None else max_jobs
    idle_limit = CHILD_IDLE_EXIT_SECONDS if idle_exit_seconds is None else idle_exit_seconds
    processed = 0
    idle_since: float | None = None

    while processed < limit:
        jobs.touch_worker()
        job = jobs.claim()
        if job is None:
            now = time.monotonic()
            idle_since = idle_since if idle_since is not None else now
            if now - idle_since >= idle_limit:
                return 0
            time.sleep(0.2)
            continue

        idle_since = None
        started = time.monotonic()
        outcome = execute(job)
        processed += 1
        logger.info(
            "Job %s (%s) %s in %.1fs%s",
            job.id,
            job.type,
            outcome,
            time.monotonic() - started,
            f": {_job_error_text(job)}" if outcome == "failed" else "",
        )
    return 0


# --- startup repair ---------------------------------------------------------


def repair_state() -> None:
    """Reconcile documents with the queue after a restart or a lost index."""

    _, failed = jobs.requeue_stale_with_failed(force=True)
    for job in failed:
        _reflect(job, "failed")

    search_index = index.current()
    for document in store.list_documents():
        doc_id = document["id"]
        if not store.source_path(doc_id, document["format"]).is_file():
            if document["status"] in {"queued", "parsing"}:
                store.update_document(doc_id, status="failed", error="找不到原始文件，请删除后重新上传。")
            continue
        pending = jobs.pending_jobs(f"parse:{doc_id}") + jobs.pending_jobs(f"index:{doc_id}")
        if pending:
            continue

        if document["status"] in {"queued", "parsing"}:
            handlers.enqueue_parse(doc_id, force=True)
        elif document["status"] == "indexing" or (
            document["status"] == "ready" and document["chunk_count"] > 0 and document["index_state"] == "none"
        ):
            handlers.enqueue_index(doc_id)
        elif document["status"] == "ready" and document["chunk_count"] > 0:
            try:
                indexed = search_index.has_document(doc_id)
            except Exception:
                indexed = False
            if not indexed:
                store.update_document(doc_id, index_state="none")
                handlers.enqueue_index(doc_id)


def _spawn_child(command: list[str]) -> subprocess.Popen[bytes]:
    kwargs: dict[str, Any] = {"cwd": str(BACKEND_DIR)}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(command, **kwargs)


# --- supervisor -------------------------------------------------------------


def supervise(stop: _Stop, *, child_command: list[str] | None = None, startup: bool = True) -> int:
    if startup:
        store.ensure_data_dirs()
        store.import_legacy_documents()
        repair_state()

    command = child_command or [sys.executable, "-m", "app.worker", "--child"]
    child: subprocess.Popen[bytes] | None = None
    child_started = 0.0
    fast_failures = 0

    while not stop.requested:
        jobs.touch_worker()

        if child is None and jobs.has_queued():
            child = _spawn_child(command)
            child_started = time.monotonic()
            continue

        if child is not None:
            try:
                code = child.wait(timeout=POLL_SECONDS)
            except subprocess.TimeoutExpired:
                continue
            child = None
            lifetime = time.monotonic() - child_started
            # Nothing is running now, so every “running” job is a dead one.
            _, failed = jobs.requeue_stale_with_failed(force=True)
            for job in failed:
                _reflect(job, "failed")
            if code != 0:
                fast_failures = fast_failures + 1 if lifetime < FAST_FAILURE_WINDOW_SECONDS else 0
                if fast_failures >= MAX_FAST_CHILD_FAILURES:
                    logger.error("Job child keeps failing immediately; pausing for 60s")
                    stop.wait(60.0)
                    fast_failures = 0
                else:
                    stop.wait(CHILD_FAILURE_BACKOFF_SECONDS)
            else:
                fast_failures = 0
            continue

        stop.wait(POLL_SECONDS)

    if child is not None:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        jobs.requeue_stale(force=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=os.environ.get("WORKER_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s worker %(levelname)s %(message)s",
    )
    store.ensure_data_dirs()
    store.import_legacy_documents()

    if "--child" in args:
        return run_child()
    if "--drain" in args:
        repair_state()
        return run_child(max_jobs=10_000, idle_exit_seconds=0.0)

    stop = _Stop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.request())
    logger.info("Worker started (data: %s)", DATA_DIR)
    code = supervise(stop)
    logger.info("Worker stopped")
    return code


if __name__ == "__main__":
    sys.exit(main())
