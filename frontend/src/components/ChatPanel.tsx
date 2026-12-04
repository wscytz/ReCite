import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import {
  AlertCircle,
  ArrowUp,
  Check,
  MessageSquare,
  RotateCcw,
  Square,
  X,
} from 'lucide-react'
import { streamChat } from '../lib/api'
import { copyText } from '../lib/clipboard'
import { buildMarkdownCard } from '../lib/export'
import { MATERIAL_KIND_OPTIONS, MATERIAL_META } from '../lib/material'
import type {
  ApiSettings,
  ChatMessage as ChatMessageType,
  ChatMode,
  Chunk,
  DocumentMeta,
  MaterialKind,
  QueuedChatPrompt,
  SnipAttachment,
} from '../types'
import { ChatMessage } from './ChatMessage'

interface ChatPanelProps {
  documents: DocumentMeta[]
  selectedDocumentIds: ReadonlySet<string>
  settings: ApiSettings
  snip: SnipAttachment | null
  activeChunkId: string | null
  queuedPrompt?: QueuedChatPrompt | null
  onPromptConsumed?: () => void
  onClearSnip: () => void
  onJump: (chunk: Chunk) => void
  onAddToBoard: (message: ChatMessageType) => void
  onSaveAsMarkdown?: (question: string, message: ChatMessageType) => void
}

interface ToastState {
  message: string
  tone: 'success' | 'error'
}

