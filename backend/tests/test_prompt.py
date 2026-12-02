"""Model-facing contracts that are easy to drop by accident."""

from __future__ import annotations

from app.llm import SYSTEM_PROMPT


def test_system_prompt_teaches_the_artifact_fence() -> None:
    # The sandbox renderer keys off this exact language token.
    assert "```artifact" in SYSTEM_PROMPT
    assert "自包含" in SYSTEM_PROMPT
    assert "禁止外部 URL" in SYSTEM_PROMPT


def test_system_prompt_teaches_declarative_fences() -> None:
    # The JSON validators key off these language tokens too.
    assert "```chart" in SYSTEM_PROMPT
    assert "```compare" in SYSTEM_PROMPT
    assert "```quiz" in SYSTEM_PROMPT
    assert '"answer"' in SYSTEM_PROMPT
