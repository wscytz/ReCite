"""Anchored AI margin notes: layered hints, context expansion, and cross-source verification.

Designed specifically for reading dense or AI-authored Markdown notes alongside
reference textbooks:

* ``hint``   — progressive partial explanations (Layer 1 hints without spoiling
               full solutions/code; Layers 2–3 unlock on demand + a self-check question).
* ``expand`` — layered unpacking that separates what the note claims from added
               background, plus explicit caveats for compressed shortcuts.
* ``verify`` — verification-focused critique that cross-checks against other
               selected library documents (producing clickable ``[c1]`` citations)
               and flags typos, misattributions, or exam-only heuristics instead
               of rationalizing mistakes.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from . import llm, retrieval, store

ExplainMode = Literal["hint", "expand", "verify"]
VERDICTS = frozenset({"supported", "partial", "caution", "conflict", "unverified"})

_FENCE_RE = re.compile(r"^```(?:json)?\s*\n([\s\S]*?)\n```\s*$")

_BASE_RULES = (
    "你是 ReCite 的伴读解释助手。用户正在精读一份本地资料（很可能是 AI 整理的高密度速通表、题单或笔记）。\n"
    "严格要求：\n"
    "1. 只输出一个合法 JSON 对象，不要输出任何额外说明或 Markdown 代码围栏。\n"
    "2. 全程使用简洁清晰的中文；需要公式时使用标准 LaTeX（$...$）。\n"
    "3. 绝不顺着原稿里的错别字、张冠李戴或过度简化去圆谎；看到可疑点必须如实提醒。\n"
    "4. 如果提供了 <reference_sources> 里的参考片段，引用时在正文使用 [c1]、[c2] 这类角标，不要编造不存在的编号。\n"
)

_MODE_INSTRUCTIONS: dict[ExplainMode, str] = {
    "hint": (
        "当前模式：渐进提示（hint）。帮助读者自己想通，而不是一上来剧透完整答案或贴完整代码。\n"
        "返回严格 JSON：\n"
        '{"summary": "一句话点出这段/这道题考查的核心主题",\n'
        ' "layers": [\n'
        '   {"title": "第 1 层 · 切入提示", "body": "只给解题方向、关键数据结构/观察点或记忆抓手，严禁直接给出最终答案或完整代码"},\n'
        '   {"title": "第 2 层 · 关键推导与边界", "body": "拆解核心转换、状态/公式、复杂度或最容易踩的坑"},\n'
        '   {"title": "第 3 层 · 完整参考思路", "body": "给出完整清晰的结论、步骤或核心伪代码/要点"}\n'
        " ],\n"
        ' "caveats": ["可选：原题或原笔记中需留意的边界或前提"],\n'
        ' "check_question": "一个检验读者是否真懂的一句话自测小问"}\n'
    ),
    "expand": (
        "当前模式：展开补全（expand）。把原笔记高度浓缩的一句话、表格行或概念拆开讲透。\n"
        "返回严格 JSON：\n"
        '{"summary": "先忠实复述原文这句话/这段到底在主张什么（不脑补）",\n'
        ' "layers": [\n'
        '   {"title": "第 1 层 · 来龙去脉与原理", "body": "补齐被压缩掉的因果、背景、例子或逻辑链"},\n'
        '   {"title": "第 2 层 · 易混对比与记忆钩子", "body": "与相近概念/人物/题型做对比，给出不易混淆的记法"}\n'
        " ],\n"
        ' "caveats": ["被压缩掉的前提条件、简化局限，或疑似错字/应试口诀提醒（若无则空数组）"],\n'
        ' "check_question": "一个 10 秒可口答的自检问题"}\n'
    ),
    "verify": (
        "当前模式：对照核查（verify）。你扮演审稿人/核查员，帮用户检验这段内容（尤其是 AI 整理稿）是否靠谱。\n"
        "必须明确区分：哪些有依据、哪些存在错别字/张冠李戴/过度简化/仅限某题库的应试技巧、哪些缺少外部原书证据无法确认。\n"
        "verdict 只能取这五个值之一：\n"
        '- "supported"：有可靠依据或常识明确支持，未发现硬伤\n'
        '- "partial"：主体对，但存在局部简化、缺前提或轻微错字\n'
        '- "caution"：属于应试捷径/经验口诀或边界很窄，不可当普遍定论\n'
        '- "conflict"：与参考原书或确定事实存在明确矛盾/错误\n'
        '- "unverified"：当前没有足够外部资料可核验（例如特定题库题号或私拟规则）\n'
        "返回严格 JSON：\n"
        '{"verdict": "supported|partial|caution|conflict|unverified",\n'
        ' "summary": "一句话给出核查结论",\n'
        ' "layers": [\n'
        '   {"title": "核查依据与判断", "body": "逐条核对原文主张；若有 <reference_sources> 必须用 [c1] 等角标对照原书"},\n'
        '   {"title": "修订与使用建议", "body": "指出怎么改更准确，或背诵/做题时如何避免被误导"}\n'
        " ],\n"
        ' "caveats": ["具体的疑点、错别字、张冠李戴或需人工复核的条目"],\n'
        ' "check_question": null}\n'
    ),
}


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    match = _FENCE_RE.match(text)
    if match:
        return match.group(1).strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if len(lines) >= 3 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return text


def _extract_first_json_object(raw: str) -> dict[str, Any] | None:
    cleaned = _strip_json_fences(raw)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = cleaned[start : idx + 1]
                try:
                    parsed = json.loads(candidate)
                    if isinstance(parsed, dict):
                        return parsed
                except ValueError:
                    return None
    return None


def parse_explain_payload(raw: str, mode: ExplainMode) -> dict[str, Any]:
    """Normalize LLM output into the fixed layered margin-note contract."""

    parsed = _extract_first_json_object(raw)
    if parsed is None:
        fallback = raw.strip() or "模型未返回可解析内容。"
        return {
            "mode": mode,
            "verdict": "unverified" if mode == "verify" else None,
            "summary": fallback.splitlines()[0][:160],
            "layers": [{"title": "解释内容", "body": fallback}],
            "caveats": [],
            "check_question": None,
        }

    summary = str(parsed.get("summary") or "").strip()
    raw_layers = parsed.get("layers")
    layers: list[dict[str, str]] = []
    if isinstance(raw_layers, list):
        for idx, item in enumerate(raw_layers[:5], start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or f"第 {idx} 层").strip()[:80]
            body = str(item.get("body") or "").strip()
            if body:
                layers.append({"title": title, "body": body})
    if not layers:
        fallback_body = summary or raw.strip() or "模型未返回展开内容。"
        layers = [{"title": "解释内容", "body": fallback_body}]

    raw_caveats = parsed.get("caveats")
    caveats: list[str] = []
    if isinstance(raw_caveats, list):
        for entry in raw_caveats[:8]:
            text = str(entry or "").strip()
            if text:
                caveats.append(text[:300])

    check_raw = parsed.get("check_question")
    check_question = str(check_raw).strip()[:300] if isinstance(check_raw, str) and check_raw.strip() else None

    verdict: str | None = None
    if mode == "verify":
        candidate = str(parsed.get("verdict") or "").strip().lower()
        verdict = candidate if candidate in VERDICTS else "unverified"

    return {
        "mode": mode,
        "verdict": verdict,
        "summary": summary or layers[0]["body"].splitlines()[0][:160],
        "layers": layers,
        "caveats": caveats,
        "check_question": check_question,
    }


def build_explain_messages(
    *,
    mode: ExplainMode,
    doc_name: str,
    doc_format: str,
    heading: str,
    quote: str,
    section_text: str,
    user_note: str,
    citations: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    system = _BASE_RULES + "\n" + _MODE_INSTRUCTIONS[mode]

    parts = [
        f"当前资料：《{doc_name}》（格式：{doc_format}）",
    ]
    if heading:
        parts.append(f"所在小节：{heading}")
    parts.append(f"<target_passage>\n{quote.strip()}\n</target_passage>")
    if section_text.strip() and section_text.strip() != quote.strip():
        parts.append(f"<section_context>\n{section_text.strip()[:4500]}\n</section_context>")
    if user_note.strip():
        parts.append(f"<reader_note>\n{user_note.strip()}\n</reader_note>")

    if citations:
        source_blocks = []
        for key, chunk in citations.items():
            loc = f"第 {chunk['page']} 节" if chunk.get("doc_format") == "md" else f"第 {chunk['page']} 页"
            head = f" · {chunk['heading']}" if chunk.get("heading") else ""
            source_blocks.append(f"[{key}] 《{chunk['doc_name']}》{loc}{head}\n{chunk['text']}")
        parts.append(
            "<reference_sources>\n"
            + "\n\n".join(source_blocks)
            + "\n</reference_sources>\n"
            + "请对照上述来自资料库其他文档的参考片段进行核查与补充，引用时标明 [c1] 等角标。"
        )
    elif mode == "verify":
        parts.append(
            "注意：资料库中未提供其他可对照的原书片段。请基于通用知识仔细排查错别字、时间/人物/概念错配、逻辑漏洞与过度简化，对特定题库内部约定请诚实标注为待核查。"
        )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


async def generate_margin_note(
    *,
    config: llm.LlmConfig,
    document: dict[str, Any],
    mode: ExplainMode,
    quote: str,
    section_text: str = "",
    heading: str = "",
    user_note: str = "",
    compare_doc_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a structured, layered AI margin note anchored to one passage."""

    # Cross-source evidence: search *other* ready documents in the library so
    # an AI-written note is verified against textbooks/papers rather than itself.
    other_ids: list[str] = []
    if compare_doc_ids:
        ready_docs = {d["id"]: d for d in store.list_documents(ready_only=True)}
        for candidate in dict.fromkeys(compare_doc_ids):
            if candidate != document["id"] and candidate in ready_docs:
                other_ids.append(candidate)

    citations: dict[str, dict[str, Any]] = {}
    compared_docs: list[str] = []
    if other_ids and mode in {"verify", "expand"}:
        query = (f"{heading} {quote}" if heading else quote).strip()[:300]
        try:
            chunks = await retrieval.retrieve_top_chunks(other_ids, query, top_k=4, require_match=True)
        except Exception:
            chunks = []
        for idx, chunk in enumerate(chunks, start=1):
            citations[f"c{idx}"] = chunk
        compared_docs = sorted({str(chunk["doc_name"]) for chunk in chunks})

    messages = build_explain_messages(
        mode=mode,
        doc_name=str(document["name"]),
        doc_format=str(document["format"]),
        heading=heading,
        quote=quote,
        section_text=section_text,
        user_note=user_note,
        citations=citations,
    )
    raw = await llm.complete(config, messages, max_tokens=2_000)
    result = parse_explain_payload(raw, mode)
    result["citations"] = citations
    result["compared_docs"] = compared_docs
    return result
