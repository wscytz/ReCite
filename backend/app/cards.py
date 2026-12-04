"""Cards, decks and FSRS scheduling.

Card scheduling state is derived from an append-only ``reviews`` log: a review
row is never edited. Undo appends an ``undo`` row that names the review it
voids, and replay skips voided rows. That keeps undo lossless and lets a
future parameter change re-derive every card from its history.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fsrs import Card, Rating, Scheduler

from . import db

DEFAULT_DECK_ID = "default"
CARD_STATUSES = {"pending", "active", "suspended"}
RATINGS = {1: Rating.Again, 2: Rating.Hard, 3: Rating.Good, 4: Rating.Easy}
EXAM_SOON_DAYS = 30
EXAM_RETENTION = 0.90
DEFAULT_RETENTION = 0.85
MIN_RETENTION = 0.70
MAX_RETENTION = 0.98
MAX_CARD_CHARS = 8000
MAX_SOURCE_QUOTE_CHARS = 400


class CardNotFound(LookupError):
    """No card with that id."""


class DeckNotFound(LookupError):
    """No deck with that id."""


class CardStateError(ValueError):
    """The requested card transition or review is not allowed."""


@dataclass(slots=True)
class Deck:
    id: str
    name: str
    exam_date: str | None
    desired_retention: float
    created_at: str


def _row_to_deck(row: sqlite3.Row) -> Deck:
    return Deck(
        id=row["id"],
        name=row["name"],
        exam_date=row["exam_date"],
        desired_retention=float(row["desired_retention"]),
        created_at=row["created_at"],
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def load_deck(deck_id: str = DEFAULT_DECK_ID) -> Deck:
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()
    if row is None:
        raise DeckNotFound(deck_id)
    return _row_to_deck(row)


def list_decks(connection: sqlite3.Connection | None = None) -> list[Deck]:
    if connection is not None:
        rows = connection.execute("SELECT * FROM decks ORDER BY created_at").fetchall()
        return [_row_to_deck(row) for row in rows]
    with db.connect() as owned:
        rows = owned.execute("SELECT * FROM decks ORDER BY created_at").fetchall()
    return [_row_to_deck(row) for row in rows]


def create_deck(
    name: str, *, desired_retention: float = DEFAULT_RETENTION
) -> Deck:
    name = name.strip()
    if not name:
        raise ValueError("牌组名称不能为空。")
    if len(name) > 80:
        raise ValueError("牌组名称不能超过 80 个字符。")
    if not MIN_RETENTION <= desired_retention <= MAX_RETENTION:
        raise ValueError(
            f"目标保留率需在 {MIN_RETENTION:.2f} 到 {MAX_RETENTION:.2f} 之间。"
        )
    deck_id = f"deck_{uuid4().hex}"
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO decks (id, name, exam_date, desired_retention, created_at) "
            "VALUES (?, ?, NULL, ?, ?)",
            (deck_id, name, desired_retention, db.utcnow()),
        )
    return load_deck(deck_id)


def delete_deck(deck_id: str) -> None:
    if deck_id == DEFAULT_DECK_ID:
        raise CardStateError("默认牌组不能删除。")
    load_deck(deck_id)
    with db.connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM cards WHERE deck_id = ?", (deck_id,)
        ).fetchone()[0]
        if count:
            raise CardStateError("牌组里还有卡片，先把卡片移走或删除。")
        connection.execute("DELETE FROM decks WHERE id = ?", (deck_id,))


def update_deck(
    deck_id: str,
    *,
    name: str | None = None,
    exam_date: str | None = None,
    clear_exam_date: bool = False,
    desired_retention: float | None = None,
) -> Deck:
    deck = load_deck(deck_id)
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("牌组名称不能为空。")
    if desired_retention is not None:
        if not MIN_RETENTION <= desired_retention <= MAX_RETENTION:
            raise ValueError(f"目标保留率需在 {MIN_RETENTION:.2f} 到 {MAX_RETENTION:.2f} 之间。")
    next_exam = None if clear_exam_date else (exam_date if exam_date is not None else deck.exam_date)
    if next_exam is not None:
        date.fromisoformat(next_exam)  # raises ValueError on garbage
    with db.connect() as connection:
        connection.execute(
            "UPDATE decks SET name = ?, exam_date = ?, desired_retention = ? WHERE id = ?",
            (
                name if name is not None else deck.name,
                next_exam,
                desired_retention if desired_retention is not None else deck.desired_retention,
                deck_id,
            ),
        )
    return load_deck(deck_id)


def scheduler_for(deck: Deck, now: datetime | None = None) -> Scheduler:
    """Exam-aware scheduler: 90% retention and half the remaining days as cap."""

    now = now or _now()
    retention = deck.desired_retention
    maximum_interval = 36_500
    if deck.exam_date:
        exam = date.fromisoformat(deck.exam_date)
        # Exam dates are local calendar days, while stored timestamps are UTC.
        days = (exam - now.astimezone().date()).days
        if days <= EXAM_SOON_DAYS:
            retention = EXAM_RETENTION
            maximum_interval = max(1, days // 2) if days > 1 else 1
    retention = min(MAX_RETENTION, max(MIN_RETENTION, retention))
    return Scheduler(
        desired_retention=retention,
        maximum_interval=maximum_interval,
        enable_fuzzing=True,
    )


def _replay(
    connection: sqlite3.Connection,
    card_id: str,
    scheduler: Scheduler,
) -> tuple[Card, int, list[sqlite3.Row]]:
    rows = connection.execute(
        "SELECT seq, op, target_seq, rating, reviewed_at FROM reviews "
        "WHERE card_id = ? ORDER BY seq",
        (card_id,),
    ).fetchall()
    voided = {
        int(row["target_seq"])
        for row in rows
        if row["op"] == "undo" and row["target_seq"] is not None
    }
    card = Card()
    reps = 0
    for row in rows:
        if row["op"] != "review" or row["rating"] is None:
            continue
        if int(row["seq"]) in voided:
            continue
        card, _ = scheduler.review_card(
            card,
            Rating(int(row["rating"])),
            review_datetime=_parse_time(row["reviewed_at"]),
        )
        reps += 1
    return card, reps, list(rows)


def _source_payload(source: dict[str, Any] | None) -> dict[str, Any]:
    if not source:
        return {}
    quote = str(source.get("quote") or "")[:MAX_SOURCE_QUOTE_CHARS]
    return {
        "chunk_id": source.get("chunk_id"),
        "doc_id": source.get("doc_id"),
        "doc_name": source.get("doc_name"),
        "page": source.get("page"),
        "quote": quote,
        "session_id": source.get("session_id"),
    }


def create_card(
    *,
    front: str,
    back: str,
    source: dict[str, Any] | None = None,
    status: str = "pending",
    deck_id: str = DEFAULT_DECK_ID,
) -> dict[str, Any]:
    front = front.strip()[:MAX_CARD_CHARS]
    back = back.strip()[:MAX_CARD_CHARS]
    if not front or not back:
        raise ValueError("卡片的正面和背面都不能为空。")
    if status not in CARD_STATUSES:
        raise ValueError("未知的卡片状态。")
    load_deck(deck_id)
    card_id = f"card_{uuid4().hex}"
    now = db.utcnow()
    with db.connect() as connection:
        connection.execute(
            """
            INSERT INTO cards
                (id, deck_id, front, back, source_json, status, created_at,
                 updated_at, fsrs_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}')
            """,
            (
                card_id,
                deck_id,
                front,
                back,
                json.dumps(_source_payload(source), ensure_ascii=False),
                status,
                now,
                now,
            ),
        )
    return get_card(card_id)


def _row_to_card(
    row: sqlite3.Row,
    deck: Deck,
    now: datetime,
    connection: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row["id"],
        "deck_id": row["deck_id"],
        "front": row["front"],
        "back": row["back"],
        "source": json.loads(row["source_json"] or "{}"),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "fsrs": None,
    }
    if row["status"] == "active":
        scheduler = scheduler_for(deck, now)
        if connection is None:
            with db.connect() as own:
                card, reps, _ = _replay(own, row["id"], scheduler)
        else:
            card, reps, _ = _replay(connection, row["id"], scheduler)
        retrievability = scheduler.get_card_retrievability(card, now)
        payload["fsrs"] = {
            "state": int(card.state),
            "due": _iso(card.due) if card.due else None,
            "stability": card.stability,
            "difficulty": card.difficulty,
            "reps": reps,
            "retrievability": retrievability,
        }
    return payload


def get_card(card_id: str) -> dict[str, Any]:
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    if row is None:
        raise CardNotFound(card_id)
    deck = load_deck(row["deck_id"])
    return _row_to_card(row, deck, _now())


def list_cards(
    status: str | None = None,
    *,
    deck_id: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        if status not in CARD_STATUSES:
            raise ValueError("未知的卡片状态。")
        clauses.append("status = ?")
        params.append(status)
    if deck_id:
        clauses.append("deck_id = ?")
        params.append(deck_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 2000)))
    with db.connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM cards {where} ORDER BY created_at, id LIMIT ?",  # noqa: S608 - fixed clauses
            params,
        ).fetchall()
        decks = {deck.id: deck for deck in list_decks()}
        now = _now()
        return [
            _row_to_card(row, decks[row["deck_id"]], now, connection)
            for row in rows
            if row["deck_id"] in decks
        ]


def all_cards(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every card with its replayed FSRS state, read through one connection.

    For exports that need a single consistent snapshot of the whole library;
    unlike :func:`list_cards` there is no status filter and no row limit.
    """

    rows = connection.execute("SELECT * FROM cards ORDER BY created_at, id").fetchall()
    decks = {deck.id: deck for deck in list_decks(connection)}
    now = _now()
    return [
        _row_to_card(row, decks[row["deck_id"]], now, connection)
        for row in rows
        if row["deck_id"] in decks
    ]


