"""Optional reranking of retrieval candidates through a hosted cross-encoder.

The endpoint is Jina/Cohere-compatible: ``POST {base}/rerank`` with
``{model, query, documents, top_n}`` and a ``results`` list of
``{index, relevance_score}``. Reranking is strictly an optimization: when it
is unconfigured, slow, or broken, retrieval keeps its original order.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 8.0


@dataclass(frozen=True, slots=True)
class RerankConfig:
    base_url: str
    api_key: str
    model: str


def settings() -> RerankConfig | None:
    base_url = os.getenv("RERANK_BASE_URL", "").strip()
    model = os.getenv("RERANK_MODEL", "").strip()
    if not base_url or not model:
        return None
    return RerankConfig(
        base_url=base_url.rstrip("/"),
        api_key=os.getenv("RERANK_API_KEY", "").strip(),
        model=model,
    )


def describe() -> dict[str, object]:
    config = settings()
    if config is None:
        return {
            "available": False,
            "model": None,
            "host": None,
            "reason": "未配置 RERANK_BASE_URL 与 RERANK_MODEL。",
        }
    return {
        "available": True,
        "model": config.model,
        "host": urlparse(config.base_url).netloc or config.base_url,
        "reason": None,
    }


def endpoint(base_url: str) -> str:
    return base_url if base_url.endswith("/rerank") else base_url + "/rerank"


async def rerank(
    query: str,
    documents: list[str],
    *,
    top_n: int,
    config: RerankConfig | None = None,
) -> list[int] | None:
    """Return 0-based document indices in reranked order, or None on failure."""

    settings_value = config or settings()
    if settings_value is None or not documents:
        return None

    headers = {"Content-Type": "application/json"}
    if settings_value.api_key:
        headers["Authorization"] = f"Bearer {settings_value.api_key}"
    payload = {
        "model": settings_value.model,
        "query": query,
        "documents": documents,
        "top_n": top_n,
    }

    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        response = await client.post(
            endpoint(settings_value.base_url),
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

    results = data.get("results") or data.get("data") or []
    scored: list[tuple[float, int]] = []
    for item in results:
        try:
            position = int(item["index"])
            score = float(item.get("relevance_score", item.get("score", 0.0)))
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= position < len(documents):
            scored.append((score, position))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [position for _score, position in scored[:top_n]]


__all__ = ["RerankConfig", "describe", "endpoint", "rerank", "settings"]
