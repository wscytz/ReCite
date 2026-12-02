import { useEffect, useMemo, useRef, useState } from 'react'
import { RotateCcw, ShieldCheck } from 'lucide-react'
import {
  ARTIFACT_INITIAL_HEIGHT,
  ARTIFACT_MAX_HEIGHT,
  ARTIFACT_MIN_HEIGHT,
  buildArtifactDocument,
} from '../lib/artifact'

interface ArtifactBlockProps {
  source: string
}

function sourceFingerprint(source: string): string {
  let hash = 0
  for (let index = 0; index < source.length; index += 1) {
    hash = (hash * 31 + source.charCodeAt(index)) | 0
  }
  return `${source.length}:${hash}`
}

export function ArtifactBlock({ source }: ArtifactBlockProps) {
  const frameRef = useRef<HTMLIFrameElement>(null)
  const [height, setHeight] = useState(ARTIFACT_INITIAL_HEIGHT)
  const [resetKey, setResetKey] = useState(0)
  const fingerprint = useMemo(() => sourceFingerprint(source), [source])

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const frame = frameRef.current
      if (!frame || event.source !== frame.contentWindow) {
        return
      }
      const data = event.data as { type?: unknown; height?: unknown } | null
      if (!data || data.type !== 'artifact-resize') {
        return
      }
      const reported = Number(data.height)
      if (!Number.isFinite(reported) || reported <= 0) {
        return
      }
      const clamped = Math.min(
        ARTIFACT_MAX_HEIGHT,
        Math.max(ARTIFACT_MIN_HEIGHT, Math.ceil(reported)),
      )
      setHeight((current) => (current === clamped ? current : clamped))
    }
    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [])

  useEffect(() => {
    setHeight(ARTIFACT_INITIAL_HEIGHT)
  }, [fingerprint, resetKey])

  const postArtifact = () => {
    const frame = frameRef.current
    if (!frame?.contentWindow) {
      return
    }
    frame.contentWindow.postMessage(
      { type: 'artifact-render', html: buildArtifactDocument(source) },
      '*',
    )
  }

  return (
    <figure className="mb-3 overflow-hidden rounded-md border border-line bg-white last:mb-0">
      <div className="flex h-8 items-center justify-between gap-2 border-b border-line bg-[#FAFAF8] px-2.5">
        <span className="inline-flex min-w-0 items-center gap-1.5 truncate text-[10.5px] text-[#6F6F6A]">
          <ShieldCheck
            size={12}
            strokeWidth={2}
            className="shrink-0 text-[#2F6B43]"
            aria-hidden="true"
          />
          <span className="truncate">交互实验 · 沙箱运行 · 无外联</span>
        </span>
        <button
          type="button"
          onClick={() => setResetKey((value) => value + 1)}
          className="inline-flex h-6 shrink-0 items-center gap-1 rounded px-1.5 text-[10.5px] text-[#6F6F6A] transition-colors hover:bg-[#F1F1EE] hover:text-ink"
          title="重新载入实验"
        >
          <RotateCcw size={11} strokeWidth={1.9} aria-hidden="true" />
          重置
        </button>
      </div>
      <iframe
        key={`${fingerprint}:${resetKey}`}
        ref={frameRef}
        title="交互实验（隔离沙箱）"
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        src={`${import.meta.env.BASE_URL}sandbox.html`}
        onLoad={postArtifact}
        className="block w-full border-0 bg-white"
        style={{ height }}
      />
    </figure>
  )
}
