"""doctor.sh: read-only capability checks and their exit semantics."""

from __future__ import annotations

import pytest

from app import doctor, podcast


def test_default_configuration_is_a_clean_fallback() -> None:
    info = doctor.snapshot()
    assert info["issues"] == []
    assert info["contextual"]["available"] is False
    assert info["rerank"]["available"] is False
    assert info["podcast"]["available"] is False
    assert info["fallbacks"]
    assert doctor.exit_code(info) == 0
    assert doctor.exit_code(info, strict=True) == 1
    text = doctor.render(info)
    assert "配置检查通过" in text
    assert "回退态" in text


def test_partial_configuration_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    monkeypatch.setenv("RERANK_BASE_URL", "https://rerank.test/v1")
    monkeypatch.setenv("TTS_MODEL", "tts-test")
    info = doctor.snapshot()
    joined = "\n".join(info["issues"])
    assert "上下文检索" in joined
    assert "重排配置不完整" in joined
    assert "双人播客" in joined
    assert doctor.exit_code(info) == 1


def test_default_cloud_url_without_key_is_not_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    info = doctor.snapshot()
    assert info["model_configured"] is False
    assert info["contextual"]["available"] is False
    assert any("上下文检索" in issue for issue in info["issues"])
    assert doctor.exit_code(info) == 1


def test_vision_model_without_endpoint_does_not_look_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_VISION_MODEL", "vision-model")
    info = doctor.snapshot()
    assert info["model_configured"] is False
    text = doctor.render(info)
    assert "视觉模型: 未配置（缺少模型端点）" in text
    assert "vision-model" not in text


def test_tts_side_values_without_model_are_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TTS_BASE_URL", "https://tts.test/v1")
    info = doctor.snapshot()
    assert info["issues"] == []
    assert any("TTS_MODEL" in warning for warning in info["warnings"])
    assert doctor.exit_code(info) == 0


@pytest.mark.skipif(not podcast.ffmpeg_available(), reason="ffmpeg is not installed")
def test_full_configuration_reports_all_capabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "super-secret-value")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://model.test/v1")
    monkeypatch.setenv("OPENAI_LIGHT_MODEL", "light-model")
    monkeypatch.setenv("OPENAI_VISION_MODEL", "vision-model")
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    monkeypatch.setenv("CONTEXTUAL_AUTO", "0")
    monkeypatch.setenv("RERANK_BASE_URL", "https://rerank.test/v1")
    monkeypatch.setenv("RERANK_MODEL", "rerank-test")
    monkeypatch.setenv("TTS_MODEL", "tts-test")
    monkeypatch.setenv("TTS_VOICE_A", "voice-a")
    monkeypatch.setenv("TTS_VOICE_B", "voice-b")

    info = doctor.snapshot()
    assert info["issues"] == []
    assert set(info["enabled"]) == {"上下文检索（仅手动）", "重排", "双人播客"}
    assert info["contextual"]["model"] == "light-model"
    assert info["contextual"]["auto"] is False
    assert info["vision_model"] == "vision-model"
    assert info["rerank"]["host"] == "rerank.test"
    assert doctor.exit_code(info, strict=True) == 0

    text = doctor.render(info)
    assert "super-secret-value" not in text
    assert "voice-a" in text and "voice-b" in text
    assert "视觉模型: vision-model" in text
    assert "自动触发: 关闭" in text
