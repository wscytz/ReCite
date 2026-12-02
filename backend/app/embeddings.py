"""Optional embeddings through any OpenAI-compatible endpoint.

Nothing here runs unless ``EMBEDDING_MODEL`` is set (backend ``.env``): the
reader stays a pure full-text search tool. ``EMBEDDING_BASE_URL`` and
``EMBEDDING_API_KEY`` default to the chat model's endpoint, so one provider
serves both; Ollama's ``/v1`` works as well.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import litellm

from .llm import model_endpoint_configured, openai_compatible_model

DEFAULT_BASE_URL = "https://api.openai.com/v1"
BATCH_SIZE = 32
MAX_TEXT_CHARS = 6_000


@dataclass(frozen=True, slots=True)
class EmbeddingConfig:
    base_url: str
    api_key: str
    model: str

    @property
    def signature(self) -> str:
        """Identifies the vector space; a different value invalidates stored vectors."""

        return f"{self.base_url}|{self.model}"


def embedding_config() -> EmbeddingConfig | None:
    model = _first(os.getenv("EMBEDDING_MODEL"))
    if not model:
        return None
    base_url = _first(os.getenv("EMBEDDING_BASE_URL"), os.getenv("OPENAI_BASE_URL")) or DEFAULT_BASE_URL
    api_key = _first(os.getenv("EMBEDDING_API_KEY"), os.getenv("OPENAI_API_KEY"))
    # Do not send local text to the default cloud endpoint with no real key.
    if not model_endpoint_configured(api_key, base_url):
        return None
    return EmbeddingConfig(base_url=base_url.rstrip("/"), api_key=api_key or "local", model=model)


async def embed_texts(config: EmbeddingConfig, texts: list[str]) -> list[list[float]]:
    """Embed texts in batches, preserving order. Returns one vector per text."""

    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = [text[:MAX_TEXT_CHARS] or " " for text in texts[start : start + BATCH_SIZE]]
        response = await litellm.aembedding(
            model=openai_compatible_model(config.model),
            api_base=config.base_url,
            api_key=config.api_key,
            input=batch,
            timeout=60.0,
            max_retries=0,
            num_retries=0,
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors.extend([float(value) for value in item.embedding] for item in ordered)
    if len(vectors) != len(texts):
        raise RuntimeError("embedding endpoint returned the wrong number of vectors")
    return vectors


async def embedding_dimension(config: EmbeddingConfig) -> int:
    vector = (await embed_texts(config, ["dimension probe"]))[0]
    if not vector:
        raise RuntimeError("embedding endpoint returned an empty vector")
    return len(vector)


def _first(*values: str | None) -> str | None:
    for value in values:
        if value is not None and value.strip():
            return value.strip()
    return None


def describe() -> dict[str, Any]:
    config = embedding_config()
    if config is not None:
        return {"configured": True, "model": config.model, "reason": None}
    model = _first(os.getenv("EMBEDDING_MODEL"))
    if model:
        return {
            "configured": False,
            "model": None,
            "reason": "EMBEDDING_MODEL 已设置，但端点不可用：需要真实 Key，或把 Base URL 指向本地/兼容网关。",
        }
    return {"configured": False, "model": None, "reason": None}
