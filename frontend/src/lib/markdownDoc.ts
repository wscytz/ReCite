import type {
  CardSource,
  DocumentMeta,
  ExplainMode,
  ExplainResponse,
  ExplainVerdict,
  MarkdownSection,
} from '../types'

export const EXPLAIN_MODE_META: Record<
  ExplainMode,
  { label: string; shortLabel: string; description: string }
> = {
  hint: {
    label: '渐进提示',
    shortLabel: '提示',
    description: '分层给思路提示，先不剧透完整答案或代码',
  },
  expand: {
    label: '展开补全',
    shortLabel: '展开',
    description: '补齐背景、因果与易混对比，保留原文锚点',
  },
  verify: {
    label: '对照核查',
    shortLabel: '核查',
    description: '对照库内其他资料与事实，排查错字与过度简化',
  },
}

export const VERDICT_META: Record<
  ExplainVerdict,
  { label: string; badgeClass: string }
> = {
  supported: {
    label: '已核实',
    badgeClass: 'bg-[#DCFCE7] text-[#166534] border-[#BBF7D0]',
  },
  partial: {
    label: '部分成立 / 有小瑕',
    badgeClass: 'bg-[#FEF3C7] text-[#92400E] border-[#FDE68A]',
  },
  caution: {
    label: '应试捷径 / 需留意边界',
    badgeClass: 'bg-[#FFEDD5] text-[#9A3412] border-[#FED7AA]',
  },
  conflict: {
    label: '发现矛盾 / 疑似错误',
    badgeClass: 'bg-[#FEE2E2] text-[#991B1B] border-[#FECACA]',
  },
  unverified: {
    label: '无原书对照 / 待核查',
    badgeClass: 'bg-[#F3F4F6] text-[#4B5563] border-[#E5E7EB]',
  },
}

export interface SectionSubtree {
  markdown: string
  lineStart: number
  lineEnd: number
  childCount: number
}

/**
 * Collect a section together with all immediately following descendant sections
 * (higher heading level), so asking about "## T3 出行计划" sends its full
 * problem statement, I/O format, constraints and samples rather than only the
 * two-line heading block.
 */
export function collectSectionSubtree(
  sections: MarkdownSection[],
  sectionNumber: number,
  maxChars = 6000,
): SectionSubtree | null {
  const startIndex = sections.findIndex((item) => item.section === sectionNumber)
  if (startIndex < 0) {
    return null
  }
  const root = sections[startIndex]
  const parts: string[] = [root.markdown]
  let lineEnd = root.line_end
  let childCount = 0
  let totalChars = root.markdown.length

  if (root.level > 0) {
    for (let idx = startIndex + 1; idx < sections.length; idx += 1) {
      const candidate = sections[idx]
      if (candidate.level <= root.level) {
        break
      }
      childCount += 1
      lineEnd = candidate.line_end
      const addition = `\n\n${candidate.markdown}`
      if (totalChars + addition.length <= maxChars) {
        parts.push(candidate.markdown)
        totalChars += addition.length
      } else if (totalChars < maxChars) {
        const remaining = maxChars - totalChars
        if (remaining > 80) {
          parts.push(candidate.markdown.slice(0, remaining) + '\n…（后续内容已截断）')
          totalChars = maxChars
        }
      }
    }
  }

  return {
    markdown: parts.join('\n\n'),
    lineStart: root.line_start,
    lineEnd,
    childCount,
  }
}

export function formatMarginNoteForPin(
  result: ExplainResponse,
  revealedLayers: number,
): string {
  const modeLabel = EXPLAIN_MODE_META[result.mode].label
  const verdictLabel = result.verdict ? ` · ${VERDICT_META[result.verdict].label}` : ''
  const lines: string[] = [`[${modeLabel}${verdictLabel}] ${result.summary}`]

  const count = Math.max(1, Math.min(revealedLayers, result.layers.length))
  for (const layer of result.layers.slice(0, count)) {
    lines.push('', `${layer.title}：`, layer.body)
  }
  if (result.caveats.length > 0) {
    lines.push('', '留意 / 核查提醒：')
    for (const caveat of result.caveats) {
      lines.push(`- ${caveat}`)
    }
  }
  if (result.check_question) {
    lines.push('', `自测问题：${result.check_question}`)
  }
  return lines.join('\n').trim().slice(0, 7800)
}

export function buildCardFromMarginNote(input: {
  doc: DocumentMeta
  section: number
  heading: string
  quote: string
  result: ExplainResponse
  revealedLayers: number
}): { front: string; back: string; source: CardSource } {
  const shortHeading = input.heading.split(' > ').pop() || `第 ${input.section} 节`
  const front = input.result.check_question
    ? `${shortHeading}：${input.result.check_question}`
    : `理解《${input.doc.name}》${shortHeading}：${input.quote.replace(/\s+/g, ' ').trim().slice(0, 90)}`
  const back = formatMarginNoteForPin(input.result, input.revealedLayers)
  return {
    front: front.slice(0, 400),
    back: back.slice(0, 7800),
    source: {
      doc_id: input.doc.id,
      doc_name: input.doc.name,
      page: input.section,
      quote: input.quote.replace(/\s+/g, ' ').trim().slice(0, 240),
    },
  }
}

export function buildFollowUpPrompt(input: {
  docName: string
  heading: string
  quote: string
  mode: ExplainMode
  result?: ExplainResponse | null
}): string {
  const loc = input.heading ? `《${input.docName}》· ${input.heading}` : `《${input.docName}》`
  const excerpt = input.quote.trim().slice(0, 900)
  const intent =
    input.mode === 'hint'
      ? '请用苏格拉底渐进引导的方式带我一步步想通这段内容（先提问启发，不要一次剧透完整解答）：'
      : input.mode === 'verify'
        ? '请结合资料库里的其他原书，进一步帮我核查这段内容有没有错漏或简化偏差：'
        : '请帮我深入展开讲解这段内容，并举一个具体例子：'
  const summaryNote = input.result?.summary ? `\n\n此前伴读边注结论：${input.result.summary}` : ''
  return `${intent}\n\n来源：${loc}\n\n${excerpt}${summaryNote}`
}

export function suggestMarkdownNoteTitle(question: string, answer: string): string {
  const headingMatch = /^#{1,3}\s+(.+)$/m.exec(answer)
  // A leading bold phrase ("**高贵的单纯**") is the next best title after a heading.
  const boldMatch = /^\s*\*\*(.{4,48}?)\*\*/.exec(answer)
  const raw = (headingMatch?.[1] || boldMatch?.[1] || question || 'AI 整理笔记')
    .replace(/[`*_#<>:"/\\|?*\n\r]+/g, ' ')
    .replace(/\s+/g, ' ')
    .replace(/[？?。.!！,，、:：;；]+$/g, '')
    .trim()
  const clipped = raw.slice(0, 48).trim().replace(/[？?。.!！,，、:：;；]+$/g, '') || 'AI 整理笔记'
  return `${clipped}.md`
}