def update_card(
    card_id: str,
    *,
    front: str | None = None,
    back: str | None = None,
    status: str | None = None,
    deck_id: str | None = None,
) -> dict[str, Any]:
    card = get_card(card_id)
    if status is not None and status not in CARD_STATUSES:
        raise ValueError("未知的卡片状态。")
    if deck_id is not None:
        load_deck(deck_id)
    if front is not None:
        front = front.strip()[:MAX_CARD_CHARS]
        if not front:
            raise ValueError("卡片正面不能为空。")
    if back is not None:
        back = back.strip()[:MAX_CARD_CHARS]
        if not back:
            raise ValueError("卡片背面不能为空。")
    with db.connect() as connection:
        connection.execute(
            """
            UPDATE cards
               SET front = ?, back = ?, status = ?, deck_id = ?, updated_at = ?
             WHERE id = ?
            """,
            (
                front if front is not None else card["front"],
                back if back is not None else card["back"],
                status if status is not None else card["status"],
                deck_id if deck_id is not None else card["deck_id"],
                db.utcnow(),
                card_id,
            ),
        )
    return get_card(card_id)


def delete_card(card_id: str) -> None:
    card = get_card(card_id)
    if card["status"] != "pending":
        raise CardStateError("只有收件箱中的待审卡片可以直接删除；已启用的卡片请改为暂停。")
    with db.connect() as connection:
        connection.execute("DELETE FROM cards WHERE id = ?", (card_id,))


