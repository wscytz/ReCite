import { AudioLines, BookOpen, GraduationCap, LayoutDashboard, Search, Settings2 } from 'lucide-react'

interface TopBarProps {
  onOpenSearch: () => void
  onOpenSettings: () => void
  onOpenReview: () => void
  onOpenBoard: () => void
  onOpenPodcast: () => void
  reviewBadge: number
}

export function TopBar({
  onOpenSearch,
  onOpenSettings,
  onOpenReview,
  onOpenBoard,
  onOpenPodcast,
  reviewBadge,
}: TopBarProps) {
  return (
    <header className="flex h-[52px] shrink-0 items-center justify-between border-b border-line bg-white px-4 sm:px-5">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[4px] bg-ink text-white">
          <BookOpen size={13} strokeWidth={2.1} aria-hidden="true" />
        </span>
        <span className="truncate text-[13px] font-semibold tracking-[-0.01em] text-ink">
          Just a Simple Reader
        </span>
      </div>

      <div className="flex shrink-0 items-center gap-1">
        <button
          type="button"
          onClick={onOpenSearch}
          title="全文搜索（快捷键 / 或 ⌘K）"
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
        >
          <Search size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>搜索</span>
          <kbd className="hidden rounded border border-[#E1E1DC] px-1 py-[1px] font-mono text-[9px] leading-none text-[#9A9A95] sm:inline">
            /
          </kbd>
        </button>

        <button
          type="button"
          onClick={onOpenBoard}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
        >
          <LayoutDashboard size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>白板</span>
        </button>

        <button
          type="button"
          onClick={onOpenPodcast}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
        >
          <AudioLines size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>播客</span>
        </button>

        <button
          type="button"
          onClick={onOpenReview}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
        >
          <GraduationCap size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>复习</span>
          {reviewBadge > 0 ? (
            <span className="ml-0.5 rounded-full bg-[#D97706] px-1.5 py-px font-mono text-[9px] leading-4 text-white">
              {reviewBadge > 99 ? '99+' : reviewBadge}
            </span>
          ) : null}
        </button>

        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12px] text-[#4A4A4A] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
        >
          <Settings2 size={14} strokeWidth={1.9} aria-hidden="true" />
          <span>API 设置</span>
        </button>
      </div>
    </header>
  )
}
