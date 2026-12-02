import { describe, expect, it } from 'vitest'
import { buildMarkdownCard, citedKeysInAnswer } from './export'
import type { Chunk } from '../types'

function chunk(page: number): Chunk {
  return {
    id: `aaaaaaaaaaaa_p${page}_0`,
    doc_id: 'aaaaaaaaaaaa',
    doc_name: '资料.pdf',
    page,
    text: `第 ${page} 页的原文片段。`,
    bboxes: [],
  }
}

describe('citedKeysInAnswer', () => {
  it('accepts fullwidth citation brackets', () => {
    expect(citedKeysInAnswer('结论［c1］，补充［C3］。')).toEqual(['c1', 'c3'])
  })

  it('keeps only the first occurrence and valid range', () => {
    expect(citedKeysInAnswer('[c2][c2][c7]')).toEqual(['c2'])
  })
})

describe('buildMarkdownCard', () => {
  it('includes sources for fullwidth citations', () => {
    const card = buildMarkdownCard('问题？', '结论［c2］。', { c2: chunk(5) })
    expect(card).toContain('结论[c2]')
    expect(card).toContain('资料.pdf')
    expect(card).toContain('第 5 页')
    expect(card).not.toContain('本次回答未标注引用')
  })

  it('leaves the no-citation message for an answer without sources', () => {
    const card = buildMarkdownCard('问题？', '没有引用。', {})
    expect(card).toContain('本次回答未标注引用。')
  })
})
