"""Generate the synthetic PDF used by the backend smoke tests.

The document is original, non-copyrighted sample text. It needs no network
access and is intentionally small. Regenerate it with the backend virtualenv:

    backend/.venv/bin/python backend/tests/fixtures/generate_fixture.py
"""

from __future__ import annotations

from pathlib import Path

import fitz

PAGE_WIDTH = 595
PAGE_HEIGHT = 842
MARGIN_LEFT = 50
MARGIN_RIGHT = 545
BODY_FONT = "china-s"
BODY_SIZE = 11


def _add_text(page: fitz.Page, rect: tuple[float, float, float, float], text: str, size: int = BODY_SIZE) -> None:
    remaining = page.insert_textbox(
        fitz.Rect(*rect),
        text,
        fontname=BODY_FONT,
        fontsize=size,
    )
    if remaining < 0:
        raise RuntimeError(f"Text does not fit into {rect}: {text[:40]!r}")


def main() -> None:
    output = Path(__file__).with_name("reader-smoke.pdf")

    document = fitz.open()
    document.set_metadata(
        {
            "title": "City Birdwatching Pocket Guide - Synthetic Test Fixture",
            "author": "Synthetic fixture",
            "subject": "Backend smoke test fixture",
            "keywords": "synthetic, test, fixture, bilingual, two-column",
            "creator": "PyMuPDF",
            "producer": "PyMuPDF",
        }
    )

    # Page 1: bilingual title page.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 60, MARGIN_RIGHT, 180), "城市观鸟小手册\nA Pocket Guide to Urban Birdwatching", size=18)
    _add_text(page, (MARGIN_LEFT, 210, MARGIN_RIGHT, 250), "合成测试样张 · Synthetic Test Sample", size=12)
    _add_text(
        page,
        (MARGIN_LEFT, 290, MARGIN_RIGHT, 360),
        "这本小册子介绍在公园和河岸观察鸟类的基本方法。所有文字均为测试用的原创内容。",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 380, MARGIN_RIGHT, 460),
        "This booklet introduces basic ways to watch birds in parks and along rivers. "
        "All text is original sample content for testing.",
    )
    _add_text(page, (MARGIN_LEFT, 500, MARGIN_RIGHT, 530), "版本 1.0 / Version 1.0", size=9)

    # Page 2: Chinese single column, several short blocks.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 90), "第一章 准备工具", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 120, MARGIN_RIGHT, 170),
        "清晨的公园最适合观察鸟类。请保持安静，并与鸟巢保持至少十米的距离。",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 200, MARGIN_RIGHT, 250),
        "双筒望远镜的倍数不必太高，八倍已经足够。先练习在树冠之间快速对焦。",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 280, MARGIN_RIGHT, 330),
        "记录时写下日期、天气和地点，这些信息会让观察笔记更有价值。",
    )

    # Page 3: English single column, several short blocks.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 90), "Chapter 2: Keeping Field Notes", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 120, MARGIN_RIGHT, 170),
        "Start with common species such as the tree sparrow and the rock pigeon.",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 200, MARGIN_RIGHT, 250),
        "Keep a small notebook and write down the time, weather, and habitat.",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 280, MARGIN_RIGHT, 330),
        "A quiet observer usually sees more birds than a hurried one.",
    )

    # Page 4: two independent text columns. Each column is its own block so
    # extraction can retain two narrow boxes instead of one gutter-spanning box.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 110), "第三章 河岸观察 / Chapter 3: Watching the Riverbank", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 145, 285, 520),
        "芦苇丛\n\n"
        "河道两岸的芦苇为许多水鸟提供了藏身之处。\n\n"
        "观察时请沿着固定的步道行走，不要踩踏湿地的植被。\n\n"
        "如果发现受伤的鸟，请联系当地的野生动物救助站。",
        size=10,
    )
    _add_text(
        page,
        (310, 145, MARGIN_RIGHT, 520),
        "Reed Beds\n\n"
        "Reed beds along the river shelter many water birds.\n\n"
        "Stay on the marked path so that nesting grass is not trampled.\n\n"
        "Call a local wildlife rescue group if you find an injured bird.",
        size=10,
    )

    # Page 5: Chinese page with a unique retrieval anchor ("候鸟迁徙").
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 90), "第四章 候鸟与迁徙", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 120, MARGIN_RIGHT, 170),
        "每年秋天，候鸟会沿着固定的路线向南迁徙。",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 200, MARGIN_RIGHT, 250),
        "湿地的水位变化会影响它们的停歇时间。",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 280, MARGIN_RIGHT, 330),
        "志愿者在清晨记录鸟群数量，并把数据交给研究站。",
    )

    # Page 6: English page with a unique retrieval anchor ("tide pool").
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 90), "Chapter 5: A Window into the Sea", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 120, MARGIN_RIGHT, 170),
        "A tide pool is a small window into the sea.",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 200, MARGIN_RIGHT, 250),
        "At low tide, crabs and anemones appear among the rocks.",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 280, MARGIN_RIGHT, 330),
        "Visitors should step carefully and never remove living creatures.",
    )

    # Page 7: bilingual glossary.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    _add_text(page, (MARGIN_LEFT, 50, MARGIN_RIGHT, 90), "附录 术语表 / Appendix: Glossary", size=14)
    _add_text(
        page,
        (MARGIN_LEFT, 120, MARGIN_RIGHT, 300),
        "观察 observation\n"
        "栖息地 habitat\n"
        "望远镜 binoculars\n"
        "记录 record\n"
        "保护 conservation",
    )
    _add_text(
        page,
        (MARGIN_LEFT, 340, MARGIN_RIGHT, 400),
        "请尊重野生动物，也尊重其他观察者。\n"
        "Please respect wildlife and other visitors.",
    )

    document.save(output, garbage=4, deflate=True)
    document.close()
    print(f"Wrote {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
