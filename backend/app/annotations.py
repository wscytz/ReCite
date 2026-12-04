"""W3C Web Annotation Data Model selectors for every locator we persist.

One shape for every format: a ``FragmentSelector`` that gets you to the place,
plus a ``TextQuoteSelector`` that finds it again when the layout moves.

PDF   : ``page=N`` fragment (RFC 3778) + SVGSelector with normalized rects.
EPUB  : ``epubcfi(...)`` fragment.
Both  : TextQuoteSelector (exact quote + prefix/suffix) stored redundantly.
"""

from __future__ import annotations

import re
from typing import Any

PDF_FRAGMENT_CONFORMS_TO = "http://tools.ietf.org/rfc/rfc3778"
EPUB_CFI_CONFORMS_TO = "http://www.idpf.org/epub/linking/cfi/epub-cfi.html"
MD_SECTION_CONFORMS_TO = "urn:recite:markdown-section"
ANNOTATION_CONTEXT = "http://www.w3.org/ns/anno.jsonld"

QUOTE_MAX_CHARS = 80
CONTEXT_CHARS = 32

MOTIVATIONS = frozenset({"highlighting", "commenting", "note-taking", "bookmarking"})
MAX_NOTE_CHARS = 8_000

_PAGE_FRAGMENT_RE = re.compile(r"^page=(\d+)$")
_MD_FRAGMENT_RE = re.compile(r"^section=(\d+)(?:;line=(\d+)-(\d+))?$")
_CFI_RE = re.compile(r"^epubcfi\([0-9A-Za-z,:;!@/\[\]\-_.~%'()*]+\)$")
_WHITESPACE_RE = re.compile(r"\s+")
_SVG_RECTS_RE = re.compile(
    r"^<svg xmlns='http://www\.w3\.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'>"
    r"(?:<rect x='\d+' y='\d+' width='\d+' height='\d+'/>)+"
    r"</svg>$"
)


def normalize_text(value: str) -> str:
    """Collapse every whitespace run to one space, for quote matching."""

    return _WHITESPACE_RE.sub(" ", value).strip()


def text_quote_selector(text: str, *, before: str = "", after: str = "") -> dict[str, Any]:
    """A short exact quote with a little context on each side."""

    exact = normalize_text(text)[:QUOTE_MAX_CHARS]
    return {
        "type": "TextQuoteSelector",
        "exact": exact,
        "prefix": normalize_text(before)[-CONTEXT_CHARS:],
        "suffix": normalize_text(after)[:CONTEXT_CHARS],
    }


def pdf_selectors(page: int, bboxes: list[list[float]]) -> list[dict[str, Any]]:
    rects = "".join(
        "<rect x='{x}' y='{y}' width='{w}' height='{h}'/>".format(
            x=round(bbox[0] * 1000),
            y=round(bbox[1] * 1000),
            w=round((bbox[2] - bbox[0]) * 1000),
            h=round((bbox[3] - bbox[1]) * 1000),
        )
        for bbox in bboxes
    )
    return [
        {"type": "FragmentSelector", "conformsTo": PDF_FRAGMENT_CONFORMS_TO, "value": f"page={page}"},
        {
            "type": "SVGSelector",
            "value": (
                "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' "
                f"preserveAspectRatio='none'>{rects}</svg>"
            ),
        }
    ]


def epub_selectors(cfi: str) -> list[dict[str, Any]]:
    return [
        {"type": "FragmentSelector", "conformsTo": EPUB_CFI_CONFORMS_TO, "value": cfi}
    ]


def markdown_selectors(
    section: int,
    line_start: int | None = None,
    line_end: int | None = None,
) -> list[dict[str, Any]]:
    sec = max(1, int(section))
    if line_start is not None and line_end is not None and 1 <= line_start <= line_end:
        value = f"section={sec};line={line_start}-{line_end}"
    else:
        value = f"section={sec}"
    return [
        {"type": "FragmentSelector", "conformsTo": MD_SECTION_CONFORMS_TO, "value": value}
    ]


def page_from_selectors(selectors: list[dict[str, Any]]) -> int | None:
    for selector in selectors:
        if selector.get("type") != "FragmentSelector":
            continue
        raw = str(selector.get("value", ""))
        match = _PAGE_FRAGMENT_RE.fullmatch(raw) or _MD_FRAGMENT_RE.fullmatch(raw)
        if match:
            return int(match.group(1))
    return None


def cfi_from_selectors(selectors: list[dict[str, Any]]) -> str | None:
    for selector in selectors:
        if selector.get("type") == "FragmentSelector" and str(selector.get("value", "")).startswith("epubcfi("):
            return str(selector["value"])
    return None


