"""Podcast script parsing, timeline, audio assembly and API."""

from __future__ import annotations

import io
import json
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import handlers, podcast, podcasts, store, worker
from app.jobs import Job, JobFailed

DOC_ID = "dddddddddddd"


def wav_bytes(seconds: float = 0.25) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(44100)
        target.writeframes(b"\x00\x00" * int(44100 * seconds))
    return buffer.getvalue()


def seed_document() -> None:
    chunks = [
        {
            "id": f"{DOC_ID}_p1_0",
            "page": 1,
            "idx": 0,
            "text": "候鸟迁徙依赖湿地停歇与能量补给。湿地水位变化会影响停歇时间。",
            "bboxes": [],
            "heading": "候鸟",
        },
        {
            "id": f"{DOC_ID}_p2_0",
            "page": 2,
            "idx": 0,
            "text": "观察鸟类需要保持安静，并与鸟巢保持距离。",
            "bboxes": [],
            "heading": "观察",
        },
    ]
    store.save_document(
        doc_id=DOC_ID,
        source_bytes=b"%PDF-1.4 seed",
        meta={"name": "播客资料.pdf", "pages": 2},
        chunks=chunks,
    )


def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("TTS_MODEL", "tts-test")
    monkeypatch.setenv("TTS_VOICE_A", "voice-a")
    monkeypatch.setenv("TTS_VOICE_B", "voice-b")


