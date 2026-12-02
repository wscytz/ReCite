"""Request schemas for the HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    # doc_ids is the current multi-document retrieval scope. doc_id is kept as
    # a backwards-compatible single-document/active-document identifier.
    doc_id: str | None = Field(default=None, max_length=64)
    doc_ids: list[str] = Field(default_factory=list, max_length=100)
    question: str = Field(min_length=1, max_length=4000)

    # Optional Snip-to-Ask payload. image_base64 contains raw PNG base64 or a
    # data:image/png URL; page_text is the frontend-extracted text of that page.
    image_base64: str | None = Field(default=None, max_length=12_000_000)
    page: int | None = Field(default=None, ge=1, le=10_000)
    page_text: str | None = Field(default=None, max_length=20_000)
    snip_doc_id: str | None = Field(default=None, max_length=64)

    api_key: str | None = Field(default=None, max_length=8192)
    base_url: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=256)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("问题不能为空")
        return value
