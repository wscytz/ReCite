"""EPUB: spine order, table of contents, and chapters as chunks with EPUB CFIs.

The CFI arithmetic mirrors foliate-js's ``epubcfi.js``, because that is what
resolves these CFIs in the browser:

* only element and character-data nodes are counted (comments and processing
  instructions are skipped, but text after them is still a text node);
* runs of adjacent text nodes form one chunk, and a missing chunk between two
  elements still occupies an index;
* the in-document path starts at ``body``, not at the root element.

CFIs are verified against the reader: a chunk's CFI must resolve to its text.
Every chunk therefore also stores a TextQuoteSelector, which re-anchors the
highlight by text when a CFI no longer resolves.
"""

from __future__ import annotations

import html.entities
import posixpath
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from lxml import etree

from .. import annotations
from .base import ParseError
from .chunking import MAX_CHUNK_CHARS, PageResult, Unit, build_chunks, clean_text, split_long_text

name = "epub"

XHTML_NS = "http://www.w3.org/1999/xhtml"
OPF_NS = "http://www.idpf.org/2007/opf"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
CONTAINER_PATH = "META-INF/container.xml"
NAV_MEDIA_TYPE = "application/x-dtbncx+xml"
SVG_NS = "http://www.w3.org/2000/svg"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"

CONTENT_MEDIA_TYPES = frozenset({"application/xhtml+xml", "text/html", "application/xml", "text/xml"})

_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details",
        "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup",
        "html", "legend", "li", "main", "ol", "option", "p", "pre", "section", "summary", "table",
        "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
# Either carries no reading text, or is an aid that would repeat into every chapter.
_SKIP_TAGS = frozenset(
    {
        "script", "style", "head", "template", "iframe", "object", "embed", "audio", "video",
        "rt", "rp", "canvas", "map", "area", "nav", "noscript", "input", "select", "button",
        "textarea", "frame", "frameset", "base", "meta", "link",
    }
)
_XML_PREDEFINED = frozenset({"lt", "gt", "amp", "quot", "apos"})
_NAMED_ENTITY_RE = re.compile(rb"&([a-zA-Z][a-zA-Z0-9]{1,31});")
_WHITESPACE = " \t\n\r\f\v"


# --- CFI arithmetic (mirrors foliate-js/epubcfi.js) --------------------------


@dataclass(frozen=True, slots=True)
class Part:
    index: int
    offset: int | None = None


def _part_to_string(part: Part) -> str:
    # "CFI expressions [..] SHOULD include an explicit character offset"
    return f"/{part.index}" + (f":{part.offset}" if part.offset is not None and part.index % 2 else "")


def _path(parts: list[Part]) -> str:
    return "".join(_part_to_string(part) for part in parts)


def range_cfi(package: list[Part], start: list[Part], end: list[Part]) -> str:
    if start == end:
        return f"epubcfi({_path(package)}!{_path(start)})"

    parent: list[Part] = []
    local_start: list[Part] = []
    local_end: list[Part] = []
    push_to_parent = True
    for position in range(max(len(start), len(end))):
        a = start[position] if position < len(start) else None
        b = end[position] if position < len(end) else None
        # As upstream: an offset of 0 does not disqualify a step from the parent.
        same = a is not None and b is not None and a.index == b.index and not a.offset and not b.offset
        push_to_parent = push_to_parent and same
        if push_to_parent:
            parent.append(a)  # type: ignore[arg-type]
        else:
            if a is not None:
                local_start.append(a)
            if b is not None:
                local_end.append(b)
    # foliate's buildRange format: the package path only on the parent, and
    # the start/end as the local remainder after the shared prefix.
    return "epubcfi(" + ",".join([f"{_path(package)}!{_path(parent)}", _path(local_start), _path(local_end)]) + ")"


@dataclass(slots=True)
class _TextNode:
    parent: Any
    key: Any  # "text" for the leading text node, else the node whose tail this is
    value: str

    @property
    def length(self) -> int:
        return len(self.value)


