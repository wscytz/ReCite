import type {
  Annotation,
  AnnotationSelector,
  BBox,
  CardSource,
  Chunk,
  DocumentFormat,
  DocumentMeta,
} from '../types'

export const ANNOTATION_URN_PREFIX = 'urn:justasimple-reader:annotation:'
export const PDF_FRAGMENT_CONFORMS_TO = 'http://tools.ietf.org/rfc/rfc3778'
export const EPUB_CFI_CONFORMS_TO = 'http://www.idpf.org/epub/linking/cfi/epub-cfi.html'
export const MD_SECTION_CONFORMS_TO = 'urn:recite:markdown-section'

const PAGE_FRAGMENT_RE = /^page=(\d+)$/
const MD_FRAGMENT_RE = /^section=(\d+)(?:;line=(\d+)-(\d+))?$/
const SVG_HEADER_RE =
  /^<svg xmlns='http:\/\/www\.w3\.org\/2000\/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'>(.*)<\/svg>$/
const SVG_RECT_RE = /<rect x='(\d+)' y='(\d+)' width='(\d+)' height='(\d+)'\/>/g

export type AnnotationMotivation = 'highlighting' | 'commenting' | 'note-taking' | 'bookmarking'

export interface ParsedAnnotation {
  id: string
  storageId: string
  motivation: string
  page: number | null
  lineStart: number | null
  lineEnd: number | null
  cfi: string | null
  bboxes: BBox[]
  quote: string
  prefix: string
  suffix: string
  note: string
  created: string
  modified: string
  raw: Annotation
}

export function annotationStorageId(annotationOrId: Annotation | string): string {
  const rawId = typeof annotationOrId === 'string' ? annotationOrId : annotationOrId.id
  if (rawId.startsWith(ANNOTATION_URN_PREFIX)) {
    return rawId.slice(ANNOTATION_URN_PREFIX.length)
  }
  return rawId
}

export function normalizeQuote(value: string, maxChars = 400): string {
  return value.replace(/\s+/g, ' ').trim().slice(0, maxChars)
}

function clamp01(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.min(1, Math.max(0, value))
}

export function parseSvgRects(svg: string): BBox[] {
  const header = SVG_HEADER_RE.exec(svg.trim())
  if (!header) {
    return []
  }
  const inner = header[1]
  const boxes: BBox[] = []
  let consumed = 0
  SVG_RECT_RE.lastIndex = 0
  let match = SVG_RECT_RE.exec(inner)
  while (match) {
    if (match.index !== consumed) {
      return []
    }
    consumed = match.index + match[0].length
    const x = Number(match[1]) / 1000
    const y = Number(match[2]) / 1000
    const w = Number(match[3]) / 1000
    const h = Number(match[4]) / 1000
    const x1 = clamp01(x)
    const y1 = clamp01(y)
    const x2 = clamp01(x + w)
    const y2 = clamp01(y + h)
    if (x2 > x1 && y2 > y1) {
      boxes.push([x1, y1, x2, y2])
    }
    match = SVG_RECT_RE.exec(inner)
  }
  if (consumed !== inner.length) {
    return []
  }
  return boxes
}

export function buildSvgSelectorValue(bboxes: BBox[]): string | null {
  const rects: string[] = []
  for (const box of bboxes) {
    const x1 = clamp01(Math.min(box[0], box[2]))
    const y1 = clamp01(Math.min(box[1], box[3]))
    const x2 = clamp01(Math.max(box[0], box[2]))
    const y2 = clamp01(Math.max(box[1], box[3]))
    if (x2 <= x1 || y2 <= y1) {
      continue
    }
    const x = Math.min(999, Math.round(x1 * 1000))
    const y = Math.min(999, Math.round(y1 * 1000))
    const w = Math.max(1, Math.min(1000 - x, Math.round((x2 - x1) * 1000)))
    const h = Math.max(1, Math.min(1000 - y, Math.round((y2 - y1) * 1000)))
    rects.push(`<rect x='${x}' y='${y}' width='${w}' height='${h}'/>`)
  }
  if (rects.length === 0) {
    return null
  }
  return `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 1000' preserveAspectRatio='none'>${rects.join('')}</svg>`
}

