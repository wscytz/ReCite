import { describe, expect, it } from 'vitest'
import {
  annotationStorageId,
  annotationToChunk,
  buildAnnotationPayloadFromChunk,
  buildCardDraftFromAnnotation,
  buildPdfAnnotationPayload,
  buildSvgSelectorValue,
  parseAnnotation,
  parseSvgRects,
  sortAnnotations,
} from './annotations'
import type { Annotation, Chunk, DocumentMeta } from '../types'

const pdfDoc: DocumentMeta = {
  id: 'doc123456789',
  name: '电工学简明教程.pdf',
  kind: 'textbook',
  format: 'pdf',
  pages: 20,
  chunk_count: 50,
  size: 1024,
  created_at: '2026-12-03T00:00:00Z',
  status: 'ready',
  error: null,
  parser: 'pymupdf',
  index_state: 'fts',
}

const epubDoc: DocumentMeta = {
  ...pdfDoc,
  id: 'epub12345678',
  name: '海洋笔记.epub',
  format: 'epub',
}

describe('annotations helpers', () => {
  it('round-trips canonical SVGSelector rects and rejects malformed SVG', () => {
    const svg = buildSvgSelectorValue([
      [0.1, 0.2, 0.5, 0.25],
      [0.1, 0.26, 0.4, 0.3],
    ])
    expect(svg).toBe(
      "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'>" +
        "<rect x='100' y='200' width='400' height='50'/>" +
        "<rect x='100' y='260' width='300' height='40'/></svg>",
    )
    expect(parseSvgRects(svg!)).toEqual([
      [0.1, 0.2, 0.5, 0.25],
      [0.1, 0.26, 0.4, 0.3],
    ])
    expect(
      parseSvgRects(
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><script>alert(1)</script></svg>",
      ),
    ).toEqual([])
  })

  it('parses W3C PDF annotation, strips URN prefix, and sorts by page and vertical position', () => {
    const a1: Annotation = {
      id: 'urn:justasimple-reader:annotation:ann_two',
      motivation: 'commenting',
      created: '2026-12-03T02:00:00Z',
      target: {
        source: pdfDoc.id,
        selector: [
          { type: 'FragmentSelector', value: 'page=5' },
          {
            type: 'SVGSelector',
            value:
              "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><rect x='100' y='500' width='300' height='40'/></svg>",
          },
          { type: 'TextQuoteSelector', exact: '欧姆定律', prefix: '', suffix: '' },
        ],
      },
      body: [{ type: 'TextualBody', purpose: 'commenting', value: '常考公式' }],
    }
    const a2: Annotation = {
      id: 'urn:justasimple-reader:annotation:ann_one',
      motivation: 'highlighting',
      created: '2026-12-03T03:00:00Z',
      target: {
        source: pdfDoc.id,
        selector: [
          { type: 'FragmentSelector', value: 'page=2' },
          {
            type: 'SVGSelector',
            value:
              "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'><rect x='100' y='150' width='300' height='40'/></svg>",
          },
          { type: 'TextQuoteSelector', exact: '基尔霍夫定律', prefix: '', suffix: '' },
        ],
      },
    }

    const parsed1 = parseAnnotation(a1)
    const parsed2 = parseAnnotation(a2)
    expect(annotationStorageId(a1)).toBe('ann_two')
    expect(parsed1.page).toBe(5)
    expect(parsed1.note).toBe('常考公式')
    expect(parsed1.bboxes).toEqual([[0.1, 0.5, 0.4, 0.54]])

    const ordered = sortAnnotations([parsed1, parsed2])
    expect(ordered.map((item) => item.storageId)).toEqual(['ann_one', 'ann_two'])

    const jumpChunk = annotationToChunk(parsed1, pdfDoc)
    expect(jumpChunk).toMatchObject({
      doc_id: pdfDoc.id,
      page: 5,
      bboxes: [[0.1, 0.5, 0.4, 0.54]],
      text: '欧姆定律',
    })
  })

  it('builds valid payloads from PDF and EPUB chunks and drafts pending cards', () => {
    const pdfPayload = buildPdfAnnotationPayload({
      docId: pdfDoc.id,
      page: 3,
      bboxes: [[0.1, 0.2, 0.4, 0.24]],
      quote: '  梯度   消失  ',
      note: '需要复习链式法则',
    })
    expect(pdfPayload.motivation).toBe('commenting')
    expect(pdfPayload.body).toBe('需要复习链式法则')

    const epubChunk: Chunk = {
      id: 'epub_p1_0',
      doc_id: epubDoc.id,
      doc_name: epubDoc.name,
      page: 1,
      text: '潮池是观察海洋的小窗口',
      bboxes: [],
      cfi: 'epubcfi(/6/4!/4/2/2:0,/6/4!/4/2/4:5)',
    }
    const epubPayload = buildAnnotationPayloadFromChunk(epubChunk, 'epub')
    expect(epubPayload).not.toBeNull()
    const parsedEpub = parseAnnotation({
      ...(epubPayload as unknown as Annotation),
      id: 'urn:justasimple-reader:annotation:e1',
    })
    expect(parsedEpub.cfi).toBe(epubChunk.cfi)
    expect(annotationToChunk(parsedEpub, epubDoc)?.cfi).toBe(epubChunk.cfi)

    const draft = buildCardDraftFromAnnotation(parsedEpub, epubDoc)
    expect(draft.front).toContain('海洋笔记.epub')
    expect(draft.back).toContain('潮池')
    expect(draft.source.doc_id).toBe(epubDoc.id)
  })
})
