import { describe, expect, it } from 'vitest'
import { parseDeclarative } from './declarative'

describe('parseDeclarative', () => {
  it('accepts a valid bar chart', () => {
    const result = parseDeclarative(
      'chart',
      JSON.stringify({
        type: 'bar',
        title: '数量',
        x: ['春', '夏'],
        series: [{ name: '只', data: [1, 2] }],
        yLabel: '只',
      }),
    )
    expect(result.ok).toBe(true)
    if (result.ok && result.kind === 'chart') {
      expect(result.spec.series[0].data).toEqual([1, 2])
    }
  })

  it('rejects mismatched chart lengths', () => {
    const result = parseDeclarative(
      'chart',
      JSON.stringify({
        type: 'bar',
        x: ['a', 'b'],
        series: [{ name: 's', data: [1] }],
      }),
    )
    expect(result.ok).toBe(false)
    if (!result.ok) {
      expect(result.message).toContain('长度必须一致')
    }
  })

  it('rejects a pie with more than one series', () => {
    const result = parseDeclarative(
      'chart',
      JSON.stringify({
        type: 'pie',
        x: ['a', 'b'],
        series: [
          { name: 'one', data: [1, 2] },
          { name: 'two', data: [3, 4] },
        ],
      }),
    )
    expect(result.ok).toBe(false)
  })

  it('checks compare row widths', () => {
    const valid = parseDeclarative(
      'compare',
      JSON.stringify({
        columns: ['维度', 'A', 'B'],
        rows: [['成本', '低', '高']],
      }),
    )
    expect(valid.ok).toBe(true)

    const invalid = parseDeclarative(
      'compare',
      JSON.stringify({ columns: ['维度', 'A'], rows: [['成本', '低', '高']] }),
    )
    expect(invalid.ok).toBe(false)
  })

  it('checks the quiz answer index', () => {
    const valid = parseDeclarative(
      'quiz',
      JSON.stringify({
        question: 'Q',
        options: ['A', 'B'],
        answer: 1,
        explanation: 'E',
      }),
    )
    expect(valid.ok).toBe(true)

    const invalid = parseDeclarative(
      'quiz',
      JSON.stringify({ question: 'Q', options: ['A', 'B'], answer: 2 }),
    )
    expect(invalid.ok).toBe(false)
    if (!invalid.ok) {
      expect(invalid.message).toContain('超出选项范围')
    }
  })

  it('rejects invalid JSON, unknown kinds and extra fields', () => {
    expect(parseDeclarative('quiz', '{not json').ok).toBe(false)
    expect(parseDeclarative('html', '{}').ok).toBe(false)

    const extra = parseDeclarative(
      'quiz',
      JSON.stringify({ question: 'Q', options: ['A', 'B'], answer: 0, extra: 1 }),
    )
    expect(extra.ok).toBe(false)
  })
})