export function parseAnnotation(annotation: Annotation): ParsedAnnotation {
  const selectors: AnnotationSelector[] = Array.isArray(annotation.target?.selector)
    ? annotation.target.selector
    : []

  let page: number | null = null
  let lineStart: number | null = null
  let lineEnd: number | null = null
  let cfi: string | null = null
  let bboxes: BBox[] = []
  let quote = ''
  let prefix = ''
  let suffix = ''

  for (const selector of selectors) {
    if (selector.type === 'FragmentSelector') {
      const pageMatch = PAGE_FRAGMENT_RE.exec(selector.value)
      const mdMatch = MD_FRAGMENT_RE.exec(selector.value)
      if (pageMatch) {
        page = Number(pageMatch[1])
      } else if (mdMatch) {
        page = Number(mdMatch[1])
        if (mdMatch[2] && mdMatch[3]) {
          lineStart = Number(mdMatch[2])
          lineEnd = Number(mdMatch[3])
        }
      } else if (selector.value.startsWith('epubcfi(')) {
        cfi = selector.value
      }
    } else if (selector.type === 'SVGSelector') {
      const parsed = parseSvgRects(selector.value)
      if (parsed.length > 0) {
        bboxes = parsed
      }
    } else if (selector.type === 'TextQuoteSelector') {
      quote = selector.exact ?? ''
      prefix = selector.prefix ?? ''
      suffix = selector.suffix ?? ''
    }
  }

  const note = (annotation.body ?? [])
    .filter((entry) => entry.type === 'TextualBody' && entry.value.trim())
    .map((entry) => entry.value.trim())
    .join('\n\n')

  return {
    id: annotation.id,
    storageId: annotationStorageId(annotation),
    motivation: annotation.motivation || 'highlighting',
    page,
    lineStart,
    lineEnd,
    cfi,
    bboxes,
    quote,
    prefix,
    suffix,
    note,
    created: annotation.created ?? '',
    modified: annotation.modified ?? annotation.created ?? '',
    raw: annotation,
  }
}

export function sortAnnotations(items: ParsedAnnotation[]): ParsedAnnotation[] {
  return [...items].sort((left, right) => {
    const leftPage = left.page ?? Number.MAX_SAFE_INTEGER
    const rightPage = right.page ?? Number.MAX_SAFE_INTEGER
    if (leftPage !== rightPage) {
      return leftPage - rightPage
    }
    const leftTop = left.bboxes.length > 0 ? Math.min(...left.bboxes.map((box) => box[1])) : 1
    const rightTop = right.bboxes.length > 0 ? Math.min(...right.bboxes.map((box) => box[1])) : 1
    if (Math.abs(leftTop - rightTop) > 0.002) {
      return leftTop - rightTop
    }
    return left.created.localeCompare(right.created)
  })
}

export function buildPdfAnnotationPayload(input: {
  docId: string
  page: number
  bboxes: BBox[]
  quote: string
  prefix?: string
  suffix?: string
  note?: string
  motivation?: AnnotationMotivation
}): Record<string, unknown> {
  const exact = normalizeQuote(input.quote, 2000)
  const selectors: AnnotationSelector[] = [
    {
      type: 'FragmentSelector',
      conformsTo: PDF_FRAGMENT_CONFORMS_TO,
      value: `page=${Math.max(1, Math.round(input.page))}`,
    },
  ]
  const svgValue = buildSvgSelectorValue(input.bboxes)
  if (svgValue) {
    selectors.push({ type: 'SVGSelector', value: svgValue })
  }
  selectors.push({
    type: 'TextQuoteSelector',
    exact,
    prefix: normalizeQuote(input.prefix ?? '', 120),
    suffix: normalizeQuote(input.suffix ?? '', 120),
  })

  const trimmedNote = input.note?.trim() ?? ''
  const payload: Record<string, unknown> = {
    motivation: input.motivation ?? (trimmedNote ? 'commenting' : 'highlighting'),
    target: {
      source: input.docId,
      selector: selectors,
    },
  }
  if (trimmedNote) {
    payload.body = trimmedNote
  }
  return payload
}

export function buildEpubAnnotationPayload(input: {
  docId: string
  cfi: string
  quote: string
  prefix?: string
  suffix?: string
  note?: string
  motivation?: AnnotationMotivation
}): Record<string, unknown> {
  const exact = normalizeQuote(input.quote, 2000)
  const trimmedNote = input.note?.trim() ?? ''
  const payload: Record<string, unknown> = {
    motivation: input.motivation ?? (trimmedNote ? 'commenting' : 'highlighting'),
    target: {
      source: input.docId,
      selector: [
        {
          type: 'FragmentSelector',
          conformsTo: EPUB_CFI_CONFORMS_TO,
          value: input.cfi,
        },
        {
          type: 'TextQuoteSelector',
          exact,
          prefix: normalizeQuote(input.prefix ?? '', 120),
          suffix: normalizeQuote(input.suffix ?? '', 120),
        },
      ],
    },
  }
  if (trimmedNote) {
    payload.body = trimmedNote
  }
  return payload
}

