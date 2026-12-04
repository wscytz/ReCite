import { AlertCircle, Copy, FilePlus2, LayoutDashboard, Lightbulb } from 'lucide-react'
import type {
  ApiSettings,
  ChatMessage as ChatMessageType,
  Chunk,
  MaterialKind,
  TutorPhase,
} from '../types'
import { MarkdownAnswer } from './MarkdownAnswer'

interface ChatMessageProps {
  message: ChatMessageType
  materialKinds: Record<string, MaterialKind>
  activeChunkId: string | null
  settings: ApiSettings
  onJump: (chunk: Chunk) => void
  onCopyCard: (message: ChatMessageType) => void
  onAddToBoard: (message: ChatMessageType) => void
  onSaveAsMarkdown?: (message: ChatMessageType) => void
  onReveal: () => void
  canReveal: boolean
}

const TUTOR_META: Record<TutorPhase, { label: string; detail: string }> = {
  diagnostic: { label: '诊断', detail: '先测一下你的认知基线' },
  scaffolding: { label: '引导', detail: '不直接给答案，逐步缩小问题' },
  retrieval_check: { label: '迁移检验', detail: '换个边界条件再确认一次' },
  consolidation: { label: '修复', detail: '对照解析，误区已送入待审收件箱' },
  complete: { label: '已掌握', detail: '这轮知识点通过了迁移检验' },
}

export function ChatMessage({
  message,
  materialKinds,
  activeChunkId,
  settings,
  onJump,
  onCopyCard,
  onAddToBoard,
  onSaveAsMarkdown,
  onReveal,
  canReveal,
}: ChatMessageProps) {
  if (message.role === 'user') {
    return (
      <article className="flex flex-col items-end" aria-label="你的问题">
        <div className="max-w-[92%] whitespace-pre-wrap break-words rounded-lg bg-[#F2F2EF] px-3.5 py-2.5 text-[13.5px] leading-[1.65] text-[#222]">
          {message.content}
        </div>

        {message.attachment ? (
          <figure className="mt-2 max-w-[250px] overflow-hidden rounded-md border border-line bg-white">
            <img
              src={message.attachment.previewUrl}
              alt={`框选区域：${message.attachment.docName} 第 ${message.attachment.page} 页`}
              className="block max-h-32 w-full object-contain bg-[#FAFAF8]"
            />
            <figcaption className="truncate border-t border-line px-2 py-1.5 font-mono text-[9.5px] text-muted">
              {message.attachment.docName} · 第 {message.attachment.page} 页
            </figcaption>
          </figure>
        ) : null}
      </article>
    )
  }

  const waiting = message.streaming && !message.content && !message.error

  return (
    <article className="w-full" aria-label="AI 回答" aria-busy={message.streaming}>
      {message.tutor ? (
        <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-line bg-[#FAFAF8] px-2.5 py-1.5 text-[10.5px] leading-4 text-[#6F6F6A]">
          <span className="font-mono text-[10px] font-medium tracking-[0.04em] text-accent">
            {TUTOR_META[message.tutor.state].label}
          </span>
          <span>{TUTOR_META[message.tutor.state].detail}</span>
          {message.tutor.state === 'scaffolding' ? (
            <span className="font-mono tabular-nums">
              第 {message.tutor.attempt_count} 次尝试
            </span>
          ) : null}
          {message.tutor.misconception ? (
            <span className="text-[#8A5B18]">
              误区：{message.tutor.misconception}
            </span>
          ) : null}
        </div>
      ) : null}

      {waiting ? (
        <div className="flex h-7 items-center gap-1" role="status">
          <span className="sr-only">正在检索并生成回答</span>
          {[0, 1, 2].map((index) => (
            <span
              key={index}
              className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#B5B5B0]"
              style={{ animationDelay: `${index * 160}ms` }}
              aria-hidden="true"
            />
          ))}
        </div>
      ) : null}

      {message.content ? (
        <MarkdownAnswer
          content={message.content}
          citations={message.citations}
          materialKinds={materialKinds}
          activeChunkId={activeChunkId}
          streaming={Boolean(message.streaming)}
          settings={settings}
          onJump={onJump}
        />
      ) : null}

      {message.error ? (
        <div
          role="alert"
          className="mt-2 flex items-start gap-2 rounded-md border border-[#EDD0D0] bg-[#FFF8F8] px-3 py-2 text-[12px] leading-5 text-[#983434]"
        >
          <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{message.error}</span>
        </div>
      ) : null}

      {!message.streaming && message.content && !message.error ? (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-line/70 pt-2.5">
          {canReveal ? (
            <button
              type="button"
              onClick={onReveal}
              className="inline-flex h-7 items-center gap-1.5 rounded-md border border-[#E6D8BC] bg-[#FFFBF2] px-2 text-[11px] text-[#8A5B18] transition-colors hover:bg-[#FBF2E1]"
            >
              <Lightbulb size={12} strokeWidth={1.9} aria-hidden="true" />
              查看解析并记入错题
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => onCopyCard(message)}
            className="inline-flex h-7 items-center gap-1.5 rounded-md px-1.5 text-[11px] text-[#777772] transition-colors hover:bg-[#F5F5F2] hover:text-ink"
          >
            <Copy size={12} strokeWidth={1.9} aria-hidden="true" />
            复制 Markdown 卡片
          </button>
          <button
            type="button"
            onClick={() => onAddToBoard(message)}
            className="inline-flex h-7 items-center gap-1.5 rounded-md px-1.5 text-[11px] text-[#777772] transition-colors hover:bg-[#F5F5F2] hover:text-ink"
          >
            <LayoutDashboard size={12} strokeWidth={1.9} aria-hidden="true" />
            加入白板
          </button>
          {onSaveAsMarkdown ? (
            <button
              type="button"
              onClick={() => onSaveAsMarkdown(message)}
              title="将这份 AI 回答保存为资料库中的 Markdown 笔记，方便后续逐节展开或对照核查"
              className="inline-flex h-7 items-center gap-1.5 rounded-md px-1.5 text-[11px] text-[#777772] transition-colors hover:bg-[#F5F5F2] hover:text-ink"
            >
              <FilePlus2 size={12} strokeWidth={1.9} aria-hidden="true" />
              存为 MD 资料
            </button>
          ) : null}
        </div>
      ) : null}
    </article>
  )
}
