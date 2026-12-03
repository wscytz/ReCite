/**
 * W3C TextQuoteSelector fallback matcher for EPUB chapters.
 *
 * When a stored EPUB CFI breaks across layout or edition changes, we still have
 * the redundant TextQuoteSelector (exact + prefix + suffix) saved on every
 * chunk and annotation. This module locates that quote in a chapter Document
 * with whitespace normalization and context disambiguation.
 */

export interface QuoteAnchor {
  exact: string
  prefix?: string
  suffix?: string
}

export interface TextSpan {
  start: number
  end: number
}

function normalizeText(value: string): string {
  return value.replace(/\s+/g, ' ').trim()
}

function buildNormalizedMap(raw: string): { normalized: string; starts: number[]; ends: number[] } {
  let normalized = ''
  const starts: number[] = []
  const ends: number[] = []
  let index = 0

  while (index < raw.length && /\s/.test(raw[index])) {
    index += 1
  }

  while (index < raw.length) {
    if (/\s/.test(raw[index])) {
      const wsStart = index
      while (index < raw.length && /\s/.test(raw[index])) {
        index += 1
      }
      if (index < raw.length) {
        normalized += ' '
        starts.push(wsStart)
        ends.push(index)
      }
    } else {
      normalized += raw[index]
      starts.push(index)
      ends.push(index + 1)
      index += 1
    }
  }

  return { normalized, starts, ends }
}

function commonSuffixLength(a: string, b: string): number {
  let matched = 0
  const limit = Math.min(a.length, b.length)
  while (matched < limit && a[a.length - 1 - matched] === b[b.length - 1 - matched]) {
    matched += 1
  }
  return matched
}

function commonPrefixLength(a: string, b: string): number {
  let matched = 0
  const limit = Math.min(a.length, b.length)
  while (matched < limit && a[matched] === b[matched]) {
    matched += 1
  }
  return matched
}

export function findQuoteOffsets(rawText: string, anchor: QuoteAnchor): TextSpan | null {
  const exact = normalizeText(anchor.exact)
  if (!exact) {
    return null
  }
  const { normalized, starts, ends } = buildNormalizedMap(rawText)
  if (!normalized) {
    return null
  }

  const findAll = (needle: string): number[] => {
    const hits: number[] = []
    let cursor = 0
    while (cursor <= normalized.length - needle.length) {
      const found = normalized.indexOf(needle, cursor)
      if (found === -1) {
        break
      }
      hits.push(found)
      cursor = found + 1
    }
    return hits
  }

  let needle = exact
  let hits = findAll(needle)
  if (hits.length === 0 && exact.length > 36) {
    needle = exact.slice(0, 36).trim()
    if (needle.length >= 8) {
      hits = findAll(needle)
    }
  }
  if (hits.length === 0) {
    return null
  }

  const prefix = normalizeText(anchor.prefix ?? '')
  const suffix = normalizeText(anchor.suffix ?? '')

  let bestPos = hits[0]
  if (hits.length > 1 && (prefix || suffix)) {
    let bestScore = -1
    for (const pos of hits) {
      const before = normalized.slice(Math.max(0, pos - prefix.length - 2), pos).trimEnd()
      const after = normalized
        .slice(pos + needle.length, pos + needle.length + suffix.length + 2)
        .trimStart()
      const score =
        (prefix ? commonSuffixLength(before, prefix) : 0) +
        (suffix ? commonPrefixLength(after, suffix) : 0)
      if (score > bestScore) {
        bestScore = score
        bestPos = pos
      }
    }
  }

  const start = starts[bestPos]
  const end = ends[bestPos + needle.length - 1]
  if (start === undefined || end === undefined || end <= start) {
    return null
  }
  return { start, end }
}

export function findQuoteRange(doc: Document, anchor: QuoteAnchor): Range | null {
  const root = doc.body ?? doc.documentElement
  if (!root || typeof doc.createTreeWalker !== 'function') {
    return null
  }

  const nodes: Array<{ node: Text; start: number; end: number }> = []
  let combined = ''
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let current = walker.nextNode()
  while (current) {
    const textNode = current as Text
    const value = textNode.nodeValue ?? ''
    if (value.length > 0) {
      const start = combined.length
      combined += value
      nodes.push({ node: textNode, start, end: combined.length })
    }
    current = walker.nextNode()
  }

  const span = findQuoteOffsets(combined, anchor)
  if (!span) {
    return null
  }

  const startEntry = nodes.find((entry) => span.start >= entry.start && span.start < entry.end)
  const endEntry = nodes.find((entry) => span.end > entry.start && span.end <= entry.end)
  if (!startEntry || !endEntry) {
    return null
  }

  try {
    const range = doc.createRange()
    range.setStart(startEntry.node, span.start - startEntry.start)
    range.setEnd(endEntry.node, span.end - endEntry.start)
    return range
  } catch {
    return null
  }
}
