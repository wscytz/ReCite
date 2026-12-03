"""Offline retrieval evaluation against ``docs/eval_cases.jsonl``.

Read-only: queries the local LanceDB index and/or in-memory BM25 fallback
without calling any LLM or modifying stored documents.

Usage:
    cd backend && uv run python scripts/eval_retrieval.py
    cd backend && uv run python scripts/eval_retrieval.py --mode both --top-k 6
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
DEFAULT_CASES = REPO_DIR / "docs" / "eval_cases.jsonl"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import retrieval, store  # noqa: E402


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        item = json.loads(raw)
        question = str(item.get("question") or "").strip()
        expected = item.get("expected")
        if not question or not isinstance(expected, dict):
            continue
        observed = item.get("observed")
        # Historical A/B comparison snapshots record two arms for a prior case.
        if item.get("ab_snapshot") or (
            isinstance(observed, dict) and "baseline" in observed and "contextual" in observed
        ):
            continue
        doc_match = str(item.get("doc_match") or item.get("source") or "").strip()
        key = (question, doc_match)
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        cases.append(item)
    return cases


def resolve_doc_id(case: dict[str, Any], documents: list[dict[str, Any]]) -> dict[str, Any] | None:
    doc_match = str(case.get("doc_match") or "").strip().lower()
    if doc_match:
        for doc in documents:
            if doc_match in str(doc["name"]).lower():
                return doc
        return None
    source = str(case.get("source") or "").strip().lower()
    if source:
        for doc in documents:
            stem = Path(str(doc["name"])).stem.lower()
            base = stem.split("-")[0].split(".")[0]
            if base and len(base) >= 2 and base in source:
                return doc
    return None


def expected_pages(case: dict[str, Any]) -> set[int]:
    expected = case.get("expected") or {}
    pages: set[int] = set()
    if isinstance(expected.get("pages"), list):
        for value in expected["pages"]:
            try:
                pages.add(int(value))
            except (TypeError, ValueError):
                pass
    if expected.get("page") is not None:
        try:
            pages.add(int(expected["page"]))
        except (TypeError, ValueError):
            pass
    return pages


def find_expected_rank(chunks: list[dict[str, Any]], case: dict[str, Any]) -> int | None:
    pages = expected_pages(case)
    quote = str((case.get("expected") or {}).get("quote") or "").strip()
    compact_quote = "".join(quote.split())

    for rank, chunk in enumerate(chunks, start=1):
        if pages and int(chunk.get("page", 0)) in pages:
            return rank
        if not pages and compact_quote and compact_quote in "".join(str(chunk.get("text", "")).split()):
            return rank
    return None


async def evaluate_cases(
    cases: list[dict[str, Any]],
    *,
    mode: str = "fts",
    top_k: int = 6,
) -> dict[str, Any]:
    documents = store.list_documents(ready_only=True)
    evaluated: list[dict[str, Any]] = []
    skipped = 0

    for case in cases:
        doc = resolve_doc_id(case, documents)
        if doc is None:
            skipped += 1
            continue
        question = str(case["question"]).strip()
        if mode == "bm25":
            chunks = retrieval.retrieve_top_chunks_bm25([doc["id"]], question, top_k=top_k, require_match=True)
        else:
            chunks = await retrieval.retrieve_top_chunks([doc["id"]], question, top_k=top_k, require_match=True)
        rank = find_expected_rank(chunks, case)
        evaluated.append(
            {
                "id": str(case.get("id") or ""),
                "question": question,
                "doc_name": doc["name"],
                "expected_pages": sorted(expected_pages(case)),
                "rank": rank,
                "top_pages": [int(chunk["page"]) for chunk in chunks[:top_k]],
            }
        )

    total = len(evaluated)
    hit1 = sum(1 for row in evaluated if row["rank"] == 1)
    hit3 = sum(1 for row in evaluated if row["rank"] is not None and row["rank"] <= 3)
    hitk = sum(1 for row in evaluated if row["rank"] is not None)
    mrr = sum((1.0 / row["rank"]) for row in evaluated if row["rank"] is not None) / total if total else 0.0
    return {
        "mode": mode,
        "top_k": top_k,
        "evaluated": total,
        "skipped": skipped,
        "hit_at_1": hit1,
        "hit_at_3": hit3,
        "hit_at_k": hitk,
        "mrr": round(mrr, 4),
        "cases": evaluated,
    }


def _print_report(report: dict[str, Any]) -> None:
    total = report["evaluated"]
    k = report["top_k"]
    print(
        f"[{report['mode']}] evaluated={total} skipped={report['skipped']} "
        f"Hit@1={report['hit_at_1']}/{total} Hit@3={report['hit_at_3']}/{total} "
        f"Hit@{k}={report['hit_at_k']}/{total} MRR@{k}={report['mrr']:.4f}"
    )
    for row in report["cases"]:
        rank_label = str(row["rank"]) if row["rank"] is not None else "MISS"
        print(
            f"  {row['id']:<16} rank={rank_label:<4} exp={str(row['expected_pages']):<10} "
            f"top={str(row['top_pages'][:4]):<18} {row['question']}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate local retrieval quality against eval_cases.jsonl.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--mode", choices=("fts", "bm25", "both"), default="fts")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    modes = ("fts", "bm25") if args.mode == "both" else (args.mode,)
    reports = [asyncio.run(evaluate_cases(cases, mode=m, top_k=max(1, args.top_k))) for m in modes]

    if args.json:
        print(json.dumps(reports if len(reports) > 1 else reports[0], ensure_ascii=False, indent=2))
    else:
        for report in reports:
            _print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
