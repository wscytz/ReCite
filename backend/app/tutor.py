"""Socratic tutor state machine.

The teaching method lives in code, not in a prompt: phases, attempt counting
and the "no answer yet" lock are server state. The model supplies prose plus
one machine-readable verdict line, which the stream layer strips before the
text reaches the browser.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from . import db

PHASES = ("diagnostic", "scaffolding", "retrieval_check", "consolidation", "complete")
MAX_LOCKED_ATTEMPTS = 2
MAX_TOPIC_CHARS = 500
MAX_PROBE_CHARS = 600
MAX_MISCONCEPTION_CHARS = 300
MAX_HISTORY_MESSAGES = 12
MAX_HISTORY_CHARS = 4000

CONTROL_RE = re.compile(
    r"^<<TUTOR\s+verdict=(correct|partial|wrong)(?:\s+misconception=(.*?))?>>",
    re.DOTALL,
)


class SessionNotFound(LookupError):
    """No tutor session with that id."""


@dataclass(slots=True)
class TutorSession:
    id: str
    doc_ids: list[str]
    state: str
    attempt_count: int
    turns: int
    topic: str
    probe: str
    misconception: str | None
    created_at: str
    updated_at: str


def _row_to_session(row: sqlite3.Row) -> TutorSession:
    return TutorSession(
        id=row["id"],
        doc_ids=json.loads(row["doc_ids_json"] or "[]"),
        state=row["state"],
        attempt_count=int(row["attempt_count"]),
        turns=int(row["turns"]),
        topic=row["topic"],
        probe=row["probe"],
        misconception=row["misconception"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_session(doc_ids: list[str], topic: str) -> TutorSession:
    now = db.utcnow()
    session = TutorSession(
        id=f"tut_{uuid4().hex}",
        doc_ids=list(dict.fromkeys(doc_ids)),
        state="diagnostic",
        attempt_count=0,
        turns=0,
        topic=topic.strip()[:MAX_TOPIC_CHARS],
        probe="",
        misconception=None,
        created_at=now,
        updated_at=now,
    )
    with db.connect() as connection:
        connection.execute(
            """
            INSERT INTO tutor_sessions
                (id, doc_ids_json, state, attempt_count, turns, topic, probe,
                 misconception, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session.id,
                json.dumps(session.doc_ids, ensure_ascii=False),
                session.state,
                session.attempt_count,
                session.turns,
                session.topic,
                session.probe,
                session.misconception,
                session.created_at,
                session.updated_at,
            ),
        )
    return session


def load_session(session_id: str) -> TutorSession:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT * FROM tutor_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        raise SessionNotFound(session_id)
    return _row_to_session(row)


def save_session(session: TutorSession) -> TutorSession:
    session.updated_at = db.utcnow()
    with db.connect() as connection:
        connection.execute(
            """
            UPDATE tutor_sessions
               SET state = ?, attempt_count = ?, turns = ?, topic = ?,
                   probe = ?, misconception = ?, updated_at = ?
             WHERE id = ?
            """,
            (
                session.state,
                session.attempt_count,
                session.turns,
                session.topic,
                session.probe,
                session.misconception,
                session.updated_at,
                session.id,
            ),
        )
    return session


def payload(session: TutorSession, verdict: str | None = None) -> dict[str, Any]:
    return {
        "session_id": session.id,
        "state": session.state,
        "attempt_count": session.attempt_count,
        "turns": session.turns,
        "topic": session.topic,
        "verdict": verdict,
        "misconception": session.misconception,
    }


def begin_turn(
    session: TutorSession,
    *,
    question: str,
    force_reveal: bool,
) -> tuple[TutorSession, str, str]:
    """Advance the counter before generation; return (session, kind, phase_before).

    ``kind`` is one of probe / answer / reveal / followup. The phase returned
    is the state the user's message was answering, which decides the verdict
    transition later in :func:`apply_verdict`.
    """

    phase_before = session.state
    if force_reveal:
        session.state = "consolidation"
        session.turns += 1
        return save_session(session), "reveal", phase_before

    if session.state == "complete":
        session.state = "diagnostic"
        session.attempt_count = 0
        session.topic = question.strip()[:MAX_TOPIC_CHARS]
        session.probe = ""
        session.misconception = None
        session.turns = 1
        return save_session(session), "probe", "diagnostic"

    if session.turns == 0 and session.state == "diagnostic":
        if not session.topic:
            session.topic = question.strip()[:MAX_TOPIC_CHARS]
        session.turns = 1
        return save_session(session), "probe", phase_before

    session.turns += 1
    if session.state in {"diagnostic", "scaffolding", "retrieval_check"}:
        session.attempt_count += 1
        return save_session(session), "answer", phase_before

    # consolidation: a follow-up after the explanation; no verdict needed.
    return save_session(session), "followup", phase_before


def apply_verdict(
    session: TutorSession,
    phase_before: str,
    verdict: str | None,
    misconception: str | None,
) -> TutorSession:
    """Apply the model's verdict. None means "not judged"; stay put."""

    if phase_before == "diagnostic":
        # The baseline probe has been answered; whatever the verdict, the
        # session moves on to scaffolding rather than staying in diagnosis.
        session.state = "scaffolding"

    if verdict == "correct":
        if phase_before in {"diagnostic", "scaffolding"}:
            session.state = "retrieval_check"
            session.attempt_count = 0
        elif phase_before == "retrieval_check":
            session.state = "complete"
    elif verdict in {"partial", "wrong"}:
        if phase_before in {"diagnostic", "scaffolding", "retrieval_check"}:
            session.state = "scaffolding"
        if misconception:
            session.misconception = misconception.strip()[:MAX_MISCONCEPTION_CHARS]
    elif verdict is None:
        # No control line. Keep the phase, except that answering the
        # diagnostic probe still counts as leaving diagnosis.
        pass

    return save_session(session)


