"""Read-only backend capability check for ./doctor.sh.

This module only inspects the same configuration the API and Worker read; it
never calls a model, starts a server, or writes to the database. It is meant
to make silent fallbacks visible before a manual test run.
"""

from __future__ import annotations

import os
import shutil
import sys
import urllib.parse
from typing import Any

from . import ankiconnect, contextual, links, obsidian, paths, podcast, rerank, zotero, zotero_sync


def _host(value: str) -> str | None:
    """A URL's host without credentials or path."""

    if not value:
        return None
    parsed = urllib.parse.urlparse(value)
    if not parsed.hostname:
        return None
    return parsed.hostname + (f":{parsed.port}" if parsed.port else "")


def _flag(value: str | None) -> str:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def snapshot() -> dict[str, Any]:
    ctx_settings = contextual.settings()
    ctx = ctx_settings.describe()
    ctx_flag = os.getenv("CONTEXTUAL_RETRIEVAL", "").strip()
    ctx_model = ctx["model"]
    ctx_enabled = bool(ctx["available"])

    rr_base = os.getenv("RERANK_BASE_URL", "").strip()
    rr_model = os.getenv("RERANK_MODEL", "").strip()
    rr = rerank.describe()
    rr_enabled = bool(rr["available"])
    rr_host = _host(rr_base)

    pc = podcast.describe()
    tts_model = os.getenv("TTS_MODEL", "").strip()
    tts_base = os.getenv("TTS_BASE_URL", "").strip() or os.getenv("OPENAI_BASE_URL", "").strip()
    pc_enabled = bool(pc["available"])
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")

    enabled: list[str] = []
    fallbacks: list[str] = []
    issues: list[str] = []
    warnings: list[str] = []

    if ctx_enabled:
        enabled.append("上下文检索" if ctx["auto"] else "上下文检索（仅手动）")
    elif ctx_flag and _flag(ctx_flag):
        issues.append("上下文检索已开启但不可用：" + str(ctx["reason"] or "原因未知"))
    else:
        fallbacks.append("上下文检索（未开启）")

    if rr_enabled:
        enabled.append("重排")
    elif bool(rr_base) != bool(rr_model):
        issues.append("重排配置不完整：RERANK_BASE_URL 与 RERANK_MODEL 必须同时设置")
    else:
        fallbacks.append("重排（未配置）")

    if pc_enabled:
        enabled.append("双人播客")
    elif tts_model:
        issues.append("双人播客配置了 TTS_MODEL 但不可用：" + str(pc["reason"] or "原因未知"))
    else:
        fallbacks.append("双人播客（未配置 TTS_MODEL）")
        if os.getenv("TTS_BASE_URL", "").strip() or os.getenv("TTS_API_KEY", "").strip():
            warnings.append("检测到 TTS_BASE_URL / TTS_API_KEY，但 TTS_MODEL 为空，双人播客保持关闭")

    zot = zotero.describe()
    anki = ankiconnect.describe()
    # The doctor never creates a database: read the setting only if the app has run.
    auto = (
        zotero_sync.status()
        if paths.DB_PATH.is_file()
        else {"enabled": False, "known_count": 0, "auto_imported_count": 0, "errors": [], "last_error": None}
    )
    obs = obsidian.describe()
    if not zot["configured_valid"]:
        issues.append("Zotero 本地桥接配置无效：" + str(zot["reason"] or "原因未知"))
    if not anki["configured_valid"]:
        issues.append("AnkiConnect 配置无效：" + str(anki["reason"] or "原因未知"))
    if obs["configured"] and not obs["available"]:
        issues.append("Obsidian 隔离导出配置无效：" + str(obs["reason"] or "原因未知"))
    if os.getenv("READER_URL", "").strip() and links.reader_base_url() is None:
        issues.append("READER_URL 配置无效：仅允许本机回环地址（127.0.0.1 / localhost / [::1]，不含凭据与查询串）")

    if not ffmpeg or not ffprobe:
        warnings.append("缺少 ffmpeg 或 ffprobe：双人播客无法生成音频，其他功能不受影响。")

    env_path = paths.active_env_path()
    return {
        "root": str(paths.PROJECT_DIR),
        "data_dir": str(paths.DATA_DIR),
        "env_path": str(env_path),
        "env_exists": env_path.is_file(),
        "model_configured": podcast.model_configured(),
        "vision_model": os.getenv("OPENAI_VISION_MODEL", "").strip() or None,
        "python": sys.version.split()[0],
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "contextual": {
            "flag": ctx_flag,
            "enabled": bool(ctx["enabled"]),
            "available": ctx_enabled,
            "reason": ctx["reason"],
            "model": ctx_model,
            "max_doc_chars": ctx["max_doc_chars"],
            "max_chunks": ctx["max_chunks"],
            "auto": bool(ctx["auto"]),
        },
        "rerank": {
            "base_url": rr_base,
            "model": rr_model,
            "available": rr_enabled,
            "host": rr_host,
            "reason": rr["reason"],
        },
        "podcast": {
            "tts_model": tts_model,
            "tts_host": _host(tts_base),
            "available": pc_enabled,
            "reason": pc["reason"],
            "voices": pc["voices"],
            "pause_ms": pc["pause_ms"],
        },
        "integrations": {
            "zotero": zot,
            "zotero_auto_import": {
                "enabled": bool(auto["enabled"]),
                "known_count": int(auto["known_count"]),
                "auto_imported_count": int(auto["auto_imported_count"]),
                "error_count": len(auto["errors"]),
                "last_error": auto["last_error"],
            },
            "obsidian": obs,
            "anki": anki,
        },
        "enabled": enabled,
        "fallbacks": fallbacks,
        "issues": issues,
        "warnings": warnings,
    }


