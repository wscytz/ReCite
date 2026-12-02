import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AudioLines, Loader2, Mic, RotateCw, Trash2, X } from 'lucide-react'
import {
  createPodcast,
  deletePodcast,
  fetchStatus,
  listPodcasts,
  loadPodcast,
  podcastAudioUrl,
  retryPodcast,
} from '../lib/api'
import { formatClock, turnAt } from '../lib/podcast'
import { MATERIAL_META } from '../lib/material'
import type {
  DocumentMeta,
  PodcastDetail,
  PodcastStatusInfo,
  PodcastSummary,
} from '../types'

interface PodcastDialogProps {
  open: boolean
  documents: DocumentMeta[]
  onClose: () => void
}

const STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  generating: '生成中',
  ready: '已完成',
  failed: '失败',
}

export function PodcastDialog({ open, documents, onClose }: PodcastDialogProps) {
  if (!open) {
    return null
  }
  return createPortal(
    <PodcastDialogInner documents={documents} onClose={onClose} />,
    document.body,
  )
}

function PodcastDialogInner({
  documents,
  onClose,
}: Omit<PodcastDialogProps, 'open'>) {
  const readyDocuments = useMemo(
    () => documents.filter((document) => document.status === 'ready'),
    [documents],
  )
  const [statusInfo, setStatusInfo] = useState<PodcastStatusInfo | null>(null)
  const [episodes, setEpisodes] = useState<PodcastSummary[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<PodcastDetail | null>(null)
  const [selectedDocs, setSelectedDocs] = useState<Set<string>>(new Set())
  const [title, setTitle] = useState('')
  const [focus, setFocus] = useState('')
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = useState(false)
  const [currentMs, setCurrentMs] = useState(0)
  const audioRef = useRef<HTMLAudioElement>(null)
  const initialized = useRef(false)
  const turnRefs = useRef<Record<number, HTMLButtonElement | null>>({})
  const closeRef = useRef(onClose)
  closeRef.current = onClose

  useEffect(() => {
    if (initialized.current || readyDocuments.length === 0) {
      return
    }
    initialized.current = true
    setSelectedDocs(new Set(readyDocuments.slice(0, 10).map((document) => document.id)))
  }, [readyDocuments])

  useEffect(() => {
    let cancelled = false
    fetchStatus()
      .then((status) => {
        if (!cancelled) {
          setStatusInfo(status.podcast)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setStatusInfo(null)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const refresh = useCallback(async () => {
    try {
      const list = await listPodcasts()
      setEpisodes(list)
      setSelectedId((current) => current ?? list[0]?.id ?? null)
      if (selectedId) {
        setDetail(await loadPodcast(selectedId))
      }
    } catch (refreshError) {
      setError(refreshError instanceof Error ? refreshError.message : '无法读取播客列表。')
    }
  }, [selectedId])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => {
      void refresh()
    }, 2200)
    return () => window.clearInterval(timer)
  }, [refresh])

  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      return
    }
    let cancelled = false
    loadPodcast(selectedId)
      .then((loaded) => {
        if (!cancelled) {
          setDetail(loaded)
          setCurrentMs(0)
          setPendingDelete(false)
        }
      })
      .catch((loadError) => {
        if (!cancelled) {
          setError(loadError instanceof Error ? loadError.message : '无法读取播客。')
        }
      })
    return () => {
      cancelled = true
    }
  }, [selectedId])

  useEffect(() => {
    const bodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeRef.current()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = bodyOverflow
    }
  }, [])

  const selectedTurn = detail ? turnAt(detail.timeline, currentMs) : null
  useEffect(() => {
    if (selectedTurn === null) {
      return
    }
    turnRefs.current[selectedTurn]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [selectedTurn])

  const toggleDocument = (docId: string) => {
    setSelectedDocs((current) => {
      const next = new Set(current)
      if (next.has(docId)) {
        next.delete(docId)
      } else if (next.size < 10) {
        next.add(docId)
      }
      return next
    })
  }

  const handleCreate = async () => {
    if (creating || selectedDocs.size === 0) {
      return
    }
    setCreating(true)
    setError(null)
    try {
      const created = await createPodcast({
        doc_ids: [...selectedDocs],
        title: title.trim() || undefined,
        focus: focus.trim() || undefined,
      })
      setDetail(created)
      setSelectedId(created.id)
      setCurrentMs(0)
      setEpisodes((current) => [created, ...current.filter((item) => item.id !== created.id)])
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : '无法开始生成播客。')
    } finally {
      setCreating(false)
    }
  }

  const handleRetry = async () => {
    if (!detail) {
      return
    }
    setError(null)
    try {
      const retried = await retryPodcast(detail.id)
      setDetail(retried)
      setEpisodes((current) =>
        current.map((item) => (item.id === retried.id ? { ...item, ...retried } : item)),
      )
    } catch (retryError) {
      setError(retryError instanceof Error ? retryError.message : '无法重试。')
    }
  }

  const handleDelete = async () => {
    if (!detail) {
      return
    }
    if (!pendingDelete) {
      setPendingDelete(true)
      window.setTimeout(() => setPendingDelete(false), 3000)
      return
    }
    try {
      await deletePodcast(detail.id)
      const remaining = episodes.filter((item) => item.id !== detail.id)
      setEpisodes(remaining)
      setDetail(null)
      setSelectedId(remaining[0]?.id ?? null)
      if (!remaining.length) {
        setCurrentMs(0)
      }
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : '无法删除播客。')
    }
  }

  const seek = (startMs: number) => {
    const audio = audioRef.current
    if (audio) {
      audio.currentTime = startMs / 1000
      setCurrentMs(startMs)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/25 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="podcast-dialog-title"
        className="flex h-[min(88vh,800px)] w-full max-w-[1000px] flex-col overflow-hidden rounded-xl border border-[#DEDED9] bg-white shadow-[0_24px_80px_rgba(0,0,0,0.18)]"
      >
        <div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-2.5">
          <span className="flex h-6 w-6 items-center justify-center rounded bg-[#F2F2EE] text-[#5B5B56]">
            <Mic size={13} aria-hidden="true" />
          </span>
          <h2 id="podcast-dialog-title" className="text-[13px] font-semibold text-ink">
            播客
          </h2>
          <span className="text-[10.5px] text-[#9A9A95]">双人对谈 · 字幕同步</span>
          <div className="flex-1" />
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭播客"
            className="flex h-7 w-7 items-center justify-center rounded text-[#777772] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1">
          <aside className="flex w-[330px] shrink-0 flex-col border-r border-line bg-[#FCFCFA]">
            <div className="border-b border-line px-4 py-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-[#5B5B56]">新建一期</span>
                {statusInfo ? (
                  <span
                    className={`rounded-full px-1.5 py-px font-mono text-[9px] ${
                      statusInfo.available
                        ? 'bg-[#E9F4EC] text-[#2F6B3A]'
                        : 'bg-[#F7F1E6] text-[#8A5B18]'
                    }`}
                  >
                    {statusInfo.available ? '可用' : '未配置'}
                  </span>
                ) : null}
              </div>
              <input
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                maxLength={120}
                placeholder="标题（可选，默认用脚本标题）"
                aria-label="播客标题"
                className="mt-2 h-8 w-full rounded border border-line bg-white px-2 text-[11.5px] text-ink outline-none placeholder:text-[#9A9A95] focus:border-accent/50"
              />
              <input
                value={focus}
                onChange={(event) => setFocus(event.target.value)}
                maxLength={500}
                placeholder="本期重点（可选）"
                aria-label="播客重点"
                className="mt-1.5 h-8 w-full rounded border border-line bg-white px-2 text-[11.5px] text-ink outline-none placeholder:text-[#9A9A95] focus:border-accent/50"
              />

              <div className="mt-2 max-h-[150px] overflow-y-auto rounded border border-line bg-white p-1.5">
                {readyDocuments.length === 0 ? (
                  <p className="px-1 py-2 text-[10.5px] leading-4 text-[#9A9A95]">
                    还没有解析完成的资料。
                  </p>
                ) : (
                  readyDocuments.map((document) => {
                    const meta = MATERIAL_META[document.kind] ?? MATERIAL_META.textbook
                    const checked = selectedDocs.has(document.id)
                    return (
                      <label
                        key={document.id}
                        className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-[10.5px] text-[#4A4A45] hover:bg-[#F8F8F6]"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleDocument(document.id)}
                          disabled={!checked && selectedDocs.size >= 10}
                          style={{ accentColor: meta.color }}
                          className="h-3 w-3 shrink-0 rounded"
                        />
                        <span
                          className="h-1.5 w-1.5 shrink-0 rounded-full"
                          style={{ backgroundColor: meta.color }}
                          aria-hidden="true"
                        />
                        <span className="truncate" title={document.name}>
                          {document.name}
                        </span>
                      </label>
                    )
                  })
                )}
              </div>

              <button
                type="button"
                onClick={() => void handleCreate()}
                disabled={creating || selectedDocs.size === 0 || statusInfo?.available === false}
                className="mt-2 flex h-8 w-full items-center justify-center gap-1.5 rounded-md bg-accent text-[11.5px] font-medium text-white transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-[#D4D4CF]"
              >
                {creating ? (
                  <Loader2 size={12} className="animate-spin" aria-hidden="true" />
                ) : (
                  <AudioLines size={12} aria-hidden="true" />
                )}
                {creating ? '正在排队…' : '生成播客'}
              </button>
              {statusInfo && !statusInfo.available ? (
                <p className="mt-2 text-[10px] leading-4 text-[#8A5B18]">{statusInfo.reason}</p>
              ) : null}
              {error ? (
                <p role="alert" className="mt-2 text-[10px] leading-4 text-[#9B2C2C]">
                  {error}
                </p>
              ) : null}
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
              <div className="px-2 py-1 text-[10.5px] text-[#8C8C87]">
                已有 {episodes.length} 期
              </div>
              {episodes.map((episode) => {
                const active = episode.id === selectedId
                return (
                  <button
                    key={episode.id}
                    type="button"
                    onClick={() => setSelectedId(episode.id)}
                    className={`mb-1 flex w-full items-start gap-2 rounded-md px-2 py-2 text-left transition-colors ${
                      active ? 'bg-[#F2F2EE]' : 'hover:bg-[#F5F5F2]'
                    }`}
                  >
                    <span
                      className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                        episode.status === 'ready'
                          ? 'bg-[#2F6B3A]'
                          : episode.status === 'failed'
                            ? 'bg-[#9B2C2C]'
                            : 'bg-[#D97706]'
                      }`}
                      aria-hidden="true"
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[11.5px] text-[#333]">{episode.title}</span>
                      <span className="mt-0.5 flex items-center gap-2 font-mono text-[9.5px] text-[#9A9A95]">
                        <span>{STATUS_LABEL[episode.status] ?? episode.status}</span>
                        {episode.duration_ms > 0 ? <span>{formatClock(episode.duration_ms)}</span> : null}
                      </span>
                    </span>
                  </button>
                )
              })}
              {episodes.length === 0 ? (
                <p className="px-2 py-3 text-[10.5px] leading-4 text-[#9A9A95]">
                  选择资料后生成第一期；脚本与时间轴存 SQLite，音频可随时重生成。
                </p>
              ) : null}
            </div>
          </aside>

          <main className="flex min-w-0 flex-1 flex-col">
            {detail ? (
              <>
                <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-3">
                  <div className="min-w-0">
                    <h3 className="truncate text-[13px] font-semibold text-ink">{detail.title}</h3>
                    <p className="mt-0.5 flex flex-wrap items-center gap-2 font-mono text-[9.5px] text-[#9A9A95]">
                      <span>{STATUS_LABEL[detail.status] ?? detail.status}</span>
                      {detail.duration_ms > 0 ? <span>{formatClock(detail.duration_ms)}</span> : null}
                      {detail.doc_ids.length > 0 ? <span>{detail.doc_ids.length} 份资料</span> : null}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    {detail.status === 'failed' ? (
                      <button
                        type="button"
                        onClick={() => void handleRetry()}
                        className="inline-flex h-7 items-center gap-1 rounded px-1.5 text-[10.5px] text-[#8A5B18] transition-colors hover:bg-[#FBF2E1]"
                      >
                        <RotateCw size={12} aria-hidden="true" />
                        重试
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => void handleDelete()}
                      className={`inline-flex h-7 items-center justify-center rounded transition-colors ${
                        pendingDelete
                          ? 'gap-1 bg-[#F7E8E8] px-1.5 text-[10px] text-[#9B2C2C]'
                          : 'w-7 text-[#9A9A95] hover:bg-[#F5F5F2] hover:text-[#9B2C2C]'
                      }`}
                      aria-label={pendingDelete ? '确认删除播客' : '删除播客'}
                      title={pendingDelete ? '再次点击确认删除' : '删除播客'}
                    >
                      <Trash2 size={12} aria-hidden="true" />
                      {pendingDelete ? '确认' : null}
                    </button>
                  </div>
                </div>

                {detail.status === 'failed' ? (
                  <div className="border-b border-[#EDD0D0] bg-[#FFF8F8] px-5 py-3 text-[11px] leading-5 text-[#983434]">
                    {detail.error ?? '生成失败。'}
                  </div>
                ) : null}

                {detail.status === 'ready' && detail.audio_available ? (
                  <div className="shrink-0 border-b border-line px-5 py-3">
                    <audio
                      ref={audioRef}
                      controls
                      preload="metadata"
                      src={podcastAudioUrl(detail.id)}
                      className="w-full"
                      onTimeUpdate={(event) => setCurrentMs(event.currentTarget.currentTime * 1000)}
                    />
                  </div>
                ) : (
                  <div className="flex shrink-0 items-center gap-2 border-b border-line bg-[#FCFCFA] px-5 py-3 text-[11px] text-[#8A5B18]">
                    {detail.status === 'failed' ? (
                      <span>修复配置后可重试；脚本与时间轴不会丢失。</span>
                    ) : (
                      <>
                        <Loader2 size={13} className="animate-spin" aria-hidden="true" />
                        <span>正在生成脚本与语音，通常需要几分钟；可以关闭窗口稍后回来。</span>
                      </>
                    )}
                  </div>
                )}

                <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
                  {detail.timeline.length > 0 ? (
                    <div className="space-y-1.5">
                      {detail.timeline.map((turn) => {
                        const active = turn.index === selectedTurn
                        const isA = turn.speaker === 'A'
                        return (
                          <button
                            key={turn.index}
                            ref={(element) => {
                              turnRefs.current[turn.index] = element
                            }}
                            type="button"
                            onClick={() => seek(turn.start_ms)}
                            className={`flex w-full items-start gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors ${
                              active ? 'bg-[#F2F6FE]' : 'hover:bg-[#F8F8F6]'
                            }`}
                          >
                            <span
                              className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full font-mono text-[9px] font-medium ${
                                isA ? 'bg-[#E8EFFD] text-[#1D4ED8]' : 'bg-[#FBF2E1] text-[#8A5B18]'
                              }`}
                            >
                              {turn.speaker}
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="mb-0.5 flex items-center gap-2 font-mono text-[9px] text-[#9A9A95]">
                                <span>主持人 {turn.speaker}</span>
                                <span>{formatClock(turn.start_ms)}</span>
                              </span>
                              <span className="block text-[12px] leading-[1.65] text-[#333]">
                                {turn.text}
                              </span>
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  ) : (
                    <div className="flex h-full items-center justify-center">
                      <p className="max-w-[320px] text-center text-[11px] leading-5 text-[#9A9A95]">
                        {detail.status === 'queued' || detail.status === 'generating'
                          ? '音频生成后会显示逐句字幕。'
                          : '这期播客还没有可播放的时间轴。'}
                      </p>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="flex flex-1 items-center justify-center px-6">
                <div className="max-w-[360px] text-center">
                  <AudioLines size={22} className="mx-auto text-[#B5B5B0]" aria-hidden="true" />
                  <p className="mt-2 text-[12px] leading-5 text-[#6F6F6A]">
                    选择左侧资料，生成一期双人对谈播客。脚本与逐句时间轴保存在本地，音频可随时重新生成。
                  </p>
                </div>
              </div>
            )}
          </main>
        </div>
      </div>
    </div>
  )
}
