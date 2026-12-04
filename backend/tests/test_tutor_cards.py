"""Tutor FSM, control-line stripping, and append-only FSRS review logs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import cards, db, tutor

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def test_diagnostic_to_complete_and_new_topic() -> None:
    session = tutor.create_session(["doc1"], "欧姆定律")
    session, kind, phase = tutor.begin_turn(
        session, question="欧姆定律", force_reveal=False
    )
    assert (kind, phase, session.state, session.attempt_count) == (
        "probe",
        "diagnostic",
        "diagnostic",
        0,
    )
    session = tutor.finish_turn(session, "电压、电流和电阻之间是什么关系？")
    assert session.probe == "电压、电流和电阻之间是什么关系？"

    # First answer to the diagnostic probe: baseline collected, still locked.
    session, kind, phase = tutor.begin_turn(
        session, question="不太清楚", force_reveal=False
    )
    assert (kind, phase, session.attempt_count) == ("answer", "diagnostic", 1)
    session = tutor.apply_verdict(session, phase, "wrong", "把电流方向弄反")
    assert session.state == "scaffolding"
    assert session.misconception == "把电流方向弄反"

    # Second attempt: correct moves to transfer check and resets the counter.
    session, kind, phase = tutor.begin_turn(
        session, question="电流等于电压除以电阻", force_reveal=False
    )
    assert phase == "scaffolding" and session.attempt_count == 2
    session = tutor.apply_verdict(session, phase, "correct", None)
    assert session.state == "retrieval_check" and session.attempt_count == 0

    session = tutor.finish_turn(session, "如果电阻翻倍，电流怎么变？")
    assert session.probe == "如果电阻翻倍，电流怎么变？"

    session, kind, phase = tutor.begin_turn(
        session, question="电流减半", force_reveal=False
    )
    assert phase == "retrieval_check" and session.attempt_count == 1
    session = tutor.apply_verdict(session, phase, "correct", None)
    assert session.state == "complete"

    # A new question after mastery starts a fresh diagnostic round.
    session, kind, phase = tutor.begin_turn(
        session, question="电功率怎么计算？", force_reveal=False
    )
    assert (kind, phase, session.turns) == ("probe", "diagnostic", 1)
    assert session.topic == "电功率怎么计算？"


def test_wrong_transfer_check_returns_to_scaffolding() -> None:
    session = tutor.create_session(["doc1"], "梯度下降")
    session, _, _ = tutor.begin_turn(session, question="梯度下降", force_reveal=False)
    session = tutor.finish_turn(session, "学习率太大会怎样？")
    session, _, _ = tutor.begin_turn(session, question="不知道", force_reveal=False)
    session = tutor.apply_verdict(session, "diagnostic", "correct", None)
    assert session.state == "retrieval_check"

    session, _, phase = tutor.begin_turn(
        session, question="会收敛更慢", force_reveal=False
    )
    session = tutor.apply_verdict(session, phase, "wrong", "把震荡和变慢混为一谈")
    assert session.state == "scaffolding"
    assert session.misconception == "把震荡和变慢混为一谈"


def test_missing_verdict_keeps_state_but_leaves_diagnostic() -> None:
    session = tutor.create_session(["doc1"], "熵")
    session, _, _ = tutor.begin_turn(session, question="熵", force_reveal=False)
    session = tutor.finish_turn(session, "熵增意味着什么？")
    session, _, phase = tutor.begin_turn(
        session, question="不确定", force_reveal=False
    )
    session = tutor.apply_verdict(session, phase, None, None)
    assert session.state == "scaffolding"
    assert session.attempt_count == 1


def test_reveal_forces_consolidation() -> None:
    session = tutor.create_session(["doc1"], "傅里叶变换")
    session, _, _ = tutor.begin_turn(session, question="傅里叶变换", force_reveal=False)
    session, kind, _ = tutor.begin_turn(session, question="", force_reveal=True)
    assert kind == "reveal" and session.state == "consolidation"


def test_control_line_is_stripped_across_chunks() -> None:
    parser = tutor.ControlLine()
    assert parser.feed("<<TUTOR verdict=wrong miscon") == ""
    visible = parser.feed("ception=把电压当电流>>\n\n先看这个类比：")
    assert parser.done
    assert parser.verdict == "wrong"
    assert parser.misconception == "把电压当电流"
    assert visible == "先看这个类比："
    assert parser.feed("继续") == "继续"


def test_control_line_survives_a_wrapped_line() -> None:
    parser = tutor.ControlLine()
    assert parser.feed("<<TUTOR verdict=wrong\n") == ""
    assert parser.feed("misconception=混淆概念>>\n正文") == "正文"
    assert parser.done
    assert parser.verdict == "wrong" and parser.misconception == "混淆概念"


def test_plain_text_bypasses_control_parsing() -> None:
    parser = tutor.ControlLine()
    assert parser.feed("根据资料，") == "根据资料，"
    assert parser.done and parser.verdict is None

    other = tutor.ControlLine()
    assert other.feed("<<div") == "<<div"
    assert other.done and other.verdict is None


def test_flush_returns_undecided_prefix() -> None:
    parser = tutor.ControlLine()
    assert parser.feed("<") == ""
    assert parser.flush() == "<"


def test_review_then_undo_replays_from_log() -> None:
    card = cards.create_card(front="欧姆定律", back="I = U / R")
    assert card["status"] == "pending" and card["fsrs"] is None
    card = cards.update_card(card["id"], status="active")
    assert card["fsrs"]["reps"] == 0

    reviewed = cards.review_card(card["id"], 3, now=NOW)
    assert reviewed["fsrs"]["reps"] == 1
    assert reviewed["fsrs"]["due"] is not None

    undone = cards.undo_review(card["id"], now=NOW + timedelta(minutes=1))
    assert undone["fsrs"]["reps"] == 0

    # Re-review after undo appends a third row; nothing was edited or deleted.
    reviewed_again = cards.review_card(card["id"], 4, now=NOW + timedelta(minutes=2))
    assert reviewed_again["fsrs"]["reps"] == 1
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT op, target_seq, rating FROM reviews ORDER BY seq"
        ).fetchall()
    assert [(row["op"], row["rating"]) for row in rows] == [
        ("review", 3),
        ("undo", None),
        ("review", 4),
    ]
    assert rows[1]["target_seq"] == 1


def test_undo_without_review_is_rejected() -> None:
    card = cards.create_card(front="Q", back="A", status="active")
    with pytest.raises(cards.CardStateError):
        cards.undo_review(card["id"], now=NOW)


def test_exam_date_tightens_retention_and_caps_interval() -> None:
    # The exam date must be derived from the fixed clock: scheduler_for counts
    # the remaining days from that instant, so date.today() would drift.
    exam = (NOW.astimezone().date() + timedelta(days=10)).isoformat()
    deck = cards.update_deck(cards.DEFAULT_DECK_ID, exam_date=exam)
    scheduler = cards.scheduler_for(deck, NOW)
    assert scheduler.desired_retention == 0.9
    assert scheduler.maximum_interval == 5

    cards.update_deck(cards.DEFAULT_DECK_ID, clear_exam_date=True)
    scheduler = cards.scheduler_for(cards.load_deck(), NOW)
    assert scheduler.desired_retention == 0.85
    assert scheduler.maximum_interval == 36_500


def test_only_pending_cards_can_be_deleted() -> None:
    pending = cards.create_card(front="待审", back="A")
    cards.delete_card(pending["id"])

    active = cards.create_card(front="已启用", back="A", status="active")
    with pytest.raises(cards.CardStateError):
        cards.delete_card(active["id"])


def test_create_move_and_delete_decks() -> None:
    deck = cards.create_deck("期末考试")
    assert deck.name == "期末考试"

    card = cards.create_card(
        front="Q", back="A", status="active", deck_id=deck.id
    )
    assert card["deck_id"] == deck.id
    assert cards.review_queue(deck_id=deck.id, now=NOW)

    with pytest.raises(cards.CardStateError):
        cards.delete_deck(deck.id)

    moved = cards.update_card(card["id"], deck_id=cards.DEFAULT_DECK_ID)
    assert moved["deck_id"] == cards.DEFAULT_DECK_ID
    cards.delete_deck(deck.id)
    with pytest.raises(cards.DeckNotFound):
        cards.load_deck(deck.id)

    with pytest.raises(cards.CardStateError):
        cards.delete_deck(cards.DEFAULT_DECK_ID)


def test_summary_counts_due_and_pending() -> None:
    cards.create_card(front="待审", back="A")
    cards.create_card(front="已启用", back="B", status="active")

    summary = cards.summary(NOW)
    assert summary["pending_cards"] == 1
    assert summary["active_cards"] == 1
    assert summary["due_cards"] == 1
    deck = summary["decks"][0]
    assert deck["id"] == cards.DEFAULT_DECK_ID
    assert deck["readiness"] is not None


def test_stats_count_activity_and_effective_retention() -> None:
    card = cards.create_card(front="Q", back="A", status="active")
    cards.review_card(card["id"], 4, now=NOW)

    result = cards.stats(now=NOW)
    assert result["reviews_in_window"] == 1
    assert result["ratings"]["easy"] == 1
    assert result["retention"] == 1.0
    assert result["active_cards"] == 1
    assert result["due_today"] == 0
    assert result["forecast"][0]["due"] == 0

    # Undo appends a row; the activity remains visible, the effective
    # retention and due state are recomputed from the log.
    cards.undo_review(card["id"], now=NOW + timedelta(minutes=1))
    reverted = cards.stats(now=NOW + timedelta(minutes=2))
    assert reverted["reviews_in_window"] == 1
    assert reverted["retention"] is None
    assert reverted["due_today"] == 1
    assert reverted["forecast"][0]["due"] == 1
