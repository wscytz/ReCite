import { useRef, useState } from 'react'
import type { DragEvent as ReactDragEvent } from 'react'
import { AlertCircle, BookMarked, Loader2, Upload } from 'lucide-react'
import { MATERIAL_KIND_OPTIONS, MATERIAL_META } from '../lib/material'
import type { MaterialKind } from '../types'

interface UploadScreenProps {
  busy: boolean
  error: string | null
  onSelectFile: (kind: MaterialKind) => void
  onDropFiles: (files: File[], kind: MaterialKind) => void
  onRequestZotero?: () => void
}

export function UploadScreen({
  busy,
  error,
  onSelectFile,
  onDropFiles,
  onRequestZotero,
}: UploadScreenProps) {
  const [kind, setKind] = useState<MaterialKind>('textbook')
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)

  const handleDragEnter = (event: ReactDragEvent<HTMLButtonElement>) => {
    event.preventDefault()
    if (busy) {
      return
    }
    dragDepth.current += 1
    setDragging(true)
  }

  const handleDragOver = (event: ReactDragEvent<HTMLButtonElement>) => {
    event.preventDefault()
    if (!busy) {
      event.dataTransfer.dropEffect = 'copy'
    }
  }

  const handleDragLeave = (event: ReactDragEvent<HTMLButtonElement>) => {
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) {
      setDragging(false)
    }
  }

  const handleDrop = (event: ReactDragEvent<HTMLButtonElement>) => {
    event.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    if (busy) {
      return
    }
    const files = Array.from(event.dataTransfer.files ?? [])
    if (files.length > 0) {
      onDropFiles(files, kind)
    }
  }

  return (
    <main className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto px-6 py-12">
      <div className="w-full max-w-[560px]">
        <h1 className="text-[30px] font-semibold tracking-[-0.035em] text-ink">
          上传 PDF、EPUB 或 Markdown
        </h1>
        <p className="mt-3 max-w-[500px] text-[13.5px] leading-6 text-muted">
          在原文旁提问，回答会标注来源。悬停角标预览原文，点击定位对应段落。
          上传后由后台解析，解析完成前不会参与问答。
        </p>

        <div className="mt-7 flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[11.5px] font-medium text-[#3D3D3D]">资料类型</p>
            <p className="mt-0.5 text-[10.5px] text-[#7A7A75]">
              决定引用与高亮配色
            </p>
          </div>
          <div
            role="group"
            aria-label="资料类型"
            className="inline-flex shrink-0 rounded-md border border-line bg-white p-0.5"
          >
            {MATERIAL_KIND_OPTIONS.map((option) => {
              const meta = MATERIAL_META[option]
              const selected = kind === option
              return (
                <button
                  key={option}
                  type="button"
                  disabled={busy}
                  aria-pressed={selected}
                  onClick={() => setKind(option)}
                  className={`flex h-8 items-center gap-1.5 rounded-[5px] px-3 text-[11.5px] transition-colors disabled:cursor-wait ${
                    selected ? 'font-medium' : 'text-[#5B5B56] hover:bg-[#F7F7F4]'
                  }`}
                  style={
                    selected
                      ? {
                          backgroundColor: `rgba(${meta.rgb}, 0.08)`,
                          color: meta.color,
                        }
                      : undefined
                  }
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: meta.color }}
                    aria-hidden="true"
                  />
                  {meta.shortLabel === '资料' ? '现实资料' : '课本'}
                </button>
              )
            })}
          </div>
        </div>

        <button
          type="button"
          onClick={() => onSelectFile(kind)}
          onDragEnter={handleDragEnter}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          disabled={busy}
          className={`mt-4 flex w-full flex-col items-center justify-center rounded-lg border border-dashed px-6 py-14 text-center transition-colors ${
            dragging
              ? 'border-accent bg-accent/[0.03]'
              : 'border-[#CFCFC9] bg-white hover:border-accent/50 hover:bg-[#FDFDFC]'
          } disabled:cursor-wait disabled:opacity-80`}
        >
          {busy ? (
            <>
              <Loader2
                size={22}
                className="animate-spin text-accent"
                aria-hidden="true"
              />
              <span className="mt-4 text-[13.5px] font-medium text-ink" role="status">
                正在上传…
              </span>
              <span className="mt-1.5 text-[12px] text-muted">
                解析在后台进行，可以先浏览原文
              </span>
            </>
          ) : (
            <>
              <span className="flex h-11 w-11 items-center justify-center rounded-full border border-line bg-[#FAFAF8] text-[#4A4A4A]">
                <Upload size={18} strokeWidth={1.8} aria-hidden="true" />
              </span>
              <span className="mt-4 text-[13.5px] font-medium text-ink">
                拖入 PDF / EPUB / Markdown（支持多选），或点击选择文件
              </span>
              <span className="mt-1.5 text-[12px] text-muted">
                上传后自动排队解析并建立检索索引；Markdown 支持就地渐进提示、展开与对照核查
              </span>
            </>
          )}
        </button>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-[#6F6F6A]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>支持 PDF / EPUB / MD</span>
            <span aria-hidden="true">·</span>
            <span>最大 60 MB</span>
            <span aria-hidden="true">·</span>
            <span>扫描版 PDF 需先 OCR</span>
          </div>
          {onRequestZotero ? (
            <button
              type="button"
              disabled={busy}
              onClick={onRequestZotero}
              className="inline-flex items-center gap-1.5 rounded-md border border-line bg-white px-2.5 py-1 font-sans text-[11.5px] text-[#4A4A4A] transition-colors hover:border-[#CFCFCB] hover:text-ink disabled:opacity-50"
            >
              <BookMarked size={12} aria-hidden="true" />
              从本机 Zotero 导入
            </button>
          ) : null}
        </div>

        {error ? (
          <div
            role="alert"
            className="mt-5 flex items-start gap-2 rounded-md border border-[#F0C9C9] bg-[#FFF8F8] px-3 py-2.5 text-[12.5px] leading-5 text-[#9B2C2C]"
          >
            <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        ) : null}
      </div>
    </main>
  )
}
