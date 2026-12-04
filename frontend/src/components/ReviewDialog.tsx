import { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import {
  Archive,
  Check,
  Download,
  ExternalLink,
  FileJson,
  Highlighter,
  Loader2,
  Package,
  RotateCcw,
  RotateCw,
  Send,
  X,
} from 'lucide-react'
import {
  createDeck,
  deleteCard,
  deleteDeck,
  fetchChunk,
  fetchIntegrationsStatus,
  fetchReviewQueue,
  fetchReviewStats,
  fetchReviewSummary,
  listCards,
  pushCardsToAnki,
  rateCard,
  undoCardRating,
  updateCard,
  updateDeck,
} from '../lib/api'
import type { ChartSpec } from '../lib/declarative'
import type {
  AnkiBridgeStatus,
  AnkiPushResult,
  Chunk,
  ReviewCard,
  ReviewStats,
  ReviewSummary,
} from '../types'

const ChartBlock = lazy(() =>
  import('./ChartBlock').then((module) => ({ default: module.ChartBlock })),
)

interface ReviewDialogProps {
  open: boolean
  onClose: () => void
  onChanged: () => void
  onJump?: (chunk: Chunk) => void
}

type Tab = 'inbox' | 'review' | 'stats'

const RATING_PALETTE = ['#983434', '#D97706', '#2563EB', '#2F6B43']
const DEFAULT_DECK_ID = 'default'

const RATING_OPTIONS = [
  { rating: 1 as const, label: '重来', className: 'border-[#E7C6C6] bg-[#FFF7F7] text-[#983434] hover:bg-[#FBEAEA]' },
  { rating: 2 as const, label: '困难', className: 'border-[#E6D8BC] bg-[#FFFBF2] text-[#8A5B18] hover:bg-[#FBF2E1]' },
  { rating: 3 as const, label: '良好', className: 'border-[#BFD2F4] bg-[#F6F9FF] text-[#1D4ED8] hover:bg-[#EAF1FE]' },
  { rating: 4 as const, label: '简单', className: 'border-[#C9E2CF] bg-[#F6FBF7] text-[#2F6B43] hover:bg-[#EAF5EE]' },
]

function formatDue(value: string | null): string {
  if (!value) {
    return ''
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return date.toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function daysUntil(examDate: string | null): number | null {
  if (!examDate) {
    return null
  }
  const exam = new Date(`${examDate}T00:00:00`)
  if (Number.isNaN(exam.getTime())) {
    return null
  }
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  return Math.round((exam.getTime() - today.getTime()) / 86_400_000)
}

function StatTile({
  label,
  value,
  suffix,
}: {
  label: string
  value: number | string
  suffix?: string
}) {
  return (
    <div className="rounded-md border border-line bg-[#FCFCFA] px-2.5 py-2">
      <p className="text-[9.5px] tracking-[0.04em] text-[#6F6F6A]">{label}</p>
      <p className="mt-0.5 font-mono text-[16px] tabular-nums text-ink">
        {value}
        {suffix ? (
          <span className="ml-0.5 text-[10px] font-normal text-muted">
            {suffix}
          </span>
        ) : null}
      </p>
    </div>
  )
}

function CardSourceLine({
  card,
  onJump,
  busy,
}: {
  card: ReviewCard
  onJump?: (card: ReviewCard) => void
  busy: boolean
}) {
  const source = card.source
  if (!source.doc_name && !source.chunk_id && !source.session_id) {
    return null
  }
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-2">
      <p className="font-mono text-[9.5px] leading-4 text-[#7C7C77]">
        {source.doc_name}
        {source.page ? ` · 第 ${source.page} 页` : ''}
        {source.session_id ? ' · 来自深学会话' : ''}
      </p>
      {source.chunk_id && onJump ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => onJump(card)}
          className="inline-flex h-5 items-center gap-1 rounded px-1 text-[10px] text-accent transition-colors hover:bg-[#EEF3FE] disabled:opacity-40"
        >
          <ExternalLink size={10} aria-hidden="true" />
          跳到原文
        </button>
      ) : null}
    </div>
  )
}

