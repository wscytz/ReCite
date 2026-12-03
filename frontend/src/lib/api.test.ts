import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  importZoteroItem,
  pushCardsToAnki,
  repairDiagram,
  searchLibrary,
  updateAnnotation,
} from './api'

const settings = {
  baseUrl: '',
  apiKey: '',
  model: '',
  lightModel: '',
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('repairDiagram', () => {
  it('passes a successful repair through', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => ({ repaired: 'flowchart TD' }),
      })) as unknown as typeof fetch,
    )

    await expect(repairDiagram('mermaid', 'bad', 'err', settings)).resolves.toEqual({
      repaired: 'flowchart TD',
      error: null,
    })
  })

  it('surfaces the backend detail on a 400', async () => {
    const detail = '未配置模型：请在 backend/.env 设置 OPENAI_API_KEY / OPENAI_BASE_URL。'
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: false,
        status: 400,
        json: async () => ({ detail }),
      })) as unknown as typeof fetch,
    )

    await expect(repairDiagram('mermaid', 'bad', 'err', settings)).resolves.toEqual({
      repaired: null,
      error: detail,
    })
  })

  it('keeps a status fallback when the error body is not JSON', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: false,
        status: 502,
        json: async () => {
          throw new Error('not json')
        },
      })) as unknown as typeof fetch,
    )

    await expect(repairDiagram('mermaid', 'bad', 'err', settings)).resolves.toEqual({
      repaired: null,
      error: 'HTTP 502',
    })
  })
})

describe('searchLibrary and updateAnnotation', () => {
  it('encodes search query and scoped doc_ids', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ query: '候鸟', results: [] }),
    }))
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch)

    const result = await searchLibrary('候鸟', { docIds: ['docA', 'docB'], limit: 10 })
    expect(result).toEqual({ query: '候鸟', results: [] })
    const calledUrl = String((fetchMock.mock.calls[0] as unknown[])[0])
    expect(calledUrl).toContain('/api/search?')
    expect(calledUrl).toContain('q=%E5%80%99%E9%B8%9F')
    expect(calledUrl).toContain('doc_ids=docA')
    expect(calledUrl).toContain('doc_ids=docB')
    expect(calledUrl).toContain('limit=10')
  })

  it('sends PATCH for annotation body updates', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        annotation: {
          id: 'urn:justasimple-reader:annotation:a1',
          motivation: 'commenting',
          target: { selector: [] },
          body: [{ type: 'TextualBody', purpose: 'commenting', value: '已更新' }],
        },
      }),
    }))
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch)

    const updated = await updateAnnotation('docA', 'a1', { body: '已更新' })
    expect(updated.body?.[0]?.value).toBe('已更新')
    const [calledUrl, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(calledUrl).toBe('/api/documents/docA/annotations/a1')
    expect(init.method).toBe('PATCH')
  })

  it('posts Zotero attachment import and AnkiConnect manual push payloads', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes('/zotero/import')) {
        return {
          ok: true,
          status: 201,
          json: async () => ({ document: { id: 'doc1', name: 'paper.pdf' }, already_imported: false }),
        }
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ deck: 'Default', created: 2, updated: 1, skipped: 0, failed: 0, errors: [] }),
      }
    })
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch)

    const imported = await importZoteroItem('AB12CD34', 'reference')
    expect(imported.already_imported).toBe(false)
    expect(imported.document.id).toBe('doc1')

    const pushed = await pushCardsToAnki({ deck_name: 'Default', status: 'active' })
    expect(pushed.created).toBe(2)
    expect(pushed.updated).toBe(1)
  })
})