class _Dom:
    """Indexes one XML document the way the CFI resolver walks it."""

    def __init__(self, root: Any) -> None:
        self.root = root
        self.children: dict[int, list[Any]] = {}
        self.indexed: dict[int, list[Any]] = {}
        # lxml proxies are only identity-stable while referenced; keep them all.
        self._alive: list[Any] = [root]
        cursor = 0
        while cursor < len(self._alive):
            node = self._alive[cursor]
            cursor += 1
            for child in node:  # lxml yields comments and processing instructions too
                self._alive.append(child)
        for node in self._alive:
            if _is_misc(node):
                continue
            self.children[id(node)] = self._visible_children(node)

    @staticmethod
    def _visible_children(element: Any) -> list[Any]:
        """Elements and character data, in document order."""

        nodes: list[Any] = []
        if element.text:
            nodes.append(_TextNode(element, "text", element.text))
        for child in element:
            if not _is_misc(child):
                nodes.append(child)
            if child.tail:
                nodes.append(_TextNode(element, child, child.tail))
        return nodes

    def index_children(self, element: Any) -> list[Any]:
        cached = self.indexed.get(id(element))
        if cached is not None:
            return cached

        # Result slots: [element, text, element, text, ..., element] with
        # "one chunk between each pair of child elements", then two virtual
        # elements at each end.
        slots: list[Any] = []
        for node in self.children.get(id(element), []):
            if not slots:
                slots.append(node)
            elif isinstance(node, _TextNode):
                last = slots[-1]
                if isinstance(last, list):
                    last.append(node)
                elif isinstance(last, _TextNode):
                    slots[-1] = [last, node]
                else:
                    slots.append(node)
            else:
                last = slots[-1]
                if not isinstance(last, _TextNode) and not isinstance(last, list):
                    slots.append(None)
                slots.append(node)
        if slots and not isinstance(slots[0], (_TextNode, list)):
            slots.insert(0, "first")
        if slots and not isinstance(slots[-1], (_TextNode, list)):
            slots.append("last")
        slots.insert(0, "before")
        slots.append("after")
        self.indexed[id(element)] = slots
        return slots

    def text_parts(self, node: _TextNode, offset: int) -> list[Part]:
        slots = self.index_children(node.parent)
        for position, slot in enumerate(slots):
            if isinstance(slot, list):
                base = 0
                for member in slot:
                    if member is node:
                        return self.element_parts(node.parent) + [Part(position, base + offset)]
                    base += member.length
            elif isinstance(slot, _TextNode) and slot is node:
                return self.element_parts(node.parent) + [Part(position, offset)]
        raise ParseError("EPUB 内部错误：文本节点不在其父节点下。")

    def element_parts(self, element: Any) -> list[Part]:
        """Steps from the element up to (not including) the document element."""

        parent = element.getparent()
        if parent is None:  # element is the document element
            return []
        own = [Part(position) for position, slot in enumerate(self.index_children(parent)) if slot is element]
        if not own:
            return []
        if parent.getparent() is None:
            return own
        return self.element_parts(parent) + own


def _is_misc(node: Any) -> bool:
    return node.tag is etree.Comment or node.tag is etree.ProcessingInstruction


# --- the package document ----------------------------------------------------


@dataclass(slots=True)
class SpineItem:
    href: str  # archive path
    media_type: str


@dataclass(slots=True)
class Package:
    title: str
    spine: list[SpineItem]
    toc: list[dict[str, str]]
    item_paths: list[list[Part]]  # the package-document path of each spine item


