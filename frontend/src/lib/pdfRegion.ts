import * as pdfjs from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import type { BBox } from '../types'

export interface PdfTextBox {
  str: string
  bbox: BBox
  hasEOL?: boolean
}

export interface ExtractedRegion {
  quote: string
  prefix: string
  suffix: string
  bboxes: BBox[]
}

export interface PdfOutlineEntry {
  title: string
  page: number
  level: number
}

const CJK_CHAR_RE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u

function clamp01(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.min(1, Math.max(0, value))
}

function overlapArea(a: BBox, b: BBox): number {
  const x = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]))
  const y = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]))
  return x * y
}

function intersectsSelection(item: BBox, selection: BBox): boolean {
  const area = overlapArea(item, selection)
  if (area <= 0) {
    return false
  }
  const itemHeight = Math.max(0.0001, item[3] - item[1])
  const yOverlap = Math.max(0, Math.min(item[3], selection[3]) - Math.max(item[1], selection[1]))
  const itemWidth = Math.max(0.0001, item[2] - item[0])
  const xOverlap = Math.max(0, Math.min(item[2], selection[2]) - Math.max(item[0], selection[0]))
  return yOverlap / itemHeight >= 0.35 && xOverlap / itemWidth >= 0.15
}

export function joinPdfTokens(parts: string[]): string {
  let result = ''
  for (const raw of parts) {
    const piece = raw.replace(/\s+/g, ' ').trim()
    if (!piece) {
      continue
    }
    if (!result) {
      result = piece
      continue
    }
    const prev = result[result.length - 1]
    const next = piece[0]
    if (CJK_CHAR_RE.test(prev) || CJK_CHAR_RE.test(next) || /^[,.;:!?)\]]/.test(next) || /[([{\/-]$/.test(prev)) {
      result += piece
    } else {
      result += ` ${piece}`
    }
  }
  return result.trim()
}

function mergeLineBoxes(items: PdfTextBox[]): BBox[] {
  if (items.length === 0) {
    return []
  }
  const sorted = [...items].sort((a, b) => {
    const aMid = (a.bbox[1] + a.bbox[3]) / 2
    const bMid = (b.bbox[1] + b.bbox[3]) / 2
    const tol = Math.max(0.004, Math.min(a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1]) * 0.6)
    if (Math.abs(aMid - bMid) > tol) {
      return aMid - bMid
    }
    return a.bbox[0] - b.bbox[0]
  })

  const lines: BBox[] = []
  for (const item of sorted) {
    const box = item.bbox
    const last = lines[lines.length - 1]
    if (!last) {
      lines.push([...box])
      continue
    }
    const lastMid = (last[1] + last[3]) / 2
    const curMid = (box[1] + box[3]) / 2
    const lineHeight = Math.max(last[3] - last[1], box[3] - box[1], 0.006)
    // Keep separate columns apart: only merge on the same horizontal band when
    // the horizontal gap is modest (< 12% of page width).
    const gapX = box[0] - last[2]
    if (Math.abs(lastMid - curMid) <= lineHeight * 0.65 && gapX >= -0.02 && gapX <= 0.12) {
      last[0] = Math.min(last[0], box[0])
      last[1] = Math.min(last[1], box[1])
      last[2] = Math.max(last[2], box[2])
      last[3] = Math.max(last[3], box[3])
    } else {
      lines.push([...box])
    }
  }
  return lines
}

export function extractRegionFromTextBoxes(
  boxes: PdfTextBox[],
  selection: BBox,
): ExtractedRegion {
  const selectedIndices: number[] = []
  for (let index = 0; index < boxes.length; index += 1) {
    const item = boxes[index]
    if (!item.str.trim()) {
      continue
    }
    if (intersectsSelection(item.bbox, selection)) {
      selectedIndices.push(index)
    }
  }

  if (selectedIndices.length === 0) {
    return {
      quote: '',
      prefix: '',
      suffix: '',
      bboxes: [selection],
    }
  }

  const matched = selectedIndices.map((index) => boxes[index])
  const firstIndex = selectedIndices[0]
  const lastIndex = selectedIndices[selectedIndices.length - 1]

  const quote = joinPdfTokens(matched.map((item) => item.str))
  const before = joinPdfTokens(
    boxes.slice(Math.max(0, firstIndex - 12), firstIndex).map((item) => item.str),
  )
  const after = joinPdfTokens(
    boxes.slice(lastIndex + 1, Math.min(boxes.length, lastIndex + 13)).map((item) => item.str),
  )

  const lineBBoxes = mergeLineBoxes(matched)
  return {
    quote,
    prefix: before.slice(-48),
    suffix: after.slice(0, 48),
    bboxes: lineBBoxes.length > 0 ? lineBBoxes : [selection],
  }
}