export function ReviewDialog({
  open,
  onClose,
  onChanged,
  onJump,
}: ReviewDialogProps) {
  const [tab, setTab] = useState<Tab>('inbox')
  const [summary, setSummary] = useState<ReviewSummary | null>(null)
  const [pending, setPending] = useState<ReviewCard[]>([])
  const [queue, setQueue] = useState<ReviewCard[]>([])
  const [stats, setStats] = useState<ReviewStats | null>(null)
  const [selectedDeckId, setSelectedDeckId] = useState<string | null>(null)
  const [newDeckName, setNewDeckName] = useState('')
  const [query, setQuery] = useState('')
  const [edits, setEdits] = useState<Record<string, { front: string; back: string }>>({})
  const [examDate, setExamDate] = useState('')
  const [revealed, setRevealed] = useState(false)
  const [lastReviewed, setLastReviewed] = useState<ReviewCard | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ankiStatus, setAnkiStatus] = useState<AnkiBridgeStatus | null>(null)
  const [ankiLoading, setAnkiLoading] = useState(false)
  const [ankiDeckName, setAnkiDeckName] = useState('')
  const [ankiPushing, setAnkiPushing] = useState(false)
  const [ankiResult, setAnkiResult] = useState<AnkiPushResult | null>(null)
  const [ankiError, setAnkiError] = useState<string | null>(null)

  const probeAnki = async () => {
    setAnkiLoading(true)
    setAnkiError(null)
    try {
      const integrations = await fetchIntegrationsStatus()
      setAnkiStatus(integrations.anki)
      setAnkiDeckName((current) => current || integrations.anki.default_deck)
    } catch {
      setAnkiStatus(null)
    } finally {
      setAnkiLoading(false)
    }
  }

  useEffect(() => {
    if (!open || tab !== 'stats') {
      return
    }
    setAnkiResult(null)
    void probeAnki()
  }, [open, tab])

  const handleAnkiPush = async () => {
    if (ankiPushing) {
      return
    }
    setAnkiPushing(true)
    setAnkiError(null)
    setAnkiResult(null)
    try {
      const result = await pushCardsToAnki({
        deck_name: ankiDeckName.trim() || undefined,
        status: 'active',
      })
      setAnkiResult(result)
    } catch (caught) {
      setAnkiError(caught instanceof Error ? caught.message : '推送到 AnkiConnect 失败。')
    } finally {
      setAnkiPushing(false)
    }
  }

  const refresh = async (preferredDeckId?: string) => {
    const nextSummary = await fetchReviewSummary()
    const targetDeckId =
      preferredDeckId &&
      nextSummary.decks.some((item) => item.id === preferredDeckId)
        ? preferredDeckId
        : selectedDeckId &&
            nextSummary.decks.some((item) => item.id === selectedDeckId)
          ? selectedDeckId
          : nextSummary.decks[0]?.id ?? null
    const [nextPending, nextQueue, nextStats] = await Promise.all([
      listCards('pending'),
      fetchReviewQueue(targetDeckId ?? undefined),
      fetchReviewStats(30),
    ])
    setSummary(nextSummary)
    setPending(nextPending)
    setQueue(nextQueue)
    setStats(nextStats)
    setSelectedDeckId(targetDeckId)
    const targetDeck = nextSummary.decks.find((item) => item.id === targetDeckId)
    setExamDate(targetDeck?.exam_date ?? '')
    setEdits((current) => {
      const next: Record<string, { front: string; back: string }> = {}
      for (const card of nextPending) {
        next[card.id] = current[card.id] ?? { front: card.front, back: card.back }
      }
      return next
    })
  }

  useEffect(() => {
    if (!open) {
      return
    }
    let cancelled = false
    setError(null)
    refresh()
      .then(() => {
        if (cancelled) {
          return
        }
        setRevealed(false)
        setQuery('')
      })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : '无法读取复习数据。')
        }
      })
    return () => {
      cancelled = true
    }
  }, [open])

  useEffect(() => {
    if (!open) {
      return
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  const currentCard = queue[0] ?? null
  const deck =
    summary?.decks.find((item) => item.id === selectedDeckId) ??
    summary?.decks[0] ??
    null
  const visiblePending = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) {
      return pending
    }
    return pending.filter((card) =>
      `${card.front}\n${card.back}`.toLowerCase().includes(needle),
    )
  }, [pending, query])
  const readiness = useMemo(() => {
    if (!deck || deck.readiness === null || deck.readiness === undefined) {
      return null
    }
    return Math.round(deck.readiness * 100)
  }, [deck])
  const examDays = daysUntil(deck?.exam_date ?? null)

  const dailySpec = useMemo<ChartSpec | null>(() => {
    if (!stats) {
      return null
    }
    return {
      type: 'bar',
      title: `近 ${stats.days} 天复习`,
      x: stats.daily.map((day) => day.date.slice(5)),
      series: [
        { name: '重来', data: stats.daily.map((day) => day.again) },
        { name: '困难', data: stats.daily.map((day) => day.hard) },
        { name: '良好', data: stats.daily.map((day) => day.good) },
        { name: '简单', data: stats.daily.map((day) => day.easy) },
      ],
      yLabel: '次',
    }
  }, [stats])

  const forecastSpec = useMemo<ChartSpec | null>(() => {
    if (!stats) {
      return null
    }
    return {
      type: 'bar',
      title: '未来 7 天到期',
      x: stats.forecast.map((day) => day.date.slice(5)),
      series: [{ name: '到期', data: stats.forecast.map((day) => day.due) }],
      yLabel: '张',
    }
  }, [stats])

  const retentionLabel =
    stats && stats.retention !== null
      ? `${Math.round(stats.retention * 100)}%`
      : '—'

  const run = async (action: () => Promise<void>) => {
    if (busy) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      await action()
      await refresh()
      onChanged()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '操作失败。')
    } finally {
      setBusy(false)
    }
  }

  const savePending = (card: ReviewCard, activate: boolean) =>
    run(async () => {
      const edit = edits[card.id] ?? { front: card.front, back: card.back }
      await updateCard(card.id, {
        front: edit.front,
        back: edit.back,
        ...(activate ? { status: 'active' as const } : {}),
      })
    })

  const discard = (card: ReviewCard) => run(async () => deleteCard(card.id))

  const rate = (rating: 1 | 2 | 3 | 4) =>
    run(async () => {
      if (!currentCard) {
        return
      }
      const rated = await rateCard(currentCard.id, rating)
      setLastReviewed(rated)
      setRevealed(false)
    })

  const undo = () =>
    run(async () => {
      if (!lastReviewed) {
        return
      }
      await undoCardRating(lastReviewed.id)
      setLastReviewed(null)
    })

  const jumpToSource = async (card: ReviewCard) => {
    const chunkId = card.source.chunk_id
    if (!chunkId || !onJump || busy) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      const chunk = await fetchChunk(chunkId)
      onJump(chunk)
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '无法读取原文片段。')
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (!open || tab !== 'review') {
      return
    }
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target
      if (
        target instanceof HTMLElement &&
        ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)
      ) {
        return
      }
      if (
        currentCard &&
        !revealed &&
        (event.key === ' ' || event.key === 'Enter')
      ) {
        event.preventDefault()
        setRevealed(true)
        return
      }
      if (
        currentCard &&
        revealed &&
        ['1', '2', '3', '4'].includes(event.key)
      ) {
        event.preventDefault()
        void rate(Number(event.key) as 1 | 2 | 3 | 4)
        return
      }
      if (event.key.toLowerCase() === 'u' && lastReviewed) {
        event.preventDefault()
        void undo()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, tab, currentCard, revealed, lastReviewed, busy, rate, undo])

  const saveExam = (clear: boolean) =>
    run(async () => {
      if (!deck) {
        return
      }
      await updateDeck(deck.id, {
        exam_date: clear || !examDate ? null : examDate,
        clear_exam_date: clear || !examDate,
      })
    })

  const changeDeck = async (deckId: string) => {
    if (busy || deckId === selectedDeckId) {
      return
    }
    setSelectedDeckId(deckId)
    const target = summary?.decks.find((item) => item.id === deckId)
    setExamDate(target?.exam_date ?? '')
    setBusy(true)
    setError(null)
    try {
      setQueue(await fetchReviewQueue(deckId))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '无法读取该牌组。')
    } finally {
      setBusy(false)
    }
  }

  const createDeckFromInput = async () => {
    const name = newDeckName.trim()
    if (!name || busy) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      const created = await createDeck(name)
      setNewDeckName('')
      await refresh(created.id)
      onChanged()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '新建牌组失败。')
    } finally {
      setBusy(false)
    }
  }

  const removeDeck = async () => {
    if (!deck || deck.id === DEFAULT_DECK_ID || busy) {
      return
    }
    setBusy(true)
    setError(null)
    try {
      await deleteDeck(deck.id)
      await refresh()
      onChanged()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '删除牌组失败。')
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return null
  }

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-black/25 p-4"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="review-title"
        className="flex max-h-[86vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-line bg-white shadow-[0_24px_70px_rgba(0,0,0,0.22)]"
      >
        <div className="flex h-12 shrink-0 items-center justify-between border-b border-line px-4">
          <div className="flex items-baseline gap-2.5">
            <h2 id="review-title" className="text-[13.5px] font-semibold text-ink">
              复习与卡片
            </h2>
            <span className="font-mono text-[10px] text-[#6F6F6A]">
              待审 {summary?.pending_cards ?? 0} · 到期 {summary?.due_cards ?? 0} · 准备度{' '}
              {readiness === null ? '—' : `${readiness}%`} · 累计复习{' '}
              {summary?.total_reviews ?? 0}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭复习面板"
            className="flex h-7 w-7 items-center justify-center rounded-md text-muted transition-colors hover:bg-[#F5F5F2] hover:text-ink"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>

        <div className="flex shrink-0 items-center gap-1 border-b border-line px-4 py-2">
          {(
            [
              { value: 'inbox', label: `待审收件箱 ${pending.length}` },
              { value: 'review', label: `今日复习 ${queue.length}` },
              { value: 'stats', label: '统计' },
            ] as const
          ).map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => setTab(option.value)}
              aria-pressed={tab === option.value}
              className={`h-7 rounded-md px-2.5 text-[11.5px] transition-colors ${
                tab === option.value
                  ? 'bg-ink text-white'
                  : 'text-[#5C5C57] hover:bg-[#F4F4F1] hover:text-ink'
              }`}
            >
              {option.label}
            </button>
          ))}
          {error ? (
            <span className="ml-auto truncate text-[11px] text-[#983434]" role="alert">
              {error}
            </span>
          ) : null}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {tab === 'inbox' ? (
            pending.length === 0 ? (
              <p className="py-10 text-center text-[12px] text-muted">
                收件箱是空的。深学模式中答错或查看解析后，卡片草稿会出现在这里。
              </p>
            ) : (
              <div className="flex flex-col gap-3">
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="搜索正面或背面…"
                  className="h-7 w-full rounded-md border border-line bg-white px-2 text-[11px] text-ink placeholder:text-[#9A9A95] focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
                />
                {visiblePending.length === 0 ? (
                  <p className="py-6 text-center text-[11.5px] text-muted">
                    没有匹配的卡片
                  </p>
                ) : (
                  visiblePending.map((card) => {
                  const edit = edits[card.id] ?? { front: card.front, back: card.back }
                  return (
                    <article
                      key={card.id}
                      className="rounded-lg border border-line bg-[#FCFCFA] p-3"
                    >
                      <label className="block text-[10px] font-medium tracking-[0.04em] text-[#6F6F6A]">
                        正面 · 问题
                      </label>
                      <textarea
                        value={edit.front}
                        onChange={(event) =>
                          setEdits((current) => ({
                            ...current,
                            [card.id]: { ...edit, front: event.target.value },
                          }))
                        }
                        rows={2}
                        className="mt-1 block w-full resize-y rounded-md border border-line bg-white px-2 py-1.5 text-[12.5px] leading-[1.6] text-ink focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
                      />
                      <label className="mt-2 block text-[10px] font-medium tracking-[0.04em] text-[#6F6F6A]">
                        背面 · 答案
                      </label>
                      <textarea
                        value={edit.back}
                        onChange={(event) =>
                          setEdits((current) => ({
                            ...current,
                            [card.id]: { ...edit, back: event.target.value },
                          }))
                        }
                        rows={4}
                        className="mt-1 block w-full resize-y rounded-md border border-line bg-white px-2 py-1.5 text-[12.5px] leading-[1.6] text-ink focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
                      />
                      <CardSourceLine
                        card={card}
                        onJump={onJump ? jumpToSource : undefined}
                        busy={busy}
                      />
                      <div className="mt-1.5 flex items-center gap-1.5">
                        <label
                          htmlFor={`deck-${card.id}`}
                          className="text-[10px] text-[#6F6F6A]"
                        >
                          牌组
                        </label>
                        <select
                          id={`deck-${card.id}`}
                          value={card.deck_id}
                          disabled={busy}
                          onChange={(event) =>
                            void run(async () => {
                              await updateCard(card.id, {
                                deck_id: event.target.value,
                              })
                            })
                          }
                          className="h-6 rounded border border-line bg-white px-1 text-[10.5px] text-ink focus:border-accent/50 focus:outline-none"
                        >
                          {summary?.decks.map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => savePending(card, true)}
                          className="inline-flex h-7 items-center gap-1.5 rounded-md bg-ink px-2.5 text-[11px] text-white transition-colors hover:bg-[#2E2E2E] disabled:opacity-40"
                        >
                          <Check size={12} aria-hidden="true" />
                          保存并启用
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => savePending(card, false)}
                          className="inline-flex h-7 items-center rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:opacity-40"
                        >
                          仅保存
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => discard(card)}
                          className="inline-flex h-7 items-center rounded-md px-2 text-[11px] text-[#983434] transition-colors hover:bg-[#FFF3F3] disabled:opacity-40"
                        >
                          弃用
                        </button>
                      </div>
                    </article>
                  )
                  })
                )}
              </div>
            )
          ) : tab === 'stats' ? (
            <div className="flex flex-col gap-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <StatTile
                  label={`近 ${stats?.days ?? 30} 天复习`}
                  value={stats?.reviews_in_window ?? 0}
                  suffix="次"
                />
                <StatTile label="记得率" value={retentionLabel} />
                <StatTile label="活跃卡片" value={stats?.active_cards ?? 0} suffix="张" />
                <StatTile label="今日到期" value={stats?.due_today ?? 0} suffix="张" />
              </div>

              {!stats ? (
                <p className="py-8 text-center text-[11.5px] text-muted">
                  正在读取统计…
                </p>
              ) : stats.reviews_in_window === 0 ? (
                <p className="py-8 text-center text-[11.5px] text-muted">
                  还没有复习记录。完成一次复习后，这里会出现每日复习量与到期预测。
                </p>
              ) : (
                <Suspense
                  fallback={
                    <div className="rounded-md border border-line bg-[#FAFAF8] px-2.5 py-3 text-[11px] text-muted">
                      正在加载统计图…
                    </div>
                  }
                >
                  {dailySpec ? (
                    <ChartBlock spec={dailySpec} palette={RATING_PALETTE} />
                  ) : null}
                  {forecastSpec ? (
                    <ChartBlock spec={forecastSpec} palette={['#2563EB']} />
                  ) : null}
                </Suspense>
              )}

              <p className="text-[10px] leading-4 text-[#7C7C77]">
                记得率 = 良好 + 简单 占有效复习的比例；撤销的记录仍计入活动量，但不计入记得率。到期预测按本地日历日统计。
              </p>

              <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
                <a
                  href="/api/export/cards.md"
                  download
                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
                >
                  <Download size={12} aria-hidden="true" />
                  下载卡片 Markdown
                </a>
                <a
                  href="/api/export/annotations.md"
                  download
                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
                >
                  <Highlighter size={12} aria-hidden="true" />
                  下载标注 Markdown
                </a>
                <a
                  href="/api/export/library.json"
                  download
                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
                >
                  <FileJson size={12} aria-hidden="true" />
                  下载全量 JSON
                </a>
                <a
                  href="/api/export/backup.zip"
                  download
                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
                >
                  <Archive size={12} aria-hidden="true" />
                  下载完整备份 .zip
                </a>
                <a
                  href="/api/export/cards.apkg"
                  download
                  className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1]"
                >
                  <Package size={12} aria-hidden="true" />
                  下载 Anki 卡片 .apkg
                </a>
              </div>
              <p className="text-[10px] leading-4 text-[#7C7C77]">
                备份包含 app.db 与原始资料；检索索引会在下次启动时重建。标注 Markdown 带引文与回跳链接；全量 JSON 含资料、标注、卡片、复习日志、白板与播客脚本，不含原文分块。APKG 只含已启用卡片的文本，调度状态留在本应用。请妥善保管，不要上传到公开位置。
              </p>

              <div className="rounded-lg border border-line bg-[#FCFCFA] p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-[11.5px] font-medium text-ink">
                      AnkiConnect 手动推送（可选）
                    </span>
                    {ankiStatus ? (
                      <span
                        className={`rounded-full px-2 py-px font-mono text-[9.5px] ${
                          ankiStatus.available
                            ? 'bg-[#DCFCE7] text-[#166534]'
                            : 'bg-[#EFEFEA] text-[#6F6F6A]'
                        }`}
                      >
                        {ankiStatus.available
                          ? `已连接 v${ankiStatus.version ?? 6}`
                          : '未连接 8765'}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    disabled={ankiLoading}
                    onClick={() => void probeAnki()}
                    className="inline-flex h-6 items-center gap-1 rounded px-1.5 text-[10.5px] text-muted hover:bg-[#EFEFEA] hover:text-ink disabled:opacity-40"
                  >
                    <RotateCw size={11} className={ankiLoading ? 'animate-spin' : ''} aria-hidden="true" />
                    检测
                  </button>
                </div>

                {ankiStatus?.available ? (
                  <>
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <label htmlFor="anki-deck-input" className="text-[11px] text-muted">
                      目标牌组
                    </label>
                    <input
                      id="anki-deck-input"
                      list="anki-decks-list"
                      value={ankiDeckName}
                      onChange={(event) => setAnkiDeckName(event.target.value)}
                      placeholder={ankiStatus.default_deck}
                      className="h-7 min-w-[170px] flex-1 rounded-md border border-line bg-white px-2 text-[11.5px] text-ink focus:border-accent/55 focus:outline-none"
                    />
                    <datalist id="anki-decks-list">
                      {ankiStatus.decks.map((name) => (
                        <option key={name} value={name} />
                      ))}
                    </datalist>
                    <button
                      type="button"
                      disabled={ankiPushing || (summary?.active_cards ?? 0) === 0}
                      onClick={() => void handleAnkiPush()}
                      className="inline-flex h-7 items-center gap-1.5 rounded-md bg-ink px-2.5 text-[11px] text-white transition-colors hover:bg-[#2F2F2C] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      {ankiPushing ? (
                        <Loader2 size={11} className="animate-spin" aria-hidden="true" />
                      ) : (
                        <Send size={11} aria-hidden="true" />
                      )}
                      手动推送已启用卡片 ({summary?.active_cards ?? 0})
                    </button>
                    </div>
                    <p className="mt-1.5 text-[10px] leading-4 text-[#7C7C77]">
                      写入笔记类型：{ankiStatus.note_type || 'ReCite'}
                      （首次推送自动创建；可用 backend/.env 的 ANKI_NOTE_TYPE 指定已有类型）
                    </p>
                  </>
                ) : (
                  <p className="mt-1.5 text-[11px] leading-5 text-muted">
                    {ankiStatus?.reason ||
                      '未检测到本机 AnkiConnect（127.0.0.1:8765）；可先使用上方的 .apkg 导出。'}
                  </p>
                )}

                {ankiError ? (
                  <p className="mt-2 text-[11px] text-[#983434]">{ankiError}</p>
                ) : null}

                {ankiResult ? (
                  <div className="mt-2 space-y-1">
                    <p
                      className={`text-[11px] ${
                        ankiResult.failed > 0 ? 'text-[#983434]' : 'text-[#2F6B43]'
                      }`}
                    >
                      已推送到《{ankiResult.deck}》：新增 {ankiResult.created} 张，更新{' '}
                      {ankiResult.updated} 张
                      {ankiResult.skipped > 0 ? `，跳过 ${ankiResult.skipped} 张` : ''}
                      {ankiResult.failed > 0 ? `，失败 ${ankiResult.failed} 张` : ''}（本地 FSRS
                      记录不变）。
                    </p>
                    {ankiResult.failed > 0 && ankiResult.errors.length > 0 ? (
                      <ul className="space-y-0.5 text-[10.5px] leading-4 text-[#983434]">
                        {ankiResult.errors.map((message) => (
                          <li key={message} className="break-words">
                            {message}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          ) : currentCard ? (
            <div className="mx-auto flex max-w-xl flex-col items-stretch gap-4 py-2">
              <article className="rounded-lg border border-line bg-[#FCFCFA] p-4">
                <p className="text-[10px] font-medium tracking-[0.04em] text-[#6F6F6A]">
                  问题
                </p>
                <p className="mt-1.5 whitespace-pre-wrap text-[14px] leading-[1.7] text-ink">
                  {currentCard.front}
                </p>
                {revealed ? (
                  <>
                    <p className="mt-4 text-[10px] font-medium tracking-[0.04em] text-[#6F6F6A]">
                      答案
                    </p>
                    <p className="mt-1.5 whitespace-pre-wrap border-t border-line pt-3 text-[13px] leading-[1.75] text-[#2F2F2C]">
                      {currentCard.back}
                    </p>
                    {currentCard.source.doc_name || currentCard.source.chunk_id ? (
                      <CardSourceLine
                        card={currentCard}
                        onJump={onJump ? jumpToSource : undefined}
                        busy={busy}
                      />
                    ) : null}
                  </>
                ) : null}
              </article>

              {!revealed ? (
                <button
                  type="button"
                  onClick={() => setRevealed(true)}
                  className="h-9 rounded-md bg-ink text-[12.5px] font-medium text-white transition-colors hover:bg-[#2E2E2E]"
                >
                  显示答案
                </button>
              ) : (
                <div className="grid grid-cols-4 gap-1.5">
                  {RATING_OPTIONS.map((option) => (
                    <button
                      key={option.rating}
                      type="button"
                      disabled={busy}
                      onClick={() => rate(option.rating)}
                      className={`h-9 rounded-md border text-[12px] font-medium transition-colors disabled:opacity-40 ${option.className}`}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              )}

              <p className="text-center text-[10px] text-[#9A9A95]">
                空格显示答案 · 1–4 评分 · U 撤销
              </p>

              <div className="flex items-center justify-between text-[10.5px] text-[#6F6F6A]">
                <span>
                  {currentCard.fsrs
                    ? `已复习 ${currentCard.fsrs.reps} 次 · 到期 ${formatDue(currentCard.fsrs.due)}`
                    : ''}
                </span>
                {lastReviewed ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={undo}
                    className="inline-flex h-6 items-center gap-1 rounded px-1.5 text-[10.5px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:opacity-40"
                  >
                    <RotateCcw size={11} aria-hidden="true" />
                    撤销上一次评分
                  </button>
                ) : null}
              </div>
            </div>
          ) : (
            <div className="py-10 text-center">
              <p className="text-[12.5px] text-ink">今天没有到期卡片</p>
              <p className="mt-1.5 text-[11.5px] text-muted">
                启用收件箱中的卡片后，它们会按 FSRS 的间隔出现在这里。
              </p>
              {lastReviewed ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={undo}
                  className="mt-4 inline-flex h-7 items-center gap-1 rounded-md border border-line px-2 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:opacity-40"
                >
                  <RotateCcw size={11} aria-hidden="true" />
                  撤销上一次评分
                </button>
              ) : null}
            </div>
          )}
        </div>

        <div className="shrink-0 border-t border-line bg-[#FCFCFA] px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <label
              htmlFor="deck-select"
              className="text-[11px] font-medium text-[#4A4A4A]"
            >
              牌组
            </label>
            <select
              id="deck-select"
              value={deck?.id ?? ''}
              onChange={(event) => void changeDeck(event.target.value)}
              disabled={busy || !summary}
              className="h-7 rounded-md border border-line bg-white px-1.5 text-[11px] text-ink focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
            >
              {summary?.decks.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            <input
              value={newDeckName}
              onChange={(event) => setNewDeckName(event.target.value)}
              maxLength={80}
              placeholder="新牌组名称"
              className="h-7 w-28 rounded-md border border-line bg-white px-1.5 text-[11px] text-ink placeholder:text-[#9A9A95] focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
            />
            <button
              type="button"
              disabled={!newDeckName.trim() || busy}
              onClick={() => void createDeckFromInput()}
              className="h-7 rounded-md border border-line bg-white px-2 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:opacity-40"
            >
              新建
            </button>
            {deck && deck.id !== DEFAULT_DECK_ID ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => void removeDeck()}
                className="h-7 rounded-md px-1.5 text-[11px] text-[#983434] transition-colors hover:bg-[#FFF3F3] disabled:opacity-40"
              >
                删除牌组
              </button>
            ) : null}
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <label
              htmlFor="exam-date"
              className="text-[11px] font-medium text-[#4A4A4A]"
            >
              考期
            </label>
            <input
              id="exam-date"
              type="date"
              value={examDate}
              onChange={(event) => setExamDate(event.target.value)}
              className="h-7 rounded-md border border-line bg-white px-1.5 font-mono text-[11px] text-ink focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => saveExam(false)}
              className="h-7 rounded-md border border-line bg-white px-2 text-[11px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] disabled:opacity-40"
            >
              保存
            </button>
            {deck?.exam_date ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => saveExam(true)}
                className="h-7 rounded-md px-1.5 text-[11px] text-[#7C7C77] transition-colors hover:text-[#983434] disabled:opacity-40"
              >
                清除
              </button>
            ) : null}
            <span className="ml-auto text-[10.5px] text-[#6F6F6A]">
              {examDays === null
                ? `目标保留率 ${Math.round((deck?.desired_retention ?? 0.85) * 100)}%`
                : examDays < 0
                  ? '考期已过'
                  : examDays <= 30
                    ? `距考试 ${examDays} 天 · 保留率 90% · 间隔上限 ${Math.max(1, Math.floor(examDays / 2))} 天`
                    : `距考试 ${examDays} 天 · 目标保留率 ${Math.round((deck?.desired_retention ?? 0.85) * 100)}%（考前 30 天内提至 90%）`}
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}
