"""Request schemas for the HTTP API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    # doc_ids is the current multi-document retrieval scope. doc_id is kept as
    # a backwards-compatible single-document/active-document identifier.
    doc_id: str | None = Field(default=None, max_length=64)
    doc_ids: list[str] = Field(default_factory=list, max_length=100)
    question: str = Field(min_length=1, max_length=4000)

    # quick: the original answer machine. socratic: the tutor FSM; the
    # session id comes back in the tutor SSE event and is echoed next turn.
    mode: Literal["quick", "socratic"] = "quick"
    tutor_session_id: str | None = Field(default=None, max_length=64)
    force_reveal: bool = False
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)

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


class TutorSessionRequest(BaseModel):
    doc_ids: list[str] = Field(min_length=1, max_length=100)
    question: str = Field(default="", max_length=4000)


class CardCreateRequest(BaseModel):
    front: str = Field(min_length=1, max_length=8000)
    back: str = Field(min_length=1, max_length=8000)
    source: dict[str, Any] = Field(default_factory=dict)
    deck_id: str = Field(default="default", max_length=64)
    status: Literal["pending", "active"] = "pending"


class CardUpdateRequest(BaseModel):
    front: str | None = Field(default=None, max_length=8000)
    back: str | None = Field(default=None, max_length=8000)
    status: Literal["pending", "active", "suspended"] | None = None
    deck_id: str | None = Field(default=None, max_length=64)


class CardReviewRequest(BaseModel):
    rating: int = Field(ge=1, le=4)
    duration_ms: int | None = Field(default=None, ge=0, le=600_000)


class DeckCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class DeckUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    exam_date: str | None = Field(default=None, max_length=10)
    clear_exam_date: bool = False
    desired_retention: float | None = Field(default=None, ge=0.70, le=0.98)


class BoardCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class BoardSaveRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    graph: dict[str, Any] = Field(default_factory=dict)


class PodcastCreateRequest(BaseModel):
    doc_ids: list[str] = Field(min_length=1, max_length=10)
    title: str | None = Field(default=None, max_length=120)
    focus: str = Field(default="", max_length=500)


class ZoteroImportRequest(BaseModel):
    attachment_key: str = Field(min_length=1, max_length=32)
    kind: Literal["textbook", "reference"] = "reference"


class ZoteroAutoImportRequest(BaseModel):
    enabled: bool


class AnkiPushRequest(BaseModel):
    deck_name: str | None = Field(default=None, max_length=120)
    status: Literal["active", "pending", "suspended", "all"] = "active"
    deck_id: str | None = Field(default=None, max_length=64)
    card_ids: list[str] | None = Field(default=None, max_length=500)


class MarkdownCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=5_000_000)
    kind: Literal["textbook", "reference"] = "reference"
    source_doc_ids: list[str] = Field(default_factory=list, max_length=50)
    origin: Literal["ai_note", "manual"] = "ai_note"


class ExplainRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64)
    section: int = Field(default=1, ge=1, le=50_000)
    quote: str = Field(min_length=1, max_length=6_000)
    section_text: str = Field(default="", max_length=8_000)
    heading: str = Field(default="", max_length=300)
    mode: Literal["hint", "expand", "verify"] = "expand"
    user_note: str = Field(default="", max_length=2_000)
    compare_doc_ids: list[str] = Field(default_factory=list, max_length=100)

    api_key: str | None = Field(default=None, max_length=8192)
    base_url: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=256)