def read_package(archive: zipfile.ZipFile) -> Package:
    try:
        container = _parse_xml(archive.read(CONTAINER_PATH))
        rootfile = container.find(f".//{{{CONTAINER_NS}}}rootfile")
        package_path = (rootfile.get("full-path") if rootfile is not None else "") or ""
        if not package_path or package_path not in archive.namelist():
            raise ParseError("EPUB 缺少 OPF 包文档。")
        package = _parse_xml(archive.read(package_path))
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ParseError("这不是一个有效的 EPUB 文件。") from exc

    base_dir = posixpath.dirname(package_path)

    def resolve(href: str) -> str:
        return posixpath.normpath(posixpath.join(base_dir, unquote(href.split("#")[0])))

    title = ""
    for element in package.iter():
        if isinstance(element.tag, str) and etree.QName(element).localname == "title":
            title = (element.text or "").strip()
            break

    manifest: dict[str, tuple[str, str]] = {}
    nav_href = ncx_href = ""
    for item in package.iter(f"{{{OPF_NS}}}item"):
        item_id = item.get("id") or ""
        href = item.get("href") or ""
        media_type = item.get("media-type") or ""
        properties = (item.get("properties") or "").split()
        if href:
            manifest[item_id] = (resolve(href), media_type)
        if "nav" in properties:
            nav_href = resolve(href)
        if media_type == NAV_MEDIA_TYPE:
            ncx_href = resolve(href)

    spine: list[SpineItem] = []
    item_elements: list[Any] = []
    spine_element = None
    for candidate in package.iter(f"{{{OPF_NS}}}spine"):
        spine_element = candidate
        break
    if spine_element is None:
        raise ParseError("EPUB 的阅读顺序（spine）为空。")
    for itemref in spine_element.iter(f"{{{OPF_NS}}}itemref"):
        idref = itemref.get("idref") or ""
        href, media_type = manifest.get(idref, ("", ""))
        item_elements.append(itemref)
        spine.append(SpineItem(href=href, media_type=media_type))
    if not spine:
        raise ParseError("EPUB 的阅读顺序（spine）为空。")

    # Real package-document paths (not the /6/2n convention), so CFIs stay
    # valid whatever elements precede <spine>.
    dom = _Dom(package)
    spine_path = dom.element_parts(spine_element)
    item_paths: list[list[Part]] = []
    for itemref in item_elements:
        for position, slot in enumerate(dom.index_children(spine_element)):
            if slot is itemref:  # whitespace between itemrefs is a text slot, never an item
                item_paths.append([*spine_path, Part(position)])
                break

    toc: list[dict[str, str]] = []
    try:
        if nav_href and nav_href in archive.namelist():
            toc = _nav_toc(_parse_xml(archive.read(nav_href)), posixpath.dirname(nav_href), base_dir)
        elif ncx_href and ncx_href in archive.namelist():
            toc = _ncx_toc(_parse_xml(archive.read(ncx_href)), posixpath.dirname(ncx_href), base_dir)
    except ParseError:
        toc = []

    return Package(title=title, spine=spine, toc=toc, item_paths=item_paths)


def _nav_toc(nav: Any, nav_dir: str, base_dir: str) -> list[dict[str, str]]:
    toc_element = None
    for candidate in nav.iter(f"{{{XHTML_NS}}}nav"):
        types = (candidate.get(EPUB_TYPE) or "").split()
        if "toc" in types:
            toc_element = candidate
            break
    if toc_element is None:
        for candidate in nav.iter(f"{{{XHTML_NS}}}nav"):
            toc_element = candidate
            break
    if toc_element is None:
        return []

    entries: list[dict[str, str]] = []

    def walk(items: Any, level: int) -> None:
        for li in items.findall(f"{{{XHTML_NS}}}li"):
            label = ""
            href = ""
            for child in li:
                if _is_misc(child):
                    continue
                local = _local(child)
                if local == "a":
                    href = child.get("href") or ""
                    label = " ".join("".join(child.itertext()).split())
                elif local == "span" and not label:
                    label = " ".join("".join(child.itertext()).split())
            if label and level <= 6:
                entries.append({"label": label[:200], "href": _toc_href(href, nav_dir, base_dir), "level": str(level)})
            for nested in li.findall(f"{{{XHTML_NS}}}ol"):
                walk(nested, level + 1)

    for items in toc_element.findall(f"{{{XHTML_NS}}}ol"):
        walk(items, 1)
    return entries


