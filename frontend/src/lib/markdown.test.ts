import { describe, expect, it } from 'vitest'
import { citationKeyFromHref, prepareMarkdown } from './markdown'

describe('prepareMarkdown', () => {
  it('turns [cN] into citation links and keeps trailing punctuation', () => {
    expect(prepareMarkdown('候鸟会迁徙[c1]。', false)).toContain(
      '[c1。](#cite-c1)',
    )
  })

  it('only supports c1-c6', () => {
    expect(prepareMarkdown('bad [c7]', false)).toBe('bad [c7]')
  })

  it('normalizes fullwidth citation brackets', () => {
    expect(prepareMarkdown('结论［c3］。', false)).toContain('[c3。](#cite-c3)')
    expect(prepareMarkdown('依据［C2］，继续。', false)).toContain('[c2，](#cite-c2)')
  })

  it('does not rewrite citations inside code fences or inline code', () => {
    const fenced = prepareMarkdown('正文 [c1]\n```md\n示例 [c1]\n```', false)
    expect(fenced).toContain('[c1](#cite-c1)')
    expect(fenced).toContain('示例 [c1]')
    expect(fenced).not.toContain('示例 [c1](#cite-c1)')

    const inline = prepareMarkdown('正文 [c1]，写法 `[c1]`。', false)
    expect(inline).toContain('`[c1]`')
  })

  it('hides an unfinished fullwidth citation while streaming', () => {
    expect(prepareMarkdown('依据［c', true)).toBe('依据')
    expect(prepareMarkdown('依据［c3', true)).toBe('依据')
  })

  it('hides a partial citation while streaming', () => {
    expect(prepareMarkdown('依据[c', true)).toBe('依据')
  })

  it('replaces an unclosed fence with a language-specific placeholder', () => {
    const artifact = prepareMarkdown('前文\n```artifact\n<div>', true)
    expect(artifact).toContain('（交互实验生成中…）')
    expect(artifact).not.toContain('```artifact')

    expect(prepareMarkdown('前文\n```chart\n{}', true)).toContain(
      '（组件生成中…）',
    )
    expect(prepareMarkdown('前文\n```mermaid\nflowchart TD', true)).toContain(
      '（图表生成中…）',
    )
  })

  it('leaves a closed fence alone while streaming', () => {
    const text = '```chart\n{"type":"bar"}\n```'
    expect(prepareMarkdown(text, true)).toContain('```chart')
  })
})

describe('citationKeyFromHref', () => {
  it('parses citation links case-insensitively', () => {
    expect(citationKeyFromHref('#cite-c1')).toBe('c1')
    expect(citationKeyFromHref('#cite-C3')).toBe('c3')
  })

  it('rejects other links', () => {
    expect(citationKeyFromHref('#cite-c7')).toBeNull()
    expect(citationKeyFromHref(undefined)).toBeNull()
    expect(citationKeyFromHref('https://example.com')).toBeNull()
  })
})
