import type { PodcastTurn } from '../types'

/** The line being spoken at a given audio position; pauses keep the prior line. */
export function turnAt(timeline: PodcastTurn[], positionMs: number): number | null {
  if (timeline.length === 0) {
    return null
  }
  let active = timeline[0].index
  for (const turn of timeline) {
    if (positionMs >= turn.start_ms) {
      active = turn.index
    } else {
      break
    }
  }
  return active
}

export function formatClock(milliseconds: number): string {
  const total = Math.max(0, Math.floor(milliseconds / 1000))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}