def _ncx_toc(ncx: Any, ncx_dir: str, base_dir: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []

    def walk(parent: Any, level: int) -> None:
        for point in parent.findall(f"{{{NCX_NS}}}navPoint"):
            label = "".join(point.itertext()).strip()
            content = point.find(f"{{{NCX_NS}}}content")
            href = content.get("src") if content is not None else ""
            if label and level <= 6:
                entries.append({"label": label[:200], "href": _toc_href(href or "", ncx_dir, base_dir), "level": str(level)})
            walk(point, level + 1)

    nav_map = ncx.find(f"{{{NCX_NS}}}navMap")
    if nav_map is not None:
        walk(nav_map, 1)
    return entries


def _toc_href(href: str, doc_dir: str, base_dir: str) -> str:
    path, _, fragment = href.partition("#")
    resolved = posixpath.normpath(posixpath.join(doc_dir, unquote(path)))
    # Table-of-contents links are stored relative to the package document,
    # which is how the reader resolves them.
    if base_dir:
        resolved = posixpath.relpath(resolved, base_dir)
    resolved = resolved.lstrip("/")
    return resolved + (f"#{fragment}" if fragment else "")


def _parse_xml(data: bytes) -> Any:
    data = _expand_named_entities(data)
    try:
        return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        try:
            recovered = etree.fromstring(
                data, etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
            )
        except etree.XMLSyntaxError:
            raise ParseError("EPUB 中的 XML 文档无法解析。") from exc
        if recovered is None:
            raise ParseError("EPUB 中的 XML 文档无法解析。") from exc
        return recovered


def _expand_named_entities(data: bytes) -> bytes:
    """Browsers accept HTML named entities in XHTML; libxml2 does not."""

    def replace(match: re.Match[bytes]) -> bytes:
        name = match.group(1).decode("ascii")
        if name in _XML_PREDEFINED:
            return match.group(0)
        value = html.entities.html5.get(name + ";")
        if value is None:
            return match.group(0)
        return "".join(f"&#{ord(character)};" for character in value).encode("ascii")

    return _NAMED_ENTITY_RE.sub(replace, data)


# --- chapters ---------------------------------------------------------------


def page_count(source: Path) -> int:
    return len(_read_package_from(source).spine)


def describe(source: Path) -> dict[str, Any]:
    package = _read_package_from(source)
    return {"pages": len(package.spine), "toc": package.toc, "title": package.title}


def iter_pages(
    source: Path,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
    on_progress=None,
) -> Iterator[PageResult]:
    with zipfile.ZipFile(source) as archive:
        package = read_package(archive)
        total = len(package.spine)
        names = set(archive.namelist())
        heading: str | None = None

        for index in range(max(1, start_page) - 1, total):
            item = package.spine[index]
            page_number = index + 1
            if on_progress is not None:
                on_progress(page_number / total)
            if item.media_type not in CONTENT_MEDIA_TYPES or item.href not in names:
                continue

            try:
                root = _parse_xml(archive.read(item.href))
            except ParseError:
                continue
            if _local(root) != "html":
                continue

            dom = _Dom(root)
            units = _Chapter(dom).units()
            if not units:
                continue

            package_path = package.item_paths[index]
            chunks = build_chunks(
                units,
                doc_id=doc_id,
                doc_name=doc_name,
                page=page_number,
                locate=_locator(package_path),
                initial_heading=heading,
            )
            if chunks and chunks[-1].get("heading"):
                heading = str(chunks[-1]["heading"])
            yield PageResult(page=page_number, total_pages=total, chunks=chunks)


def _read_package_from(source: Path) -> Package:
    try:
        with zipfile.ZipFile(source) as archive:
            return read_package(archive)
    except zipfile.BadZipFile as exc:
        raise ParseError("这不是一个有效的 EPUB 文件。") from exc


def _locator(package_path: list[Part]):
    def locate(group: list[Unit]) -> dict[str, Any]:
        start = group[0].locator[0]
        end = group[-1].locator[1]
        cfi = range_cfi(package_path, start, end)
        return {"cfi": cfi, "selectors": annotations.epub_selectors(cfi)}

    return locate


def _local(element: Any) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


class _Chapter:
    """Flattens one chapter into units: block-level runs of inline content."""

    def __init__(self, dom: _Dom) -> None:
        self.dom = dom
        self._units: list[Unit] = []
        self.pending: list[tuple] = []

    def units(self) -> list[Unit]:
        body = next((node for node in self.dom.root.iter() if not _is_misc(node) and _local(node) == "body"), None)
        self._visit(body if body is not None else self.dom.root, verbatim=False, heading=False)
        self._flush(False, False)
        expanded: list[Unit] = []
        for unit in self._units:
            if len(unit.text) <= MAX_CHUNK_CHARS:
                expanded.append(unit)
                continue
            for piece in split_long_text(unit.text, MAX_CHUNK_CHARS, verbatim=unit.verbatim):
                if piece:
                    expanded.append(
                        Unit(text=piece, locator=unit.locator, verbatim=unit.verbatim, heading=unit.heading)
                    )
        return expanded

    def _flush(self, verbatim: bool, heading: bool) -> None:
        raw: list[str] = []
        first: tuple[_TextNode, int] | None = None
        last: tuple[_TextNode, int] | None = None
        fallback = None
        for segment in self.pending:
            kind = segment[0]
            if kind == "text":
                node = segment[1]
                lead = len(node.value) - len(node.value.lstrip(_WHITESPACE))
                trail = len(node.value.rstrip(_WHITESPACE))
                if lead < trail:  # carries a non-blank character
                    if first is None:
                        first = (node, lead)
                    last = (node, trail)
                raw.append(node.value)
            elif kind == "br":
                raw.append("\n")
            elif kind == "gap":
                raw.append(segment[1])
            else:  # alt text: readable, but anchored to its element
                raw.append(segment[1])
                fallback = fallback or segment[2]
        # Clear in place: callers hold a reference to this list.
        self.pending.clear()

        text = clean_text("".join(raw), verbatim=verbatim)
        if not text:
            return
        if first is not None:
            start = self.dom.text_parts(first[0], first[1])
            end = self.dom.text_parts(last[0], last[1])  # type: ignore[arg-type]
        elif fallback is not None:
            start = end = self.dom.element_parts(fallback)
            if not start:
                return
        else:
            return
        self._units.append(Unit(text=text, locator=(start, end), verbatim=verbatim, heading=heading))

    def _visit(self, element: Any, *, verbatim: bool, heading: bool) -> None:
        local = _local(element)
        pending = self.pending
        for node in self.dom.children.get(id(element), []):
            if isinstance(node, _TextNode):
                pending.append(("text", node))
                continue

            child = _local(node)
            namespace = _namespace(node)
            if namespace == XHTML_NS:
                if child in _SKIP_TAGS:
                    continue
            elif namespace == SVG_NS:
                continue
            elif namespace == MATHML_NS:
                # MathML tokens ("x", "+", "y") read as noise; only the
                # author-supplied alternative text is worth indexing.
                alt = (node.get("alttext") or "").strip()
                if alt:
                    pending.append(("alt", alt, node))
                continue
            else:
                # Unknown vocabulary: keep whatever readable text it holds.
                self._flush(verbatim, heading)
                self._visit(node, verbatim=verbatim, heading=heading)
                continue
            if child == "br":
                pending.append(("br",))
            elif child == "img":
                alt = (node.get("alt") or "").strip()
                if alt:
                    pending.append(("alt", alt, node))
            elif child == "tr":
                # One line per row, so cells never run into the next row.
                if self.pending and self.pending[-1][0] != "gap":
                    self.pending.append(("gap", "\n"))
                self.pending.extend(self._row_segments(node))
            elif child in _HEADING_TAGS or child in _BLOCK_TAGS:
                self._flush(verbatim, heading)
                self._visit(node, verbatim=verbatim or child == "pre", heading=heading or child in _HEADING_TAGS)
            else:
                nested = _inline_segments(self.dom, node)
                if nested is None:  # an inline element wrapping a block
                    self._flush(verbatim, heading)
                    self._visit(node, verbatim=verbatim, heading=heading)
                else:
                    pending.extend(nested)

        self._flush(verbatim, heading)

    def _row_segments(self, row: Any) -> list[tuple]:
        segments: list[tuple] = []
        for cell in self.dom.children.get(id(row), []):
            if isinstance(cell, _TextNode) or _local(cell) not in {"td", "th"}:
                continue
            cell_segments = [s for s in _inline_segments(self.dom, cell, deep=True) or [] if s[0] == "text"]
            if not cell_segments:
                continue
            if segments:
                segments.append(("gap", " | "))
            segments.extend(cell_segments)
        return segments


def _inline_segments(dom: _Dom, element: Any, *, deep: bool = False) -> list[tuple] | None:
    """Inline content of an element; None when it wraps a block element."""

    segments: list[tuple] = []
    for node in dom.children.get(id(element), []):
        if isinstance(node, _TextNode):
            segments.append(("text", node))
            continue
        local, namespace = _local(node), _namespace(node)
        if namespace == XHTML_NS and local in _SKIP_TAGS or namespace in {SVG_NS, MATHML_NS}:
            continue
        if deep and namespace == XHTML_NS and local == "table":
            continue
        if namespace == XHTML_NS and (local in _BLOCK_TAGS or local in _HEADING_TAGS):
            if not deep:
                return None
            nested = _inline_segments(dom, node, deep=True)
            if nested is None:
                continue
            segments.extend(nested)
            continue
        if namespace != XHTML_NS:
            # Unknown vocabulary inline: keep its alternative text, if any.
            alt = (node.get("alttext") or "").strip()
            if alt:
                segments.append(("alt", alt, node))
            continue
        if local == "br":
            segments.append(("br",))
        elif local == "img":
            alt = (node.get("alt") or "").strip()
            if alt:
                segments.append(("alt", alt, node))
        else:
            nested = _inline_segments(dom, node, deep=deep)
            if nested is None:
                return None
            segments.extend(nested)
    return segments


def _namespace(element: Any) -> str:
    return etree.QName(element).namespace or "" if isinstance(element.tag, str) else ""
