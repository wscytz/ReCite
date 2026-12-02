"""The contract every parser adapter fulfils."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from .chunking import PageResult


class ParseError(ValueError):
    """A document cannot be parsed. Never retried: the file will not change."""


class ParserAdapter(Protocol):
    name: str

    def page_count(self, source: Path) -> int: ...

    def iter_pages(
        self,
        source: Path,
        *,
        doc_id: str,
        doc_name: str,
        start_page: int,
    ) -> Iterator[PageResult]: ...
