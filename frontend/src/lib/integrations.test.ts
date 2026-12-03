import { describe, expect, it } from 'vitest'
import {
  filterZoteroItems,
  isValidZoteroKey,
  zoteroOpenPdfUrl,
  zoteroUrlForDocument,
} from './integrations'
import type { DocumentMeta, ZoteroAttachmentItem } from '../types'

const baseDoc: DocumentMeta = {
  id: 'doc123456789',
  name: 'paper.pdf',
  kind: 'reference',
  format: 'pdf',
  pages: 10,
  chunk_count: 20,
  size: 1024,
  created_at: '2026-12-03T00:00:00Z',
  status: 'ready',
  error: null,
  parser: 'pymupdf',
  index_state: 'fts',
  external_source: {
    provider: 'zotero',
    attachment_key: 'AB12CD34',
    parent_key: 'PAR99999',
    link_mode: 'linked_file',
  },
}

describe('Zotero integration helpers', () => {
  it('builds zotero://open-pdf links using attachmentKey and validates keys strictly', () => {
    expect(isValidZoteroKey('AB12CD34')).toBe(true)
    expect(isValidZoteroKey('javascript:alert(1)')).toBe(false)
    expect(zoteroOpenPdfUrl('AB12CD34')).toBe('zotero://open-pdf/library/items/AB12CD34')
    expect(zoteroOpenPdfUrl('AB12CD34', 5)).toBe('zotero://open-pdf/library/items/AB12CD34?page=5')
    expect(zoteroOpenPdfUrl('AB12CD34', 0)).toBe('zotero://open-pdf/library/items/AB12CD34')
    expect(zoteroOpenPdfUrl('bad/key')).toBeNull()
  })

  it('derives deep link only for Zotero PDFs using attachment_key, not parent_key', () => {
    expect(zoteroUrlForDocument(baseDoc, 4)).toBe(
      'zotero://open-pdf/library/items/AB12CD34?page=4',
    )
    expect(zoteroUrlForDocument({ ...baseDoc, format: 'epub' }, 1)).toBeNull()
    expect(zoteroUrlForDocument({ ...baseDoc, external_source: null }, 1)).toBeNull()
  })
})


function zoteroItem(over: Partial<ZoteroAttachmentItem>): ZoteroAttachmentItem {
  return {
    attachment_key: 'ATT00001',
    parent_key: 'PAR00001',
    title: 'Untitled',
    filename: 'a.pdf',
    link_mode: 'imported_url',
    format: 'pdf',
    content_type: 'application/pdf',
    resolvable: true,
    error: null,
    zotero_url: null,
    already_imported_doc_id: null,
    ...over,
  }
}

describe('Zotero dialog filtering', () => {
  const attention = zoteroItem({
    attachment_key: 'URLPDF01',
    title: 'Attention Is All You Need',
    filename: 'attention.pdf',
  })
  const birds = zoteroItem({
    attachment_key: 'STRPDF01',
    title: 'Urban Birdwatching Notes',
    filename: 'birds.pdf',
  })

  it('keeps server search results that matched by author or year', () => {
    // Enter-search "Vaswani" returns this item from the API; the title/filename
    // do not contain the term, so it must not be filtered out again.
    expect(filterZoteroItems([attention], 'Vaswani', 'Vaswani')).toEqual([attention])
    expect(filterZoteroItems([attention], ' vaswani ', 'Vaswani')).toEqual([attention])
  })

  it('filters the loaded list while the input differs from the applied query', () => {
    expect(filterZoteroItems([attention, birds], 'bird', '')).toEqual([birds])
    expect(filterZoteroItems([attention, birds], 'STRPDF', '')).toEqual([birds])
  })

  it('returns the loaded list when the input is empty', () => {
    expect(filterZoteroItems([attention, birds], '', 'Vaswani')).toEqual([attention, birds])
  })
})