export function ChatPanel({
  documents,
  selectedDocumentIds,
  settings,
  snip,
  activeChunkId,
  queuedPrompt,
  onPromptConsumed,
  onClearSnip,
  onJump,
  onAddToBoard,
  onSaveAsMarkdown,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessageType[]>([])
  const [draft, setDraft] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [mode, setMode] = useState<ChatMode>('quick')
  const tutorSessionRef = useRef<string | null>(null)
  const [toast, setToast] = useState<ToastState | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  const toastTimerRef = useRef<number | null>(null)
  const mountedRef = useRef(true)
  const stickToBottom = useRef(true)
  const idCounter = useRef(0)

  const selectedDocuments = useMemo(
    () =>
      documents.filter(
        (document) => selectedDocumentIds.has(document.id) && document.status === 'ready',
      ),
    [documents, selectedDocumentIds],
  )
  const pendingSelected = documents.filter(
    (document) =>
      selectedDocumentIds.has(document.id) &&
      ['queued', 'parsing', 'indexing'].includes(document.status),
  ).length
  const failedCount = documents.filter((document) => document.status === 'failed').length
  const materialKinds = useMemo(() => {
    const map: Record<string, MaterialKind> = {}
    for (const document of documents) {
      map[document.id] = document.kind
    }
    return map
  }, [documents])
  const selectedKinds = useMemo(
    () => new Set(selectedDocuments.map((document) => document.kind)),
    [selectedDocuments],
  )
  const allMarkdown =
    selectedDocuments.length > 0 &&
    selectedDocuments.every((document) => document.format === 'md')
  const anyMarkdown = selectedDocuments.some((document) => document.format === 'md')
  const scopeUnit = allMarkdown ? '节' : anyMarkdown ? '页/节' : '页'
  const totalPages = selectedDocuments.reduce(
    (total, document) => total + document.pages,
    0,
  )
  const totalChunks = selectedDocuments.reduce(
    (total, document) => total + document.chunk_count,
    0,
  )
  const canAsk = selectedDocuments.length > 0
  const snipDoc = snip
    ? documents.find((document) => document.id === snip.docId)
    : null
  const snipPalette = MATERIAL_META[snipDoc?.kind ?? 'textbook']

  const showToast = (message: string, tone: ToastState['tone']) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current)
    }
    setToast({ message, tone })
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null)
      toastTimerRef.current = null
    }, 2200)
  }

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortRef.current?.abort()
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current)
      }
    }
  }, [])

  useEffect(() => {
    if (!stickToBottom.current) {
      return
    }
    const scroller = scrollRef.current
    if (scroller) {
      scroller.scrollTop = scroller.scrollHeight
    }
  }, [messages])

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) {
      return
    }
    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 116)}px`
  }, [draft])

  useEffect(() => {
    if (!snip) {
      return
    }
    const timer = window.setTimeout(() => textareaRef.current?.focus(), 50)
    return () => window.clearTimeout(timer)
  }, [snip])

  useEffect(() => {
    if (!queuedPrompt) {
      return
    }
    if (queuedPrompt.mode && queuedPrompt.mode !== mode) {
      setMode(queuedPrompt.mode)
      tutorSessionRef.current = null
    }
    setDraft(queuedPrompt.text)
    onPromptConsumed?.()
    const timer = window.setTimeout(() => textareaRef.current?.focus(), 40)
    return () => window.clearTimeout(timer)
  }, [mode, onPromptConsumed, queuedPrompt])

  const makeId = (role: 'user' | 'assistant') => {
    idCounter.current += 1
    return `${role}-${Date.now()}-${idCounter.current}`
  }

  const sendQuestion = (options: { forceReveal?: boolean; text?: string } = {}) => {
    const question = (options.text ?? draft).trim()
    if (!question || isStreaming || !canAsk) {
      return
    }

    const attachment = snip
    const assistantId = makeId('assistant')
    const userMessage: ChatMessageType = {
      id: makeId('user'),
      role: 'user',
      content: question,
      citations: {},
      attachment: attachment ?? undefined,
    }
    const assistantMessage: ChatMessageType = {
      id: assistantId,
      role: 'assistant',
      content: '',
      citations: {},
      streaming: true,
    }

    setMessages((current) => [...current, userMessage, assistantMessage])
    setDraft('')
    setIsStreaming(true)
    stickToBottom.current = true
    textareaRef.current?.focus()
    if (attachment) {
      onClearSnip()
    }

    const controller = new AbortController()
    abortRef.current = controller

    const patchAssistant = (
      patch: Partial<
        Pick<ChatMessageType, 'content' | 'citations' | 'streaming' | 'error' | 'tutor'>
      >,
      appendContent = false,
    ) => {
      setMessages((current) =>
        current.map((message) => {
          if (message.id !== assistantId) {
            return message
          }
          if (appendContent && patch.content) {
            return { ...message, ...patch, content: message.content + patch.content }
          }
          return { ...message, ...patch }
        }),
      )
    }

    const history =
      mode === 'socratic'
        ? messages
            .filter(
              (message) =>
                !message.streaming && !message.error && message.content.trim(),
            )
            .slice(-12)
            .map((message) => ({
              role: message.role,
              content: message.content,
            }))
        : []

    void streamChat({
      docIds: selectedDocuments.map((document) => document.id),
      question,
      settings,
      snip: attachment,
      signal: controller.signal,
      mode,
      tutorSessionId: tutorSessionRef.current,
      forceReveal: Boolean(options.forceReveal),
      history,
      handlers: {
        onCitations: (citations) => {
          if (!controller.signal.aborted) {
            patchAssistant({ citations })
          }
        },
        onTutor: (state) => {
          if (!controller.signal.aborted) {
            tutorSessionRef.current = state.session_id
            patchAssistant({ tutor: state })
          }
        },
        onDelta: (content) => {
          if (!controller.signal.aborted) {
            patchAssistant({ content }, true)
          }
        },
        onError: (message) => {
          if (!controller.signal.aborted) {
            patchAssistant({
              error: message || '模型调用失败。',
              streaming: false,
            })
          }
        },
        onDone: () => {
          if (!controller.signal.aborted) {
            setMessages((current) =>
              current.map((message) => {
                if (message.id !== assistantId) {
                  return message
                }
                if (!message.content.trim() && !message.error) {
                  return {
                    ...message,
                    streaming: false,
                    error: '模型没有返回内容。',
                  }
                }
                return { ...message, streaming: false }
              }),
            )
          }
        },
      },
    })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }
        const message =
          error instanceof Error && error.message
            ? error.message
            : '请求失败，请重试。'
        patchAssistant({ error: message, streaming: false })
      })
      .finally(() => {
        if (!mountedRef.current) {
          return
        }
        if (abortRef.current === controller) {
          abortRef.current = null
          setIsStreaming(false)
        }
        setMessages((current) =>
          current.map((message) =>
            message.id === assistantId && message.streaming
              ? { ...message, streaming: false }
              : message,
          ),
        )
      })
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    sendQuestion()
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === 'Enter' &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault()
      sendQuestion()
    }
  }

  const stopStreaming = () => {
    const controller = abortRef.current
    abortRef.current = null
    controller?.abort()
    setIsStreaming(false)
    setMessages((current) =>
      current.map((message) =>
        message.streaming ? { ...message, streaming: false } : message,
      ),
    )
    textareaRef.current?.focus()
  }

  const clearConversation = () => {
    const controller = abortRef.current
    abortRef.current = null
    controller?.abort()
    setMessages([])
    setDraft('')
    setIsStreaming(false)
    tutorSessionRef.current = null
    stickToBottom.current = true
    onClearSnip()
    textareaRef.current?.focus()
  }

  const changeMode = (next: ChatMode) => {
    if (next === mode) {
      return
    }
    setMode(next)
    tutorSessionRef.current = null
  }

  const revealAnswer = () => {
    if (mode !== 'socratic' || isStreaming) {
      return
    }
    sendQuestion({ forceReveal: true, text: '请查看解析并记入错题' })
  }

  const handleScroll = () => {
    const scroller = scrollRef.current
    if (!scroller) {
      return
    }
    const distance =
      scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
    stickToBottom.current = distance < 96
  }

  const handleCopyCard = async (assistantMessage: ChatMessageType) => {
    const assistantIndex = messages.findIndex(
      (message) => message.id === assistantMessage.id,
    )
    let question = ''
    for (let index = assistantIndex - 1; index >= 0; index -= 1) {
      if (messages[index].role === 'user') {
        question = messages[index].content
        break
      }
    }

    const markdown = buildMarkdownCard(
      question,
      assistantMessage.content,
      assistantMessage.citations,
    )
    const copied = await copyText(markdown)
    showToast(
      copied ? '已复制 Markdown 卡片' : '复制失败，请稍后重试。',
      copied ? 'success' : 'error',
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-white">
      <div className="flex h-11 shrink-0 items-center justify-between border-b border-line px-3.5">
        <div className="flex min-w-0 items-center gap-2 text-[12.5px] font-medium text-[#3D3D3D]">
          <MessageSquare size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>问答</span>
          <span
            className="truncate font-mono text-[10px] font-normal text-[#7C7C77]"
            title={`当前 ${selectedDocuments.length} 份资料纳入检索`}
          >
            {selectedDocuments.length} 份资料
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <div
            role="group"
            aria-label="问答模式"
            className="flex rounded-md border border-line bg-[#FAFAF8] p-0.5"
          >
            {(
              [
                { value: 'quick', label: '快查' },
                { value: 'socratic', label: '深学' },
              ] as const
            ).map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => changeMode(option.value)}
                aria-pressed={mode === option.value}
                title={
                  option.value === 'quick'
                    ? '直接回答，适合查事实'
                    : '苏格拉底导师：先诊断，再逐步引导'
                }
                className={`h-5 rounded-[4px] px-1.5 text-[10.5px] font-medium transition-colors ${
                  mode === option.value
                    ? 'bg-ink text-white'
                    : 'text-[#6F6F6A] hover:text-ink'
                }`}
              >
                {option.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={clearConversation}
            disabled={messages.length === 0}
            aria-label="清空对话"
            title="清空对话"
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted transition-colors hover:bg-[#F5F5F2] hover:text-ink disabled:cursor-default disabled:opacity-30"
          >
            <RotateCcw size={13} strokeWidth={1.9} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        {messages.length === 0 ? (
          <div className="flex h-full flex-col justify-center px-5 pb-8">
            <div className="mx-auto w-full max-w-[340px]">
              <p className="font-mono text-[10.5px] tabular-nums text-[#6F6F6A]">
                {selectedDocuments.length > 0
                  ? `${selectedDocuments.length} 份资料 · ${totalPages} ${scopeUnit} · ${totalChunks} 个文本片段`
                  : '0 份资料纳入问答'}
              </p>

              {!canAsk ? (
                <>
                  <h2 className="mt-2 text-[16px] font-semibold tracking-[-0.02em] text-ink">
                    {pendingSelected > 0
                      ? '资料解析中'
                      : failedCount > 0 && documents.length === failedCount
                        ? '资料解析失败'
                        : '先勾选资料'}
                  </h2>
                  <p className="mt-2 text-[12.5px] leading-[1.7] text-muted">
                    {pendingSelected > 0
                      ? `已勾选的 ${pendingSelected} 份资料还在后台解析，完成后即可提问。`
                      : failedCount > 0 && documents.length === failedCount
                        ? '当前资料未能提取到可检索文字（例如扫描版 PDF）。可在左侧「资料库」悬停查看失败原因或重新解析。'
                        : '在左侧「资料库」勾选至少一份已就绪的资料，再开始提问。'}
                  </p>
                </>
              ) : (
                <>
                  <h2 className="mt-2 text-[16px] font-semibold tracking-[-0.02em] text-ink">
                    从原文开始
                  </h2>
                  <p className="mt-2 text-[12.5px] leading-[1.7] text-muted">
                    向已勾选资料提问。回答会用{" "}
                    <span className="font-mono text-[11px] text-accent">[c1]</span>{" "}
                    一类角标标注出处；悬停预览，点击跨资料定位原文。
                  </p>
                  {selectedKinds.size > 1 ? (
                    <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10px] text-[#6F6F6A]">
                      {MATERIAL_KIND_OPTIONS.filter((kind) =>
                        selectedKinds.has(kind),
                      ).map((kind) => (
                        <span key={kind} className="inline-flex items-center gap-1.5">
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: MATERIAL_META[kind].color }}
                            aria-hidden="true"
                          />
                          {MATERIAL_META[kind].label}
                        </span>
                      ))}
                    </div>
                  ) : null}
                  <p className="mt-3 text-[11px] leading-5 text-[#6F6F6A]">
                    也可以按{" "}
                    <kbd className="rounded border border-line bg-[#FAFAF8] px-1 py-[1px] font-mono text-[9px] text-[#6F6F6A]">
                      S
                    </kbd>{" "}
                    框选图表或公式提问。
                  </p>
                </>
              )}
            </div>
          </div>
        ) : (
          <div className="mx-auto flex w-full max-w-[760px] flex-col gap-6 px-4 py-5">
            {messages.map((message, index) => (
              <ChatMessage
                key={message.id}
                message={message}
                materialKinds={materialKinds}
                activeChunkId={activeChunkId}
                settings={settings}
                onJump={onJump}
                onCopyCard={handleCopyCard}
                onAddToBoard={onAddToBoard}
                onSaveAsMarkdown={
                  onSaveAsMarkdown
                    ? (target) => {
                        const prev = messages
                          .slice(0, index)
                          .reverse()
                          .find((item) => item.role === 'user')
                        onSaveAsMarkdown(prev?.content ?? '', target)
                      }
                    : undefined
                }
                onReveal={revealAnswer}
                canReveal={
                  mode === 'socratic' &&
                  !isStreaming &&
                  index === messages.length - 1 &&
                  message.tutor !== undefined &&
                  ['diagnostic', 'scaffolding', 'retrieval_check'].includes(
                    message.tutor.state,
                  )
                }
              />
            ))}
          </div>
        )}
      </div>

      <div className="shrink-0 border-t border-line bg-white p-3">
        {snip ? (
          <div className="mb-2 flex items-center gap-2.5 rounded-lg border border-line bg-[#FAFAF8] p-2">
            <img
              src={snip.previewUrl}
              alt={`第 ${snip.page} 页框选预览`}
              className="h-14 w-20 shrink-0 rounded-[4px] border border-line bg-white object-contain"
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span
                  className="h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ backgroundColor: snipPalette.color }}
                  aria-hidden="true"
                />
                <p className="truncate text-[11.5px] text-[#3D3D3D]">
                  {snip.docName}
                </p>
              </div>
              <p className="mt-0.5 font-mono text-[9.5px] text-muted">
                第 {snip.page} 页 · 框选截图
              </p>
            </div>
            <button
              type="button"
              onClick={onClearSnip}
              aria-label="移除框选图片"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-[#F1F1EE] hover:text-ink"
            >
              <X size={13} aria-hidden="true" />
            </button>
          </div>
        ) : null}

        {!canAsk ? (
          <p className="mb-2 text-[11px] text-[#8A5B18]">
            在左侧资料库勾选至少一份资料后可提问。
          </p>
        ) : null}

        <form onSubmit={handleSubmit}>
          <div className="rounded-lg border border-line bg-white px-2.5 pb-1.5 pt-2 transition-colors focus-within:border-accent/50 focus-within:ring-2 focus-within:ring-accent/10">
            <label htmlFor="chat-input" className="sr-only">
              向已勾选资料提问
            </label>
            <textarea
              ref={textareaRef}
              id="chat-input"
              rows={1}
              maxLength={4000}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={
                !canAsk
                  ? '请先在左侧资料库勾选资料'
                  : snip
                    ? '针对框选区域提问…'
                    : mode === 'socratic'
                      ? '深学：先回答导师的探测题…'
                      : '针对已勾选资料提问…'
              }
              className="block max-h-[116px] min-h-[26px] w-full resize-none bg-transparent px-0.5 py-0.5 text-[13px] leading-[1.6] text-ink placeholder:text-[#7C7C77] focus:outline-none"
            />
            <div className="flex items-center justify-between gap-3 pt-1">
              <span className="font-mono text-[10px] text-[#6F6F6A]">
                Enter 发送 · Shift+Enter 换行
              </span>

              {isStreaming ? (
                <button
                  type="button"
                  onClick={stopStreaming}
                  aria-label="停止生成"
                  title="停止生成"
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-line text-[#444] transition-colors hover:border-[#CFCFCB] hover:bg-[#F5F5F2]"
                >
                  <Square size={9} fill="currentColor" aria-hidden="true" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!draft.trim() || !canAsk}
                  aria-label="发送问题"
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-accent text-white transition-colors hover:bg-[#1D4ED8] active:bg-[#1E40AF] disabled:cursor-not-allowed disabled:bg-[#D4D4CF]"
                >
                  <ArrowUp size={14} strokeWidth={2.2} aria-hidden="true" />
                </button>
              )}
            </div>
          </div>
        </form>
      </div>

      {toast ? (
        <div
          role="status"
          aria-live="polite"
          className={`toast-enter fixed bottom-5 left-1/2 z-[110] flex -translate-x-1/2 items-center gap-1.5 rounded-md px-3 py-2 text-[11.5px] text-white shadow-[0_10px_28px_rgba(0,0,0,0.2)] ${
            toast.tone === 'error' ? 'bg-[#8B2E2E]' : 'bg-ink'
          }`}
        >
          {toast.tone === 'error' ? (
            <AlertCircle size={13} aria-hidden="true" />
          ) : (
            <Check size={13} aria-hidden="true" />
          )}
          {toast.message}
        </div>
      ) : null}
    </div>
  )
}