export function buildMarkdownAnnotationPayload(input: {
  docId: string
  section: number
  lineStart?: number | null
  lineEnd?: number | null
  quote: string
  prefix?: string
  suffix?: string
  note?: string
  motivation?: AnnotationMotivation
}): Record<string, unknown> {
  const exact = normalizeQuote(input.quote, 2000)
  const sec = Math.max(1, Math.round(input.section))
  const value =
    input.lineStart && input.lineEnd && input.lineEnd >= input.lineStart
      ? `section=${sec};line=${input.lineStart}-${input.lineEnd}`
      : `section=${sec}`
  const trimmedNote = input.note?.trim() ?? ''
  const payload: Record<string, unknown> = {
    motivation: input.motivation ?? (trimmedNote ? 'commenting' : 'highlighting'),
    target: {
      source: input.docId,
      selector: [
        {
          type: 'FragmentSelector',
          conformsTo: MD_SECTION_CONFORMS_TO,
          value,
        },
        {
          type: 'TextQuoteSelector',
          exact,
          prefix: normalizeQuote(input.prefix ?? '', 120),
          suffix: normalizeQuote(input.suffix ?? '', 120),
        },
      ],
    },
  }
  if (trimmedNote) {
    payload.body = trimmedNote
  }
  return payload
}

export function buildAnnotationPayloadFromChunk(
  chunk: Chunk,
  format: DocumentFormat,
  note?: string,
): Record<string, unknown> | null {
  const quote = normalizeQuote(chunk.text, 400)
  if (!quote) {
    return null
  }
  if (format === 'epub') {
    if (!chunk.cfi) {
      return null
    }
    return buildEpubAnnotationPayload({
      docId: chunk.doc_id,
      cfi: chunk.cfi,
      quote,
      note,
    })
  }
  if (chunk.page < 1) {
    return null
  }
  if (format === 'md') {
    return buildMarkdownAnnotationPayload({
      docId: chunk.doc_id,
      section: chunk.page,
      quote,
      note,
    })
  }
  return buildPdfAnnotationPayload({
    docId: chunk.doc_id,
    page: chunk.page,
    bboxes: chunk.bboxes,
    quote,
    note,
  })
}

export function annotationToChunk(parsed: ParsedAnnotation, doc: DocumentMeta): Chunk | null {
  if (doc.format === 'epub') {
    if (!parsed.cfi) {
      return null
    }
    return {
      id: `ann_${parsed.storageId}`,
      doc_id: doc.id,
      doc_name: doc.name,
      page: parsed.page ?? 1,
      text: parsed.quote,
      bboxes: [],
      cfi: parsed.cfi,
    }
  }
  if (parsed.page === null || parsed.page < 1) {
    return null
  }
  if (doc.format === 'md') {
    return {
      id: `ann_${parsed.storageId}`,
      doc_id: doc.id,
      doc_name: doc.name,
      page: parsed.page,
      text: parsed.quote,
      bboxes: [],
    }
  }
  return {
    id: `ann_${parsed.storageId}`,
    doc_id: doc.id,
    doc_name: doc.name,
    page: parsed.page,
    text: parsed.quote,
    bboxes: parsed.bboxes.length > 0 ? parsed.bboxes : [[0.06, 0.06, 0.94, 0.14]],
  }
}

export function buildCardDraftFromAnnotation(
  parsed: ParsedAnnotation,
  doc: DocumentMeta,
): { front: string; back: string; source: CardSource } {
  const location =
    parsed.page && doc.format === 'pdf'
      ? `《${doc.name}》第 ${parsed.page} 页`
      : parsed.page && doc.format === 'md'
        ? `《${doc.name}》第 ${parsed.page} 节`
        : `《${doc.name}》`
  const shortQuote = parsed.quote.length > 60 ? `${parsed.quote.slice(0, 60).trimEnd()}…` : parsed.quote
  const front = parsed.note
    ? `${location}：${parsed.note.split('\n')[0].slice(0, 120)}`
    : `回顾 ${location} 的标注要点：${shortQuote}`
  const back = parsed.note
    ? `原文摘录：\n${parsed.quote}\n\n笔记：\n${parsed.note}`
    : parsed.quote
  const source: CardSource = {
    doc_id: doc.id,
    doc_name: doc.name,
    page: parsed.page,
    quote: parsed.quote.slice(0, 240),
  }
  return { front, back, source }
}