def fake_script(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    script = {
        "title": "候鸟迁徙小课",
        "turns": [
            {"speaker": "A", "text": "为什么候鸟每年都要沿着固定路线迁徙？"},
            {"speaker": "B", "text": "因为路线上的湿地能提供稳定的停歇和能量补给。"},
            {"speaker": "A", "text": "那湿地的水位变化会带来什么影响？"},
            {"speaker": "B", "text": "水位变化会改变停歇时间，也会影响它们寻找食物的效率。"},
        ],
    }
    monkeypatch.setattr(podcast, "write_script", lambda *args, **kwargs: script)
    return script


def fake_tts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def synthesize(settings, text, voice):
        calls.append(voice)
        return wav_bytes()

    monkeypatch.setattr(podcast, "synthesize_turn", synthesize)
    return calls


def run_podcast(podcast_id: str) -> None:
    job = Job(id="job-podcast", type="podcast", payload={"podcast_id": podcast_id}, attempts=1, max_attempts=1)
    reports: list[int] = []
    handlers.handle_podcast(job, lambda progress=None, state=None: reports.append(progress) if progress is not None else None)
    assert reports and reports[-1] == 100


def test_parse_script_accepts_json_fences_and_line_fallback() -> None:
    turns = [{"speaker": "A" if index % 2 == 0 else "B", "text": "候鸟迁徙与湿地补给。" * 20} for index in range(4)]
    raw = "前言\n```json\n" + json.dumps({"title": "播客", "turns": turns}, ensure_ascii=False) + "\n```\n后记"
    parsed = podcast.parse_script(raw)
    assert parsed["title"] == "播客" and len(parsed["turns"]) == 4

    lines = "\n".join(
        f"{'A' if index % 2 == 0 else 'B'}：{'候鸟迁徙与湿地补给。' * 20}" for index in range(4)
    )
    parsed_lines = podcast.parse_script(lines)
    assert len(parsed_lines["turns"]) == 4
    assert parsed_lines["turns"][0]["speaker"] == "A"


def test_parse_script_rejects_bad_json_and_short_scripts() -> None:
    with pytest.raises(podcast.ScriptError):
        podcast.parse_script("这不是脚本")
    with pytest.raises(podcast.ScriptError):
        podcast.validate_script({"turns": [{"speaker": "A", "text": "太短"}] * 4})
    with pytest.raises(podcast.ScriptError):
        podcast.validate_script({"turns": [{"speaker": "A", "text": "候鸟" * 500}] * 4})


def test_timeline_inserts_a_400ms_pause_between_turns() -> None:
    turns = [{"speaker": "A", "text": "一"}, {"speaker": "B", "text": "二"}, {"speaker": "A", "text": "三"}]
    timeline = podcast.timeline_for(turns, [250, 300, 200])
    assert timeline[0]["start_ms"] == 0 and timeline[0]["end_ms"] == 250
    assert timeline[1]["start_ms"] == 650
    assert timeline[2]["start_ms"] == 1350
    assert timeline[-1]["end_ms"] == 1550


def test_concat_wavs_uses_the_same_rate_and_pause(tmp_path: Path) -> None:
    paths = []
    for index in range(2):
        path = tmp_path / f"{index}.wav"
        path.write_bytes(wav_bytes(0.1))
        paths.append(path)
    target = tmp_path / "combined.wav"
    duration = podcast.concat_wavs(paths, target, pause_ms=400)
    assert duration == pytest.approx(600, abs=5)
    with wave.open(str(target), "rb") as combined:
        assert combined.getframerate() == 44100 and combined.getnchannels() == 1


def test_source_text_includes_each_document() -> None:
    text = podcast.source_text(
        [
            ("甲.pdf", [{"page": 1, "text": "甲文档内容", "heading": "一"}]),
            ("乙.pdf", [{"page": 2, "text": "乙文档内容", "heading": "二"}]),
        ]
    )
    assert "《甲.pdf》第 1 页" in text and "《乙.pdf》第 2 页" in text
    assert "甲文档内容" in text and "乙文档内容" in text


def test_describe_explains_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    description = podcast.describe()
    assert description["available"] is False
    assert "OPENAI_" in str(description["reason"])

    configure(monkeypatch)
    description = podcast.describe()
    assert description["tts_model"] == "tts-test"
    if podcast.ffmpeg_available():
        assert description["available"] is True


@pytest.mark.skipif(not podcast.ffmpeg_available(), reason="ffmpeg is not installed")
def test_generate_builds_audio_and_timeline(monkeypatch: pytest.MonkeyPatch) -> None:
    seed_document()
    configure(monkeypatch)
    fake_script(monkeypatch)
    voices = fake_tts(monkeypatch)

    record = podcasts.create_podcast([DOC_ID], title=None, focus="迁徙")
    run_podcast(record["id"])

    generated = podcasts.load_podcast(record["id"])
    assert generated["status"] == "ready" and generated["audio_available"] is True
    assert generated["title"] == "候鸟迁徙小课"
    assert len(generated["timeline"]) == 4
    assert generated["duration_ms"] >= 4 * 250 + 3 * 400 - 20
    assert voices == ["voice-a", "voice-b", "voice-a", "voice-b"]
    assert podcasts.audio_file(record["id"]).stat().st_size > 0


@pytest.mark.skipif(not podcast.ffmpeg_available(), reason="ffmpeg is not installed")
def test_podcast_api_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    seed_document()
    configure(monkeypatch)
    fake_script(monkeypatch)
    fake_tts(monkeypatch)

    with TestClient(main_module.app) as client:
        created = client.post("/api/podcasts", json={"doc_ids": [DOC_ID], "focus": "迁徙"})
        assert created.status_code == 202
        podcast_id = created.json()["podcast"]["id"]
        worker.main(["--drain"])

        listed = client.get("/api/podcasts").json()["podcasts"]
        assert listed[0]["id"] == podcast_id and listed[0]["status"] == "ready"
        detail = client.get(f"/api/podcasts/{podcast_id}").json()["podcast"]
        assert detail["script"]["title"] == "候鸟迁徙小课" and detail["timeline"]
        audio = client.get(f"/api/podcasts/{podcast_id}/audio")
        assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"
        assert len(audio.content) > 0
        assert client.delete(f"/api/podcasts/{podcast_id}").status_code == 204
        assert client.get(f"/api/podcasts/{podcast_id}").status_code == 404
        assert client.get("/api/podcasts").json()["podcasts"] == []


def test_podcast_without_configuration_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    seed_document()
    with TestClient(main_module.app) as client:
        response = client.post("/api/podcasts", json={"doc_ids": [DOC_ID]})
    assert response.status_code == 409
    assert "OPENAI_" in response.json()["detail"]


def test_handler_marks_a_failed_podcast(monkeypatch: pytest.MonkeyPatch) -> None:
    seed_document()
    configure(monkeypatch)

    def broken(*args, **kwargs):
        raise podcast.ScriptError("模型脚本坏了")

    monkeypatch.setattr(podcast, "write_script", broken)
    record = podcasts.create_podcast([DOC_ID])
    job = Job(id="job-podcast", type="podcast", payload={"podcast_id": record["id"]}, attempts=1, max_attempts=1)
    with pytest.raises(JobFailed):
        handlers.handle_podcast(job, lambda **_: None)
    failed = podcasts.load_podcast(record["id"])
    assert failed["status"] == "failed" and "模型脚本坏了" in str(failed["error"])
