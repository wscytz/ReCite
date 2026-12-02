import { describe, expect, it } from 'vitest'
import { buildBoardSeed, excerpt } from './board'
import type { ChatMessage, Chunk } from '../types'

function chunk(page: number): Chunk {
  return {
    id: `aaaaaaaaaaaa_p${page}_0`,
    doc_id: 'aaaaaaaaaaaa',
    doc_name: '资料.pdf',
    page,
    text: `第 ${page} 页的原文片段，包含梯度与反向传播。`,
    bboxes: [],
  }
}

function message(content: string, citations: Record<string, Chunk> = {}): ChatMessage {
  return {
    id: 'm1',
    role: 'assistant',
    content,
    citations,
    streaming: false,
  }
}

describe('buildBoardSeed', () => {
  it('strips fenced blocks and clamps long excerpts', () => {
    expect(excerpt('前言\n```mermaid\ngraph TD\n```\n后文', 100)).toBe('前言 后文')
    const long = excerpt('字'.repeat(700), 600)
    expect(long).toHaveLength(601)
    expect(long.endsWith('…')).toBe(true)
  })

  it('creates one concept node plus one source node per citation', () => {
    const seed = buildBoardSeed(
      message('根据资料 [c1][c2]，梯度会消失。```chart\n{"type":"bar"}\n```', {
        c1: chunk(5),
        c2: chunk(6),
      }),
    )
    expect(seed.title).toBe('回答概念图')
    expect(seed.nodes.map((node) => node.id)).toEqual(['concept', 'source-c1', 'source-c2'])
    expect(seed.nodes[0].data.text).toBe('根据资料 [c1][c2]，梯度会消失。')
    expect(seed.nodes[1].data).toMatchObject({
      chunk_id: 'aaaaaaaaaaaa_p5_0',
      doc_id: 'aaaaaaaaaaaa',
      doc_name: '资料.pdf',
      page: 5,
    })
    expect(seed.edges).toEqual([
      { id: 'edge-c1', source: 'source-c1', target: 'concept' },
      { id: 'edge-c2', source: 'source-c2', target: 'concept' },
    ])
    for (const node of seed.nodes) {
      expect(Number.isFinite(node.position.x)).toBe(true)
      expect(Number.isFinite(node.position.y)).toBe(true)
    }
  })

  it('caps citations at eight and handles an answer without sources', () => {
    const citations = Object.fromEntries(
      Array.from({ length: 12 }, (_, index) => [`c${index + 1}`, chunk(index + 1)]),
    )
    const seed = buildBoardSeed(message('正文', citations))
    expect(seed.nodes.filter((node) => node.type === 'source')).toHaveLength(8)
    expect(seed.edges).toHaveLength(8)

    const bare = buildBoardSeed(message('', {}))
    expect(bare.nodes).toHaveLength(1)
    expect(bare.nodes[0].data.text).toContain('没有可用的文字内容')
    expect(bare.edges).toEqual([])
  })
})