def review_card(
    card_id: str,
    rating: int,
    *,
    duration_ms: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if rating not in RATINGS:
        raise ValueError("评分必须是 1（重来）、2（困难）、3（良好）或 4（简单）。")
    card = get_card(card_id)
    if card["status"] != "active":
        raise CardStateError("只有已启用的卡片可以复习。")
    deck = load_deck(card["deck_id"])
    now = now or _now()
    scheduler = scheduler_for(deck, now)
    with db.connect() as connection:
        current, _, _ = _replay(connection, card_id, scheduler)
        reviewed, _ = scheduler.review_card(current, RATINGS[rating], review_datetime=now)
        connection.execute(
            """
            INSERT INTO reviews
                (card_id, op, rating, reviewed_at, duration_ms, context_json)
            VALUES (?, 'review', ?, ?, ?, ?)
            """,
            (
                card_id,
                rating,
                _iso(now),
                duration_ms,
                json.dumps(
                    {
                        "desired_retention": scheduler.desired_retention,
                        "maximum_interval": scheduler.maximum_interval,
                    }
                ),
            ),
        )
        connection.execute(
            "UPDATE cards SET fsrs_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(reviewed.to_dict(), ensure_ascii=False), db.utcnow(), card_id),
        )
    return get_card(card_id)


def undo_review(card_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    card = get_card(card_id)
    if card["status"] != "active":
        raise CardStateError("只有已启用的卡片可以撤销评分。")
    deck = load_deck(card["deck_id"])
    now = now or _now()
    scheduler = scheduler_for(deck, now)
    with db.connect() as connection:
        _, _, rows = _replay(connection, card_id, scheduler)
        voided = {
            int(row["target_seq"])
            for row in rows
            if row["op"] == "undo" and row["target_seq"] is not None
        }
        effective = [
            row
            for row in rows
            if row["op"] == "review"
            and row["rating"] is not None
            and int(row["seq"]) not in voided
        ]
        if not effective:
            raise CardStateError("这张卡片还没有可撤销的评分。")
        latest = max(effective, key=lambda row: int(row["seq"]))
        connection.execute(
            """
            INSERT INTO reviews (card_id, op, target_seq, reviewed_at)
            VALUES (?, 'undo', ?, ?)
            """,
            (card_id, int(latest["seq"]), _iso(now)),
        )
        replayed, _, _ = _replay(connection, card_id, scheduler)
        connection.execute(
            "UPDATE cards SET fsrs_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(replayed.to_dict(), ensure_ascii=False), db.utcnow(), card_id),
        )
    return get_card(card_id)


def review_queue(
    *,
    deck_id: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    now = now or _now()
    cards = list_cards("active", deck_id=deck_id, limit=2000)
    due = [
        card
        for card in cards
        if card["fsrs"]
        and (
            card["fsrs"]["reps"] == 0
            or (
                card["fsrs"]["due"]
                and _parse_time(card["fsrs"]["due"]) <= now
            )
        )
    ]
    due.sort(key=lambda card: card["fsrs"]["due"])
    return due[: max(1, min(limit, 200))]


def summary(now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    decks = list_decks()
    cards = list_cards("active", limit=2000)
    by_deck: dict[str, list[dict[str, Any]]] = {deck.id: [] for deck in decks}
    for card in cards:
        by_deck.setdefault(card["deck_id"], []).append(card)

    deck_payloads: list[dict[str, Any]] = []
    for deck in decks:
        active = by_deck.get(deck.id, [])
        scheduler = scheduler_for(deck, now)
        retrievabilities = [
            card["fsrs"]["retrievability"]
            for card in active
            if card["fsrs"] and card["fsrs"]["retrievability"] is not None
        ]
        due_count = sum(
            1
            for card in active
            if card["fsrs"]
            and (
                card["fsrs"]["reps"] == 0
                or (
                    card["fsrs"]["due"]
                    and _parse_time(card["fsrs"]["due"]) <= now
                )
            )
        )
        deck_payloads.append(
            {
                "id": deck.id,
                "name": deck.name,
                "exam_date": deck.exam_date,
                "desired_retention": scheduler.desired_retention,
                "active_cards": len(active),
                "due_cards": due_count,
                "readiness": (
                    round(sum(retrievabilities) / len(retrievabilities), 4)
                    if retrievabilities
                    else None
                ),
            }
        )

    with db.connect() as connection:
        pending = connection.execute(
            "SELECT COUNT(*) FROM cards WHERE status = 'pending'"
        ).fetchone()[0]
        total_reviews = connection.execute(
            "SELECT COUNT(*) FROM reviews WHERE op = 'review'"
        ).fetchone()[0]

    return {
        "decks": deck_payloads,
        "pending_cards": int(pending),
        "due_cards": sum(deck["due_cards"] for deck in deck_payloads),
        "active_cards": sum(deck["active_cards"] for deck in deck_payloads),
        "total_reviews": int(total_reviews),
        "generated_at": _iso(now),
    }


def stats(*, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    """Review activity and a short due forecast.

    Daily counts include every review row, including ones later undone, because
    the activity did happen. Retention uses only effective reviews inside the
    window, so undo is reflected. Days are local-calendar days.
    """

    now = now or _now()
    days = max(1, min(days, 365))
    today = now.astimezone().date()
    start = today - timedelta(days=days - 1)
    window = {
        start + timedelta(days=offset): {1: 0, 2: 0, 3: 0, 4: 0}
        for offset in range(days)
    }

    with db.connect() as connection:
        rows = connection.execute(
            "SELECT seq, op, target_seq, rating, reviewed_at FROM reviews ORDER BY seq"
        ).fetchall()

    voided = {
        int(row["target_seq"])
        for row in rows
        if row["op"] == "undo" and row["target_seq"] is not None
    }
    ratings = {1: 0, 2: 0, 3: 0, 4: 0}
    effective = 0
    remembered = 0

    for row in rows:
        if row["op"] != "review" or row["rating"] is None:
            continue
        rating = int(row["rating"])
        if rating not in ratings:
            continue
        day = _parse_time(row["reviewed_at"]).astimezone().date()
        if day in window:
            window[day][rating] += 1
            ratings[rating] += 1
        if int(row["seq"]) not in voided and day in window:
            effective += 1
            if rating >= 3:
                remembered += 1

    active = list_cards("active", limit=2000)
    forecast = {today + timedelta(days=offset): 0 for offset in range(7)}
    due_today = 0
    for card in active:
        fsrs = card["fsrs"]
        if not fsrs:
            continue
        if fsrs["reps"] == 0:
            forecast[today] += 1
            due_today += 1
            continue
        if not fsrs["due"]:
            continue
        due = _parse_time(fsrs["due"]).astimezone().date()
        if due <= today:
            due_today += 1
        if today <= due < today + timedelta(days=7):
            forecast[due] += 1

    return {
        "days": days,
        "start": start.isoformat(),
        "end": today.isoformat(),
        "daily": [
            {
                "date": day.isoformat(),
                "again": counts[1],
                "hard": counts[2],
                "good": counts[3],
                "easy": counts[4],
                "total": sum(counts.values()),
            }
            for day, counts in sorted(window.items())
        ],
        "ratings": {
            "again": ratings[1],
            "hard": ratings[2],
            "good": ratings[3],
            "easy": ratings[4],
        },
        "reviews_in_window": sum(ratings.values()),
        "retention": round(remembered / effective, 4) if effective else None,
        "active_cards": len(active),
        "due_today": due_today,
        "forecast": [
            {"date": day.isoformat(), "due": count}
            for day, count in sorted(forecast.items())
        ],
    }
