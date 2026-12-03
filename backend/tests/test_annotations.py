"""W3C annotation validation and normalization."""

from __future__ import annotations

import pytest

from app import annotations

NOW = "2026-12-02T00:00:00Z"


def normalize(payload, *, doc_format="pdf", page_count=10):
    return annotations.normalize_annotation(
        payload, doc_id="0123456789ab", doc_format=doc_format, annotation_id="a1", now=NOW, page_count=page_count
    )


def pdf_payload(**overrides):
    payload = {
        "motivation": "highlighting",
        "target": {
            "source": "0123456789ab",
            "selector": [
                {"type": "FragmentSelector", "conformsTo": "http://tools.ietf.org/rfc/rfc3778", "value": "page=3"},
                {
                    "type": "SVGSelector",
                    "value": "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' "
                    "preserveAspectRatio='none'><rect x='10' y='20' width='300' height='40'/></svg>",
                },
                {"type": "TextQuoteSelector", "exact": "梯度消失", "prefix": "", "suffix": "问题"},
            ],
        },
        "body": [{"type": "TextualBody", "purpose": "commenting", "value": "这里要看推导"}],
    }
    payload.update(overrides)
    return payload


def test_pdf_annotation_is_normalized() -> None:
    result = normalize(pdf_payload())
    assert result["@context"] == annotations.ANNOTATION_CONTEXT
    assert result["id"] == "urn:justasimple-reader:annotation:a1"
    assert result["motivation"] == "highlighting" and result["created"] == NOW and result["modified"] == NOW
    selectors = result["target"]["selector"]
    assert [s["type"] for s in selectors] == ["FragmentSelector", "SVGSelector", "TextQuoteSelector"]
    assert result["body"][0]["value"] == "这里要看推导"
    assert annotations.page_from_selectors(selectors) == 3


def test_pdf_annotation_needs_a_quote() -> None:
    payload = pdf_payload()
    payload["target"]["selector"] = [s for s in payload["target"]["selector"] if s["type"] != "TextQuoteSelector"]
    with pytest.raises(ValueError, match="引文"):
        normalize(payload)
    without_fragment = [s for s in pdf_payload()["target"]["selector"] if s["type"] != "FragmentSelector"]
    with pytest.raises(ValueError, match="FragmentSelector"):
        normalize(pdf_payload(target={"selector": without_fragment}))


def test_page_must_be_a_page_fragment_within_range() -> None:
    payload = pdf_payload()
    payload["target"]["selector"][0]["value"] = "page=99"
    with pytest.raises(ValueError, match="超出"):
        normalize(payload, page_count=10)
    payload["target"]["selector"][0]["value"] = "pages=3"
    with pytest.raises(ValueError, match="page=N"):
        normalize(payload)


def test_svg_must_be_the_canonical_rect_form() -> None:
    for evil in (
        "<svg onload='alert(1)' xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><rect x='1' y='1' width='2' height='2'/></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><script>alert(1)</script></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><rect x='1' y='1' width='2' height='2' onclick='x()'/></svg>",
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'></svg>",
    ):
        payload = pdf_payload()
        payload["target"]["selector"][1]["value"] = evil
        with pytest.raises(ValueError, match="SVGSelector"):
            normalize(payload)


def test_epub_annotation_requires_a_cfi_and_a_quote() -> None:
    payload = {
        "motivation": "commenting",
        "target": {
            "selector": [
                {"type": "FragmentSelector", "value": "epubcfi(/6/4!/4/2/2:0,/6/4!/4/2/2:0,/6/4!/4/2/4:5)"},
                {"type": "TextQuoteSelector", "exact": "潮池", "prefix": "观察", "suffix": "的小窗口"},
            ]
        },
    }
    result = normalize(payload, doc_format="epub")
    assert annotations.cfi_from_selectors(result["target"]["selector"]).startswith("epubcfi(")
    payload["target"]["selector"] = payload["target"]["selector"][:1]
    with pytest.raises(ValueError, match="引文"):
        normalize(payload, doc_format="epub")
    payload["target"]["selector"] = [{"type": "FragmentSelector", "value": "page=1"}]
    with pytest.raises(ValueError, match="epubcfi"):
        normalize(payload, doc_format="epub")


def test_body_accepts_plain_text_and_rejects_other_types() -> None:
    assert normalize(pdf_payload(body="一句备注"))["body"][0]["purpose"] == "commenting"
    assert "body" not in normalize(pdf_payload(body=""))
    with pytest.raises(ValueError, match="正文"):
        normalize(pdf_payload(body=[{"type": "Image", "value": "x"}]))
    with pytest.raises(ValueError, match="备注过长"):
        normalize(pdf_payload(body="x" * (annotations.MAX_NOTE_CHARS + 1)))


def test_motivation_whitelist_and_shape_checks() -> None:
    with pytest.raises(ValueError, match="标注类型"):
        normalize(pdf_payload(motivation="deleting"))
    with pytest.raises(ValueError, match="定位信息"):
        normalize(pdf_payload(target=None))
    with pytest.raises(ValueError, match="JSON"):
        normalize(["not", "an", "object"])
    with pytest.raises(ValueError, match="选择器"):
        normalize(pdf_payload(target={"selector": []}))


def test_selector_helpers_handle_plain_pdf_selectors() -> None:
    selectors = annotations.pdf_selectors(7, [[0.1, 0.2, 0.3, 0.4]])
    assert annotations.page_from_selectors(selectors) == 7
    assert annotations.cfi_from_selectors(selectors) is None
    assert annotations.text_quote_selector("  a\n b  ")["exact"] == "a b"


def test_update_annotation_preserves_target_and_validates_body() -> None:
    original = normalize(pdf_payload())
    later = "2026-12-03T12:00:00Z"
    updated = annotations.update_annotation(
        original,
        {"body": "更新后的笔记", "motivation": "commenting"},
        now=later,
    )
    assert updated["id"] == original["id"]
    assert updated["created"] == original["created"]
    assert updated["modified"] == later
    assert updated["target"] == original["target"]
    assert updated["motivation"] == "commenting"
    assert updated["body"] == [{"type": "TextualBody", "purpose": "commenting", "value": "更新后的笔记"}]

    cleared = annotations.update_annotation(updated, {"body": ""}, now=later)
    assert "body" not in cleared

    with pytest.raises(ValueError, match="标注类型"):
        annotations.update_annotation(original, {"motivation": "deleting"}, now=later)
    with pytest.raises(ValueError, match="备注过长"):
        annotations.update_annotation(original, {"body": "x" * (annotations.MAX_NOTE_CHARS + 1)}, now=later)
    with pytest.raises(ValueError, match="JSON"):
        annotations.update_annotation(original, ["bad"], now=later)

