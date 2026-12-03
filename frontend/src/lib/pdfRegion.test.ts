import { describe, expect, it } from 'vitest'
import { extractRegionFromTextBoxes, joinPdfTokens } from './pdfRegion'
import type { PdfTextBox } from './pdfRegion'

describe('pdfRegion helpers', () => {
  it('joins CJK without spurious spaces while keeping Latin word spacing', () => {
    expect(joinPdfTokens(['欧姆', '定律', 'U', '=', 'RI', '成立'])).toBe('欧姆定律U = RI成立')
    expect(joinPdfTokens(['gradient', 'vanishing', 'problem'])).toBe('gradient vanishing problem')
  })

  it('extracts intersecting text boxes into crisp line bboxes without merging columns', () => {
    const boxes: PdfTextBox[] = [
      { str: '前文内容', bbox: [0.08, 0.1, 0.25, 0.12] },
      { str: '欧姆', bbox: [0.08, 0.2, 0.16, 0.225] },
      { str: '定律', bbox: [0.165, 0.2, 0.25, 0.225] },
      { str: '右栏无关文字', bbox: [0.55, 0.2, 0.85, 0.225] },
      { str: '电压与电流成正比', bbox: [0.08, 0.235, 0.36, 0.26] },
      { str: '后续说明', bbox: [0.08, 0.3, 0.28, 0.32] },
    ]

    const extracted = extractRegionFromTextBoxes(boxes, [0.07, 0.19, 0.4, 0.27])
    expect(extracted.quote).toBe('欧姆定律电压与电流成正比')
    expect(extracted.prefix).toContain('前文内容')
    expect(extracted.suffix).toContain('后续说明')
    expect(extracted.bboxes).toHaveLength(2)
    expect(extracted.bboxes[0]).toEqual([0.08, 0.2, 0.25, 0.225])
    expect(extracted.bboxes[1]).toEqual([0.08, 0.235, 0.36, 0.26])
  })

  it('falls back to the dragged bbox when no text layer exists in the selection', () => {
    const extracted = extractRegionFromTextBoxes([], [0.2, 0.3, 0.5, 0.4])
    expect(extracted.quote).toBe('')
    expect(extracted.bboxes).toEqual([[0.2, 0.3, 0.5, 0.4]])
  })
})
