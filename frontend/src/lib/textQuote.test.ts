import { describe, expect, it } from 'vitest'
import { findQuoteOffsets } from './textQuote'

describe('findQuoteOffsets', () => {
  it('matches quotes across collapsed newlines and multiple spaces', () => {
    const raw = '  第一章\n  潮池  是观察\n海洋的小窗口。 '
    const span = findQuoteOffsets(raw, { exact: '潮池 是观察 海洋的小窗口。' })
    expect(span).not.toBeNull()
    expect(raw.slice(span!.start, span!.end)).toBe('潮池  是观察\n海洋的小窗口。')
  })

  it('disambiguates repeated occurrences using prefix and suffix', () => {
    const raw = '第一段提到梯度消失在深层网络中常见。第二段说明梯度消失可以通过残差连接缓解。'
    const first = findQuoteOffsets(raw, {
      exact: '梯度消失',
      prefix: '第一段提到',
      suffix: '在深层网络',
    })
    const second = findQuoteOffsets(raw, {
      exact: '梯度消失',
      prefix: '第二段说明',
      suffix: '可以通过残差',
    })
    expect(first).not.toBeNull()
    expect(second).not.toBeNull()
    expect(first!.start).toBeLessThan(second!.start)
    expect(raw.slice(second!.start, second!.end)).toBe('梯度消失')
    expect(raw.slice(second!.start - 5, second!.start)).toBe('第二段说明')
  })

  it('falls back to a leading 36-char prefix when a long quote slightly diverges at the tail', () => {
    const raw =
      '任何一个有源二端线性网络都可用一个电动势为E的理想电压源和内阻串联的电源来等效代替，这就是戴维宁定理的核心内容。'
    const span = findQuoteOffsets(raw, {
      exact: '任何一个有源二端线性网络都可用一个电动势为E的理想电压源和内阻串联的电源来等效代替（修订版末尾略有差异）',
    })
    expect(span).not.toBeNull()
    expect(raw.slice(span!.start, span!.end)).toBe(
      '任何一个有源二端线性网络都可用一个电动势为E的理想电压源和内阻串联的电源',
    )
  })

  it('returns null on empty or missing quotes', () => {
    expect(findQuoteOffsets('hello world', { exact: '' })).toBeNull()
    expect(findQuoteOffsets('hello world', { exact: 'not present' })).toBeNull()
  })
})
