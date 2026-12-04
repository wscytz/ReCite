import { describe, expect, it } from 'vitest'
import {
  buildCardFromMarginNote,
  collectSectionSubtree,
  formatMarginNoteForPin,
  suggestMarkdownNoteTitle,
} from './markdownDoc'
import type { DocumentMeta, ExplainResponse, MarkdownSection } from '../types'

const SECTIONS: MarkdownSection[] = [
  {
    section: 1,
    level: 1,
    title: '模拟赛',
    breadcrumb: '模拟赛',
    line_start: 1,
    line_end: 3,
    markdown: '# 模拟赛\n\n须知',
  },
  {
    section: 2,
    level: 2,
    title: 'T1 查询数据',
    breadcrumb: '模拟赛 > T1 查询数据',
    line_start: 5,
    line_end: 6,
    markdown: '## T1 查询数据\n\n**难度**：L1',
  },
  {
    section: 3,
    level: 3,
    title: '题目描述',
    breadcrumb: '模拟赛 > T1 查询数据 > 题目描述',
    line_start: 8,
    line_end: 10,
    markdown: '### 题目描述\n\n支持插入、删除和最近元素查询。',
  },
  {
    section: 4,
    level: 3,
    title: '样例输入',
    breadcrumb: '模拟赛 > T1 查询数据 > 样例输入',
    line_start: 12,
    line_end: 16,
    markdown: '### 样例输入\n\n```\n3\n1 5\n```',
  },
  {
    section: 5,
    level: 2,
    title: 'T2 加密解密',
    breadcrumb: '模拟赛 > T2 加密解密',
    line_start: 18,
    line_end: 20,
    markdown: '## T2 加密解密\n\n循环移位。',
  },
]

describe('collectSectionSubtree', () => {
  it('collects descendant subsections for a parent problem heading without crossing siblings', () => {
    const sub = collectSectionSubtree(SECTIONS, 2)
    expect(sub).not.toBeNull()
    expect(sub?.childCount).toBe(2)
    expect(sub?.lineStart).toBe(5)
    expect(sub?.lineEnd).toBe(16)
    expect(sub?.markdown).toContain('题目描述')
    expect(sub?.markdown).toContain('样例输入')
    expect(sub?.markdown).not.toContain('T2 加密解密')
  })

  it('returns only the leaf section when it has no deeper children', () => {
    const sub = collectSectionSubtree(SECTIONS, 3)
    expect(sub?.childCount).toBe(0)
    expect(sub?.markdown).toContain('最近元素查询')
    expect(sub?.markdown).not.toContain('样例输入')
  })
})

describe('margin note formatting and card drafts', () => {
  const sampleResult: ExplainResponse = {
    mode: 'hint',
    verdict: null,
    summary: '使用有序集合维护动态前驱后继。',
    layers: [
      { title: '第 1 层 · 切入提示', body: '考虑能维护有序性且支持二分查找的 STL 容器。' },
      { title: '第 2 层 · 关键推导', body: 'multiset 配合 lower_bound 比较前后相邻元素。' },
    ],
    caveats: ['erase(x) 会删掉全部相等值，删单个必须传迭代器。'],
    check_question: '为什么 multiset.erase(x) 会出错？',
    citations: {},
    compared_docs: [],
  }

  it('respects revealedLayers when pinning progressive hints', () => {
    const layer1Only = formatMarginNoteForPin(sampleResult, 1)
    expect(layer1Only).toContain('切入提示')
    expect(layer1Only).not.toContain('关键推导')
    expect(layer1Only).toContain('自测问题：')

    const both = formatMarginNoteForPin(sampleResult, 2)
    expect(both).toContain('关键推导')
  })

  it('builds a pending review card using the check question when present', () => {
    const doc: DocumentMeta = {
      id: 'a1b2c3d4e5f6',
      name: '模拟赛.md',
      kind: 'reference',
      format: 'md',
      pages: 5,
      chunk_count: 5,
      size: 512,
      created_at: '2026-12-04T00:00:00Z',
      status: 'ready',
      error: null,
      parser: 'markdown',
      index_state: 'fts',
    }
    const card = buildCardFromMarginNote({
      doc,
      section: 2,
      heading: '模拟赛 > T1 查询数据',
      quote: '支持插入、删除和最近元素查询',
      result: sampleResult,
      revealedLayers: 2,
    })
    expect(card.front).toContain('T1 查询数据')
    expect(card.front).toContain('multiset.erase(x)')
    expect(card.source.doc_id).toBe(doc.id)
    expect(card.source.page).toBe(2)
  })

  it('extracts a clean .md title from heading, leading bold phrase or question', () => {
    expect(suggestMarkdownNoteTitle('什么是差分？', '# 差分与前缀和速通\n正文')).toBe(
      '差分与前缀和速通.md',
    )
    expect(suggestMarkdownNoteTitle('温克尔曼提出了哪个主张？', '**“高贵的单纯、静穆的伟大”** 是他提出的。')).toBe(
      '“高贵的单纯、静穆的伟大”.md',
    )
    expect(suggestMarkdownNoteTitle('帮我总结 / 对比 A:B？', '正文内容')).toBe('帮我总结 对比 A B.md')
  })
})
