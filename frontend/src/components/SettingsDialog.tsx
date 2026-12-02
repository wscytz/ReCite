import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { Eye, EyeOff, X } from 'lucide-react'
import { fetchContextualStats, runContextual } from '../lib/api'
import type { ApiSettings, ContextualStats } from '../types'

interface SettingsDialogProps {
  initial: ApiSettings
  onSave: (settings: ApiSettings) => void
  onClose: () => void
}

const FIELD_CLASS =
  'h-10 w-full rounded-md border border-line bg-white px-3 text-[13px] text-ink placeholder:text-[#7C7C77] transition-colors focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/10'

export function SettingsDialog({ initial, onSave, onClose }: SettingsDialogProps) {
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl)
  const [apiKey, setApiKey] = useState(initial.apiKey)
  const [model, setModel] = useState(initial.model)
  const [lightModel, setLightModel] = useState(initial.lightModel)
  const [showKey, setShowKey] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [retrievalInfo, setRetrievalInfo] = useState<ContextualStats | null>(null)
  const [retrievalBusy, setRetrievalBusy] = useState(false)
  const [retrievalMessage, setRetrievalMessage] = useState<string | null>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const firstInputRef = useRef<HTMLInputElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const previousFocus =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const bodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    firstInputRef.current?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onCloseRef.current()
        return
      }
      if (event.key !== 'Tab') {
        return
      }

      const container = dialogRef.current
      if (!container) {
        return
      }
      const focusable = Array.from(
        container.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), a[href]',
        ),
      ).filter((element) => element.offsetParent !== null)

      if (focusable.length === 0) {
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = bodyOverflow
      previousFocus?.focus()
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const refresh = async () => {
      try {
        const stats = await fetchContextualStats()
        if (!cancelled) {
          setRetrievalInfo(stats)
        }
      } catch {
        if (!cancelled) {
          setRetrievalInfo(null)
        }
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 4000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [])

  const handleRunContextual = async () => {
    setRetrievalBusy(true)
    setRetrievalMessage(null)
    try {
      const result = await runContextual()
      setRetrievalMessage(
        result.queued > 0
          ? `已加入队列：${result.queued} 份资料。`
          : '没有需要处理的资料。',
      )
      setRetrievalInfo(await fetchContextualStats())
    } catch (runError) {
      setRetrievalMessage(
        runError instanceof Error ? runError.message : '无法启动上下文检索。',
      )
    } finally {
      setRetrievalBusy(false)
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const trimmedBaseUrl = baseUrl.trim()
    if (trimmedBaseUrl && !/^https?:\/\//i.test(trimmedBaseUrl)) {
      setError('Base URL 需要以 http:// 或 https:// 开头。')
      return
    }
    onSave({
      baseUrl: trimmedBaseUrl,
      apiKey: apiKey.trim(),
      model: model.trim(),
      lightModel: lightModel.trim(),
    })
  }

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/20 p-5"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        aria-describedby="settings-description"
        className="max-h-[calc(100vh-40px)] w-full max-w-[480px] overflow-y-auto rounded-lg border border-[#DEDED9] bg-white shadow-[0_24px_80px_rgba(0,0,0,0.16)]"
      >
        <div className="flex items-start justify-between gap-4 px-5 pb-4 pt-5">
          <div>
            <h2
              id="settings-title"
              className="text-[15px] font-semibold tracking-[-0.015em] text-ink"
            >
              API 设置
            </h2>
            <p
              id="settings-description"
              className="mt-1.5 text-[12px] leading-5 text-muted"
            >
              连接任意兼容 OpenAI Chat Completions 的服务。留空项将使用后端
              .env 配置。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭设置"
            className="-mr-1 -mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-[#F4F4F1] hover:text-ink"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="space-y-4 border-y border-line px-5 py-5">
            <div>
              <label
                htmlFor="settings-base-url"
                className="mb-1.5 block text-[12px] font-medium text-[#3D3D3D]"
              >
                Base URL
              </label>
              <input
                ref={firstInputRef}
                id="settings-base-url"
                type="text"
                inputMode="url"
                autoComplete="url"
                spellCheck={false}
                value={baseUrl}
                onChange={(event) => {
                  setBaseUrl(event.target.value)
                  setError(null)
                }}
                placeholder="https://api.openai.com/v1"
                className={FIELD_CLASS}
              />
              <p className="mt-1.5 font-mono text-[10.5px] leading-4 text-[#6F6F6A]">
                DeepSeek: https://api.deepseek.com/v1 · Ollama:
                http://localhost:11434/v1
              </p>
            </div>

            <div>
              <label
                htmlFor="settings-api-key"
                className="mb-1.5 block text-[12px] font-medium text-[#3D3D3D]"
              >
                API Key
              </label>
              <div className="relative">
                <input
                  id="settings-api-key"
                  type={showKey ? 'text' : 'password'}
                  autoComplete="off"
                  spellCheck={false}
                  value={apiKey}
                  onChange={(event) => {
                    setApiKey(event.target.value)
                    setError(null)
                  }}
                  placeholder="留空则使用后端 .env"
                  className={`${FIELD_CLASS} pr-10`}
                />
                <button
                  type="button"
                  onClick={() => setShowKey((value) => !value)}
                  aria-label={showKey ? '隐藏 API Key' : '显示 API Key'}
                  className="absolute right-1 top-1 flex h-8 w-8 items-center justify-center rounded text-muted transition-colors hover:bg-[#F4F4F1] hover:text-ink"
                >
                  {showKey ? (
                    <EyeOff size={14} aria-hidden="true" />
                  ) : (
                    <Eye size={14} aria-hidden="true" />
                  )}
                </button>
              </div>
            </div>

            <div>
              <label
                htmlFor="settings-model"
                className="mb-1.5 block text-[12px] font-medium text-[#3D3D3D]"
              >
                Model
              </label>
              <input
                id="settings-model"
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={model}
                onChange={(event) => {
                  setModel(event.target.value)
                  setError(null)
                }}
                placeholder="gpt-4o-mini"
                className={`${FIELD_CLASS} font-mono`}
              />
            </div>

            <div>
              <label
                htmlFor="settings-light-model"
                className="mb-1.5 block text-[12px] font-medium text-[#3D3D3D]"
              >
                轻量模型（可选）
              </label>
              <input
                id="settings-light-model"
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={lightModel}
                onChange={(event) => {
                  setLightModel(event.target.value)
                  setError(null)
                }}
                placeholder="留空则与 Model 相同"
                className={`${FIELD_CLASS} font-mono`}
              />
              <p className="mt-1.5 text-[11px] leading-4 text-[#6F6F6A]">
                只用于图表语法自动修复这类后台小任务，和主模型共用 Base URL 与 Key。
              </p>
            </div>

            {error ? (
              <p role="alert" className="text-[12px] text-[#9B2C2C]">
                {error}
              </p>
            ) : null}

            <p className="text-[11px] leading-4 text-[#6F6F6A]">
              配置仅保存在本机浏览器 localStorage 中，不会写入后端。
            </p>

            <div className="border-t border-line pt-4">
              <div className="flex items-center justify-between gap-3">
                <span className="text-[12px] font-medium text-[#3D3D3D]">
                  检索增强（后端）
                </span>
                <span
                  className={`rounded-full px-1.5 py-px font-mono text-[9.5px] ${
                    retrievalInfo?.available
                      ? 'bg-[#E9F4EC] text-[#2F6B3A]'
                      : retrievalInfo?.enabled
                        ? 'bg-[#F7F1E6] text-[#8A5B18]'
                        : 'bg-[#F2F2EE] text-[#6F6F6A]'
                  }`}
                >
                  {retrievalInfo?.available
                    ? retrievalInfo.documents.generating + retrievalInfo.documents.queued > 0
                      ? '生成中'
                      : retrievalInfo.auto
                        ? '已开启'
                        : '已开启（手动）'
                    : retrievalInfo?.enabled
                      ? '待配置'
                      : '未开启'}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-4 text-[#6F6F6A]">
                {retrievalInfo?.auto === false
                  ? '手动生成时，为每个片段生成背景摘要；摘要只进入检索与向量，不进入回答。使用 backend/.env 的 OPENAI_* 配置，不读取上方字段。'
                  : '索引阶段为每个片段生成背景摘要，只进入检索与向量，不进入回答。使用 backend/.env 的 OPENAI_* 配置，不读取上方字段。'}
              </p>

              {retrievalInfo === null ? (
                <p className="mt-2 text-[11px] leading-4 text-[#8C8C87]">
                  无法读取上下文检索状态。
                </p>
              ) : retrievalInfo.available ? (
                <>
                  <div className="mt-2 grid grid-cols-3 gap-2 font-mono text-[10px] tabular-nums text-[#5B5B56]">
                    <span>
                      资料 {retrievalInfo.documents.ready}/{retrievalInfo.documents.total}
                    </span>
                    <span>
                      片段 {retrievalInfo.chunks.with_context}/{retrievalInfo.chunks.total}
                    </span>
                    <span>
                      缓存 {Math.round(retrievalInfo.usage.cache_read_ratio * 100)}%
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10px] text-[#8C8C87]">
                    <span>模型 {retrievalInfo.model ?? '默认'}</span>
                    <span>
                      重排{' '}
                      {retrievalInfo.rerank.available
                        ? retrievalInfo.rerank.model
                        : '未配置'}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleRunContextual()}
                    disabled={
                      retrievalBusy ||
                      retrievalInfo.documents.none + retrievalInfo.documents.failed === 0
                    }
                    className="mt-2.5 h-8 rounded-md border border-line bg-white px-3 text-[11.5px] text-[#3D3D3D] transition-colors hover:border-[#CFCFCB] hover:bg-[#F9F9F7] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {retrievalBusy ? '正在加入队列…' : '生成缺失的上下文'}
                  </button>
                </>
              ) : (
                <p className="mt-2 text-[11px] leading-4 text-[#8A5B18]">
                  {retrievalInfo.reason ?? '尚未配置后端模型。'}
                </p>
              )}

              {retrievalMessage ? (
                <p className="mt-1.5 text-[11px] leading-4 text-[#6F6F6A]">
                  {retrievalMessage}
                </p>
              ) : null}
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 px-5 py-4">
            <button
              type="button"
              onClick={onClose}
              className="h-8 rounded-md px-3 text-[12.5px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
            >
              取消
            </button>
            <button
              type="submit"
              className="h-8 rounded-md bg-accent px-4 text-[12.5px] font-medium text-white transition-colors hover:bg-[#1D4ED8] active:bg-[#1E40AF]"
            >
              保存
            </button>
          </div>
        </form>
      </div>
    </div>,
    document.body,
  )
}