export async function extractPdfRegionText(
  pdf: PDFDocumentProxy,
  pageNumber: number,
  selection: BBox,
): Promise<ExtractedRegion> {
  const page = await pdf.getPage(pageNumber)
  const viewport = page.getViewport({ scale: 1 })
  const content = await page.getTextContent()
  const boxes: PdfTextBox[] = []

  for (const rawItem of content.items) {
    if (!('str' in rawItem) || typeof rawItem.str !== 'string' || !rawItem.str.trim()) {
      continue
    }
    const transform = (rawItem as { transform?: number[] }).transform
    if (!Array.isArray(transform) || transform.length < 6) {
      continue
    }
    const tx = pdfjs.Util.transform(viewport.transform, transform)
    const fontHeight = Math.hypot(tx[2], tx[3]) || Number((rawItem as { height?: number }).height) || 10
    const width = Math.max(1, Number((rawItem as { width?: number }).width) || fontHeight * rawItem.str.length * 0.5)
    const x0 = clamp01(tx[4] / viewport.width)
    const x1 = clamp01((tx[4] + width) / viewport.width)
    const y0 = clamp01((tx[5] - fontHeight * 0.85) / viewport.height)
    const y1 = clamp01((tx[5] + fontHeight * 0.2) / viewport.height)
    if (x1 <= x0 || y1 <= y0) {
      continue
    }
    boxes.push({
      str: rawItem.str,
      bbox: [x0, y0, x1, y1],
      hasEOL: Boolean((rawItem as { hasEOL?: boolean }).hasEOL),
    })
  }

  return extractRegionFromTextBoxes(boxes, selection)
}

interface RawOutlineNode {
  title?: string
  dest?: string | unknown[] | null
  items?: RawOutlineNode[]
}

const MAX_OUTLINE_DEPTH = 4
const MAX_OUTLINE_ITEMS = 500

export async function loadPdfOutline(pdf: PDFDocumentProxy): Promise<PdfOutlineEntry[]> {
  let outline: RawOutlineNode[] | null = null
  try {
    outline = (await pdf.getOutline()) as RawOutlineNode[] | null
  } catch {
    return []
  }
  if (!Array.isArray(outline) || outline.length === 0) {
    return []
  }

  const entries: PdfOutlineEntry[] = []

  const resolvePage = async (dest: RawOutlineNode['dest']): Promise<number | null> => {
    if (!dest) {
      return null
    }
    try {
      const explicit = typeof dest === 'string' ? await pdf.getDestination(dest) : dest
      if (!Array.isArray(explicit) || explicit.length === 0) {
        return null
      }
      const ref = explicit[0]
      if (typeof ref === 'number' && Number.isInteger(ref)) {
        const page = ref + 1
        return page >= 1 && page <= pdf.numPages ? page : null
      }
      if (ref && typeof ref === 'object') {
        const index = await pdf.getPageIndex(ref as Parameters<PDFDocumentProxy['getPageIndex']>[0])
        const page = index + 1
        return page >= 1 && page <= pdf.numPages ? page : null
      }
      return null
    } catch {
      return null
    }
  }

  const walk = async (nodes: RawOutlineNode[], level: number): Promise<void> => {
    if (level > MAX_OUTLINE_DEPTH || entries.length >= MAX_OUTLINE_ITEMS) {
      return
    }
    for (const node of nodes) {
      if (entries.length >= MAX_OUTLINE_ITEMS) {
        break
      }
      const title = String(node.title ?? '').trim()
      if (title) {
        const page = await resolvePage(node.dest)
        if (page !== null) {
          entries.push({ title, page, level })
        }
      }
      if (Array.isArray(node.items) && node.items.length > 0) {
        await walk(node.items, level + 1)
      }
    }
  }

  await walk(outline, 1)
  return entries
}
