import { describe, expect, it } from 'vitest'
import { formatClock, turnAt } from './podcast'
import type { PodcastTurn } from '../types'

const timeline: PodcastTurn[] = [
  { index: 0, speaker: 'A', text: '一', start_ms: 0, end_ms: 1000 },
  { index: 1, speaker: 'B', text: '二', start_ms: 1400, end_ms: 2400 },
  { index: 2, speaker: 'A', text: '三', start_ms: 2800, end_ms: 3800 },
]

describe('podcast timeline', () => {
  it('keeps the previous line highlighted during a pause', () => {
    expect(turnAt(timeline, 0)).toBe(0)
    expect(turnAt(timeline, 999)).toBe(0)
    expect(turnAt(timeline, 1200)).toBe(0)
    expect(turnAt(timeline, 1400)).toBe(1)
    expect(turnAt(timeline, 3000)).toBe(2)
    expect(turnAt(timeline, 9999)).toBe(2)
  })

  it('handles an empty timeline and formats clock values', () => {
    expect(turnAt([], 1000)).toBeNull()
    expect(formatClock(0)).toBe('0:00')
    expect(formatClock(65_000)).toBe('1:05')
    expect(formatClock(3_600_000)).toBe('60:00')
  })
})