def render(info: dict[str, Any]) -> str:
    vision = (
        info["vision_model"] or "沿用请求/主模型"
        if info["model_configured"]
        else "未配置（缺少模型端点）"
    )
    lines = [
        "== 后台能力自检 ==",
        f"仓库: {info['root']}",
        f"数据目录: {info['data_dir']}",
        f".env: {info['env_path']}（{'存在' if info['env_exists'] else '不存在，使用进程环境与默认值'}）",
        f"后端模型配置: {'已设置' if info['model_configured'] else '未设置'}（不打印 Key）",
        f"视觉模型: {vision}",
        f"Python: {info['python']}",
        f"ffmpeg: {info['ffmpeg'] or '未找到'}",
        f"ffprobe: {info['ffprobe'] or '未找到'}",
        "",
    ]

    ctx = info["contextual"]
    lines.extend(
        [
            "[上下文检索]",
            f"开关: {'CONTEXTUAL_RETRIEVAL=' + ctx['flag'] if ctx['flag'] else 'CONTEXTUAL_RETRIEVAL 未设置'}",
            f"状态: {'已启用' if ctx['available'] else ('配置不一致' if ctx['enabled'] else '回退（未开启）')}",
        ]
    )
    if ctx["available"]:
        lines.append(f"模型: {ctx['model'] or '默认模型'}")
        lines.append(f"限制: 单文档约 {ctx['max_doc_chars']} 字符 / 最多 {ctx['max_chunks']} 个片段")
        lines.append("自动触发: " + ("开启（索引完成后入队）" if ctx["auto"] else "关闭（仅手动生成）"))
        lines.append("效果: 索引含背景摘要；回答提示词仍只使用原始片段。")
        lines.append("用量: GET /api/contextual/stats（prompt / cached tokens 与 cache_read_ratio）")
    else:
        lines.append(f"原因: {ctx['reason'] or '未配置'}")
        lines.append("影响: 只使用原始片段与标题检索，不产生后台模型调用。")
    lines.append("")

    rr = info["rerank"]
    lines.extend(
        [
            "[重排]",
            f"状态: {'已启用' if rr['available'] else '回退（未配置或配置不完整）'}",
        ]
    )
    if rr["available"]:
        lines.append(f"模型: {rr['model']}")
        lines.append(f"服务: {rr['host'] or '未知'}")
        lines.append("效果: 召回 Top-30，重排后取 Top-6；超时或报错自动回退原顺序。")
    else:
        if rr["base_url"] and not rr["model"]:
            reason = "RERANK_MODEL 为空（RERANK_BASE_URL 已设置）"
        elif rr["model"] and not rr["base_url"]:
            reason = "RERANK_BASE_URL 为空（RERANK_MODEL 已设置）"
        else:
            reason = str(rr["reason"] or "未配置")
        lines.append(f"原因: {reason}")
        lines.append("影响: 直接使用原召回顺序。")
    lines.append("")

    pc = info["podcast"]
    lines.extend(
        [
            "[双人播客]",
            f"状态: {'已启用' if pc['available'] else '不可用 / 回退'}",
        ]
    )
    if pc["available"]:
        lines.append(f"TTS 模型: {pc['tts_model']}")
        lines.append(f"TTS 服务: {pc['tts_host'] or '未知'}")
        lines.append(f"音色: A={pc['voices'][0]} / B={pc['voices'][1]}")
        lines.append(f"拼接: 44.1kHz 单声道，轮换间 {pc['pause_ms']}ms 静音，ffmpeg 响度归一化")
    else:
        if not pc["tts_model"]:
            reason = "未设置 TTS_MODEL（可选 TTS_BASE_URL / TTS_API_KEY，缺省沿用 OPENAI_*）"
        else:
            reason = str(pc["reason"] or "未配置")
        lines.append(f"原因: {reason}")
        lines.append("影响: 播客按钮会显示不可用，不会生成半成品。")
    lines.append("")

    integrations = info.get("integrations") or {}
    zot = integrations.get("zotero") or {}
    auto = integrations.get("zotero_auto_import") or {}
    obs = integrations.get("obsidian") or {}
    anki = integrations.get("anki") or {}
    if auto.get("enabled"):
        auto_line = (
            f"Zotero 自动导入: 已开启（基线 {auto.get('known_count', 0)} 个附件，"
            f"已自动导入 {auto.get('auto_imported_count', 0)} 篇，失败 {auto.get('error_count', 0)} 篇）"
        )
        if auto.get("last_error"):
            auto_line += f"；最近一次检查未连上：{auto['last_error']}"
    else:
        auto_line = "Zotero 自动导入: 未开启（只处理开启之后新存入的 PDF / EPUB）"
    lines.extend(
        [
            "[本地生态桥接（Phase 4，可选加法）]",
            f"Zotero 本地 API: {zot.get('api_base') or '未配置'}"
            + (f"（链接附件根目录: {zot['linked_base_dir']}）" if zot.get("linked_base_dir") else "（未设链接附件根目录，仅支持 storage 内附件）"),
            auto_line,
            (
                f"Obsidian 隔离导出: {obs.get('dir')}"
                if obs.get("available")
                else (
                    f"Obsidian 隔离导出: 配置无效（{obs.get('reason') or '原因未知'}）"
                    if obs.get("configured")
                    else "Obsidian 隔离导出: 未配置（可选）"
                )
            ),
            f"AnkiConnect: {anki.get('url') or '未配置'}（默认牌组: {anki.get('default_deck') or 'ReCite'}，"
            f"笔记类型: {anki.get('note_type') or 'ReCite'}，仅手动推送）",
            "",
        ]
    )

    lines.append("== 结论 ==")
    lines.append("已启用: " + ("、".join(info["enabled"]) if info["enabled"] else "无"))
    lines.append("回退态: " + ("、".join(info["fallbacks"]) if info["fallbacks"] else "无"))
    if info["warnings"]:
        lines.extend(f"警告: {warning}" for warning in info["warnings"])
    if info["issues"]:
        lines.extend(f"配置不一致: {issue}" for issue in info["issues"])
        lines.append("修复 backend/.env 后请重启 API 与 Worker。")
    else:
        lines.append("配置检查通过。")
    lines.append("提示: 前端「API 设置」不影响后台能力；进程环境优先于 .env。")
    return "\n".join(lines)


def exit_code(info: dict[str, Any], *, strict: bool = False) -> int:
    if info["issues"]:
        return 1
    if strict and info["fallbacks"]:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--help" in args or "-h" in args:
        print("用法: ./doctor.sh [--strict]")
        print("  --strict  任一后台能力处于回退态时返回非零（适合上线前检查）")
        return 0
    info = snapshot()
    print(render(info))
    return exit_code(info, strict="--strict" in args)


if __name__ == "__main__":
    raise SystemExit(main())
