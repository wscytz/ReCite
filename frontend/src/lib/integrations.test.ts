import { describe, expect, it } from 'vitest'
import { isValidZoteroKey, zoteroOpenPdfUrl, zoteroUrlForDocument } from './integrations'
import type { DocumentMeta } from '../types'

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
