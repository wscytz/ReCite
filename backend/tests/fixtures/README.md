# reader-smoke.pdf

Fixed synthetic fixture for `backend/tests/test_smoke.py`. All text is original,
non-copyrighted sample content. The PDF is generated locally by PyMuPDF and no
network access or external font file is required.

Regenerate after editing `generate_fixture.py`:

```bash
cd backend
.venv/bin/python tests/fixtures/generate_fixture.py
```

## Page map (7 pages, A4)

| Page | Content | Layout |
| ---- | ------- | ------ |
| 1 | Bilingual title page: 城市观鸟小手册 / A Pocket Guide to Urban Birdwatching | Single column |
| 2 | Chinese chapter 1, three short paragraphs | Single column |
| 3 | English chapter 2, three short paragraphs | Single column |
| 4 | 第三章 河岸观察 / Chapter 3, Chinese left column + English right column | Two columns |
| 5 | Chinese chapter 4, contains the unique anchor `候鸟迁徙` | Single column |
| 6 | English chapter 5, contains the unique anchor `tide pool` | Single column |
| 7 | Bilingual glossary | Single column |

## Contracts exercised

- Every chunk carries one normalized bbox per source text block. Page 4 yields
  separate left-column (ending at x <= 0.5) and right-column (starting at
  x >= 0.5) boxes, so a dual-column page is never flattened into one rectangle
  across the gutter.
- Chunks stay page-local: ids are `{doc_id}_p{page}_{ordinal}` with the ordinal
  restarting on each page, and each chunk's text is found on its own page.
- BM25 retrieval returns the expected page for fixed Chinese (`候鸟迁徙` -> page
  5) and English (`tide pool` -> page 6) queries when the fixture is stored in a
  temporary document directory.
