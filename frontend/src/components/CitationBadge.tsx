import { useEffect, useId, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { materialMeta } from '../lib/material'
import type { Chunk, MaterialKind } from '../types'

interface CitationBadgeProps {
  label: string
  chunk?: Chunk
  materialKind?: MaterialKind
  active?: boolean
  onJump: (chunk: Chunk) => void
}

interface TooltipPosition {
  left: number
  top: number
  width: number
  above: boolean
}

const TOOLTIP_WIDTH = 360
const TOOLTIP_ESTIMATED_HEIGHT = 180

function tooltipPositionFor(rect: DOMRect): TooltipPosition {
  const width = Math.min(TOOLTIP_WIDTH, window.innerWidth - 24)
  const above =
    rect.bottom + TOOLTIP_ESTIMATED_HEIGHT > window.innerHeight &&
    rect.top > TOOLTIP_ESTIMATED_HEIGHT
  const left = Math.min(
    Math.max(12, rect.left),
    Math.max(12, window.innerWidth - width - 12),
  )
  return {
    left,
    top: above ? rect.top - 8 : rect.bottom + 8,
    width,
    above,
  }
}

export function CitationBadge({
  label,
  chunk,
  materialKind = 'textbook',
  active = false,
  onJump,
}: CitationBadgeProps) {
  const buttonRef = useRef<HTMLButtonElement>(null)
  const hideTimerRef = useRef<number | null>(null)
  const tooltipId = useId()
  const [position, setPosition] = useState<TooltipPosition | null>(null)
  const palette = materialMeta(materialKind)

  const clearHideTimer = () => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current)
      hideTimerRef.current = null
    }
  }

  const showTooltip = () => {
    if (!chunk) {
      return
    }
    clearHideTimer()
    const button = buttonRef.current
    if (!button) {
      return
    }
    setPosition(tooltipPositionFor(button.getBoundingClientRect()))
  }

  const hideSoon = () => {
    clearHideTimer()
    hideTimerRef.current = window.setTimeout(() => {
      setPosition(null)
    }, 80)
  }

  const hideNow = () => {
    clearHideTimer()
    setPosition(null)
  }

  const tooltipOpen = position !== null

  useEffect(() => {
    if (!tooltipOpen) {
      return
    }
    const updatePosition = () => {
      const button = buttonRef.current
      if (!button) {
        setPosition(null)
        return
      }
      const rect = button.getBoundingClientRect()
      if (rect.bottom < 0 || rect.top > window.innerHeight) {
        setPosition(null)
        return
      }
      setPosition(tooltipPositionFor(rect))
    }
    window.addEventListener('scroll', updatePosition, true)
    window.addEventListener('resize', updatePosition)
    return () => {
      window.removeEventListener('scroll', updatePosition, true)
      window.removeEventListener('resize', updatePosition)
    }
  }, [tooltipOpen])

  useEffect(
    () => () => {
      if (hideTimerRef.current !== null) {
        window.clearTimeout(hideTimerRef.current)
      }
    },
    [],
  )

  if (!chunk) {
    return (
      <span
        className="mx-[1px] inline-flex translate-y-[-1px] items-center rounded-[4px] border border-line bg-[#F7F7F5] px-1.5 py-[1px] align-baseline font-mono text-[11px] leading-4 text-muted"
        title="未找到这个引用来源"
      >
        [{label}]
      </span>
    )
  }

  const preview =
    chunk.text.length > 240 ? `${chunk.text.slice(0, 240).trimEnd()}…` : chunk.text
  const badgeStyle = {
    '--cite-rgb': palette.rgb,
  } as CSSProperties

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={`引用 ${label}，${palette.shortLabel}《${chunk.doc_name}》第 ${chunk.page} 页。悬停预览，点击定位原文。`}
        aria-describedby={position ? tooltipId : undefined}
        aria-current={active ? 'true' : undefined}
        style={badgeStyle}
        className={`citation-badge mx-[1px] inline-flex translate-y-[-1px] items-center rounded-[4px] px-1.5 py-[1px] align-baseline font-mono text-[11px] leading-4 ${
          active ? 'citation-badge--active' : ''
        }`}
        onClick={() => onJump(chunk)}
        onFocus={showTooltip}
        onBlur={hideNow}
        onMouseEnter={showTooltip}
        onMouseLeave={hideSoon}
      >
        [{label}]
      </button>

      {position && chunk
        ? createPortal(
            <div
              role="tooltip"
              id={tooltipId}
              style={{
                left: position.left,
                top: position.top,
                width: position.width,
                transform: position.above ? 'translateY(-100%)' : undefined,
              }}
              className="tooltip-enter pointer-events-none fixed z-[100] rounded-md border border-line bg-white p-3 shadow-[0_16px_40px_rgba(20,20,20,0.13)]"
            >
              <div className="flex items-center justify-between gap-3 border-b border-line pb-2">
                <div className="flex min-w-0 items-center gap-1.5">
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{ backgroundColor: palette.color }}
                    aria-hidden="true"
                  />
                  <span
                    className="shrink-0 font-mono text-[9.5px]"
                    style={{ color: palette.color }}
                  >
                    {palette.shortLabel}
                  </span>
                  <span
                    className="truncate font-mono text-[10.5px] text-muted"
                    title={chunk.doc_name}
                  >
                    {chunk.doc_name}
                  </span>
                  <span className="shrink-0 font-mono text-[10.5px] text-[#9A9A95]">
                    第 {chunk.page} 页
                  </span>
                </div>
                <span
                  className="shrink-0 font-mono text-[11px]"
                  style={{ color: palette.color }}
                >
                  [{label}]
                </span>
              </div>
              <p className="mt-2 line-clamp-4 whitespace-pre-wrap break-words text-[12.5px] leading-5 text-[#3F3F3F]">
                {preview}
              </p>
            </div>,
            document.body,
          )
        : null}
    </>
  )
}