def finish_turn(session: TutorSession, answer: str) -> TutorSession:
    """Record the assistant's question as the current probe when relevant."""

    if session.state in {"diagnostic", "retrieval_check"} and answer.strip():
        session.probe = answer.strip()[:MAX_PROBE_CHARS]
    return save_session(session)


def tutor_addendum(phase: str, attempt_count: int, kind: str) -> str:
    """The soft half of the teaching prompt; the hard lock is code."""

    shared = (
        "你现在的身份是苏格拉底式学习导师，不是答案机器。"
        "继续遵守资料引用规则：来自资料的结论必须带 [cN] 角标。"
        "用简洁、克制的中文，一次只推进一小步。"
    )

    if kind == "probe":
        return shared + (
            "\n\n本轮是诊断定级：用户刚提出一个知识点。不要回答这个问题，也不要透露结论。"
            "基于最相关的资料片段，提出 1 个轻量探测题（选择、填空或一句话即可），"
            "用来判断用户是零基础、模糊印象、概念混淆还是已掌握。"
            "只输出题目和一句作答说明，控制在 100 字以内，不要输出控制行。"
        )

    if kind == "reveal":
        return shared + (
            "\n\n用户已主动点击“查看解析”。请给出完整、准确的解释："
            "先用一句话指出可能的误区，再给出正确结论与依据 [cN]，"
            "最后给一个 20 字以内的记忆锚点。不要再出题，不要输出控制行。"
        )

    if phase in {"consolidation", "complete"}:
        return shared + (
            "\n\n当前处于讲解/收束阶段。直接回答用户的追问，"
            "可以补充边界条件，但不要重新出长题，不要输出控制行。"
        )

    control = (
        "\n\n回复的第一行必须是且只能是一行机器可读的控制行：\n"
        "<<TUTOR verdict=correct|partial|wrong misconception=用一句话概括用户的误区>>\n"
        "verdict 必须根据用户刚才的回答判定；没有明显误区时 misconception 留空但保留等号。"
        "控制行之后另起一行再写正文。浏览器不会看到这一行。"
    )

    if phase == "retrieval_check":
        return shared + (
            "\n\n本轮是迁移检验：用户在回答上一道边界条件题。"
            "若判定为 correct，用两句话确认其理解并说明关键理由；"
            "若为 partial 或 wrong，只指出漏洞并给一个更小的提示，禁止公布最终答案。"
            + control
        )

    if attempt_count < MAX_LOCKED_ATTEMPTS:
        return shared + (
            f"\n\n用户已作答，当前是第 {attempt_count} 次尝试，仍处于脚手架阶段。"
            "禁止给出最终答案、完整公式或直接结论；"
            "只针对用户回答中的具体漏洞提供直觉类比，或拆出一个更小的子问题。"
            "回复不超过 120 字。" + control
        )

    return shared + (
        f"\n\n用户已尝试 {attempt_count} 次，可以给出关键的一步或最小必要提示，"
        "再请用户自己补完；仍不要直接抄出完整答案。" + control
    )


def build_tutor_messages(
    base_messages: list[dict[str, Any]],
    session: TutorSession,
    kind: str,
    history: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Insert prior turns between the system prompt and the current question."""

    if len(base_messages) < 2:
        return base_messages
    system = dict(base_messages[0])
    system["content"] = (
        str(system.get("content", ""))
        + "\n\n"
        + tutor_addendum(session.state, session.attempt_count, kind)
    )
    prior: list[dict[str, Any]] = []
    for item in history[-MAX_HISTORY_MESSAGES:]:
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        prior.append({"role": role, "content": content[:MAX_HISTORY_CHARS]})
    return [system, *prior, *base_messages[1:]]


def parse_control(line: str) -> tuple[str | None, str | None]:
    match = CONTROL_RE.match(line.strip())
    if not match:
        return None, None
    verdict = match.group(1)
    misconception = (match.group(2) or "").strip() or None
    return verdict, misconception


class ControlLine:
    """Strip the leading ``<<TUTOR ...>>`` line while the text is streaming.

    The model is asked to put the verdict on the first line. We buffer only
    until that line is decided, so no visible text is held back beyond the
    first line.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self.done = False
        self.verdict: str | None = None
        self.misconception: str | None = None

    def feed(self, text: str) -> str:
        if self.done:
            return text
        self._buffer += text
        buffer = self._buffer
        if not buffer:
            return ""
        if not (buffer.startswith("<<TUTOR") or "<<TUTOR".startswith(buffer[:7])):
            self.done = True
            self._buffer = ""
            return buffer
        if buffer.startswith("<<TUTOR") and ">>" in buffer:
            end = buffer.index(">>") + 2
            head, rest = buffer[:end], buffer[end:]
            self.done = True
            self.verdict, self.misconception = parse_control(head)
            self._buffer = ""
            return rest.lstrip("\r\n")
        # A prefix that never becomes the marker (e.g. "<div") is ordinary
        # text. Once it really starts with <<TUTOR, keep waiting past a stray
        # newline so the line cannot leak, but never buffer without bound.
        if "\n" in buffer and not buffer.startswith("<<TUTOR"):
            self.done = True
            self._buffer = ""
            return buffer
        if len(buffer) > 600:
            self.done = True
            self._buffer = ""
            return buffer
        return ""

    def flush(self) -> str:
        if self.done:
            return ""
        self.done = True
        rest, self._buffer = self._buffer, ""
        return rest