def normalize_annotation(
    payload: Any,
    *,
    doc_id: str,
    doc_format: str,
    annotation_id: str,
    now: str,
    page_count: int = 0,
) -> dict[str, Any]:
    """Validate a client annotation and return the canonical stored form."""

    if not isinstance(payload, dict):
        raise ValueError("标注必须是一个 JSON 对象。")

    motivation = payload.get("motivation") or "highlighting"
    if motivation not in MOTIVATIONS:
        raise ValueError("不支持的标注类型。")

    target = payload.get("target")
    if not isinstance(target, dict):
        raise ValueError("标注缺少定位信息。")
    selectors = target.get("selector")
    if isinstance(selectors, dict):
        selectors = [selectors]
    if not isinstance(selectors, list) or not selectors:
        raise ValueError("标注至少需要一个定位选择器。")

    cleaned: list[dict[str, Any]] = []
    has_quote = False
    has_fragment = False

    for selector in selectors:
        if not isinstance(selector, dict):
            raise ValueError("定位选择器格式无效。")
        kind = selector.get("type")
        value = str(selector.get("value", ""))

        if kind == "TextQuoteSelector":
            exact = str(selector.get("exact", ""))
            if not exact.strip():
                raise ValueError("引文不能为空。")
            if len(exact) > 20_000:
                raise ValueError("引文过长。")
            has_quote = True
            cleaned.append(
                {
                    "type": "TextQuoteSelector",
                    "exact": exact,
                    "prefix": str(selector.get("prefix", ""))[:CONTEXT_CHARS * 4],
                    "suffix": str(selector.get("suffix", ""))[:CONTEXT_CHARS * 4],
                }
            )

        elif kind == "FragmentSelector" and doc_format == "pdf":
            match = _PAGE_FRAGMENT_RE.fullmatch(value)
            if not match or int(match.group(1)) < 1:
                raise ValueError("PDF 定位必须是 page=N。")
            if page_count and int(match.group(1)) > page_count:
                raise ValueError("标注页码超出资料范围。")
            has_fragment = True
            cleaned.append(
                {"type": "FragmentSelector", "conformsTo": PDF_FRAGMENT_CONFORMS_TO, "value": value}
            )

        elif kind == "FragmentSelector" and doc_format == "epub":
            if not _CFI_RE.fullmatch(value):
                raise ValueError("EPUB 定位必须是 epubcfi(...)。")
            has_fragment = True
            cleaned.append(
                {"type": "FragmentSelector", "conformsTo": EPUB_CFI_CONFORMS_TO, "value": value}
            )

        elif kind == "FragmentSelector" and doc_format == "md":
            match = _MD_FRAGMENT_RE.fullmatch(value)
            if not match or int(match.group(1)) < 1:
                raise ValueError("Markdown 定位必须是 section=N 或 section=N;line=S-E。")
            sec = int(match.group(1))
            if page_count and sec > page_count:
                raise ValueError("标注小节超出资料范围。")
            if match.group(2) is not None and match.group(3) is not None:
                l_start, l_end = int(match.group(2)), int(match.group(3))
                if l_start < 1 or l_end < l_start:
                    raise ValueError("Markdown 行号范围无效。")
            has_fragment = True
            cleaned.append(
                {"type": "FragmentSelector", "conformsTo": MD_SECTION_CONFORMS_TO, "value": value}
            )

        elif kind == "SVGSelector" and doc_format == "pdf":
            if not _valid_svg_rects(value):
                raise ValueError("SVGSelector 只允许包含矩形。")
            cleaned.append({"type": "SVGSelector", "value": value})

        else:
            raise ValueError("不支持的定位选择器。")

    if not has_fragment:
        raise ValueError("标注缺少 FragmentSelector。")
    if not has_quote:
        # The quote is what finds the highlight again when a CFI or a layout
        # has moved; every locator stores one.
        raise ValueError("标注必须附带引文（TextQuoteSelector），用于版面变化后重新定位。")

    body = _normalize_body(payload.get("body"))

    annotation: dict[str, Any] = {
        "@context": ANNOTATION_CONTEXT,
        "id": f"urn:justasimple-reader:annotation:{annotation_id}",
        "type": "Annotation",
        "motivation": motivation,
        "created": str(payload.get("created") or now),
        "modified": now,
        "target": {"source": doc_id, "selector": cleaned},
    }
    if body:
        annotation["body"] = body
    return annotation


def update_annotation(
    existing: dict[str, Any],
    payload: Any,
    *,
    now: str,
) -> dict[str, Any]:
    """Update mutable user fields (body / motivation) without moving target locators."""

    if not isinstance(payload, dict):
        raise ValueError("标注更新必须是一个 JSON 对象。")

    updated = dict(existing)
    if "motivation" in payload:
        motivation = payload.get("motivation") or "highlighting"
        if motivation not in MOTIVATIONS:
            raise ValueError("不支持的标注类型。")
        updated["motivation"] = motivation

    if "body" in payload:
        body = _normalize_body(payload.get("body"))
        if body:
            updated["body"] = body
        else:
            updated.pop("body", None)

    updated["modified"] = now
    return updated


def _normalize_body(body: Any) -> list[dict[str, Any]]:
    if body is None or body == "" or body == []:
        return []
    if isinstance(body, str):
        body = [{"type": "TextualBody", "purpose": "commenting", "value": body}]
    if not isinstance(body, list):
        raise ValueError("标注正文的格式无效。")

    cleaned: list[dict[str, Any]] = []
    for entry in body:
        if isinstance(entry, str):
            entry = {"type": "TextualBody", "purpose": "commenting", "value": entry}
        if not isinstance(entry, dict) or entry.get("type") != "TextualBody":
            raise ValueError("标注正文只支持文本。")
        value = str(entry.get("value", "")).strip()
        if not value:
            continue
        if len(value) > MAX_NOTE_CHARS:
            raise ValueError("标注备注过长。")
        cleaned.append(
            {"type": "TextualBody", "purpose": str(entry.get("purpose") or "commenting"), "value": value}
        )
    return cleaned


def _valid_svg_rects(value: str) -> bool:
    """Accept exactly the canonical form :func:`pdf_selectors` produces.

    The stored value is injected into the page as markup, so anything
    outside ``<svg>`` + ``<rect>`` with integer coordinates is rejected.
    """

    return len(value) <= 20_000 and _SVG_RECTS_RE.fullmatch(value) is not None
