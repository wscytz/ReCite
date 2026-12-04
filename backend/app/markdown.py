"""Text safety helpers for Markdown exports.

User text has to stay text: no raw HTML tags, and no line that would turn into
a list, heading, quote, thematic break, indented code block or code fence
inside the structure we generate.
"""

from __future__ import annotations

import re

# A line that Markdown would render as a block element if left alone.
_BLOCK_START = re.compile(r"^(?:[-+*]\s|\d+[.)]\s|#{1,6}\s|>|`{3,}|~{3,}|(?:-\s*){3,}$|(?:\*\s*){3,}$|(?:_\s*){3,}$)")


def markdown_text(value: object) -> str:
    """Escape one block of user text for a generated Markdown document."""

    kept: list[str] = []
    for line in str(value).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        escaped = line.replace("\\", "\\\\").replace("<", "\\<").replace(">", "\\>")
        stripped = escaped.lstrip(" \t")
        indent = escaped[: len(escaped) - len(stripped)]
        # Four or more leading spaces (or a leading tab) starts an indented code block.
        if stripped and (len(indent) >= 4 or "\t" in indent):
            indent = indent.replace("\t", "  ")
            if len(indent) >= 4:
                indent = "   "
        if _BLOCK_START.match(stripped):
            escaped = indent + "\\" + stripped
        else:
            escaped = indent + stripped
        kept.append(escaped)
    return "\n".join(kept)


def quote_block(text: str, indent: str = "") -> list[str]:
    """The text as a Markdown blockquote, one line per line."""

    return [
        (f"{indent}> {line}" if line else f"{indent}>")
        for line in markdown_text(text).split("\n")
    ]
