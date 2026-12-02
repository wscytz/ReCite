import { afterEach, describe, expect, it, vi } from 'vitest'
import { repairDiagram } from './api'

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
