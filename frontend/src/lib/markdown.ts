const CITATION_PREFIX = '#cite-'
const PARTIAL_CITATION_RE = /(\[|［)c[0-9]{0,2}$/i
const CODE_RE = /(```[\s\S]*?```|`[^`\n]*`)/g

export function normalizeCitationBrackets(text: string): string {
  // Some Chinese models emit fullwidth brackets around citations; normalize
  // them so the badge parser and copy/export paths see the same protocol.
  return text.replace(/［(c[1-6])］/gi, '[$1]')
}

function outsideCode(text: string, transform: (part: string) => string): string {
  // Code samples often explain citation syntax; never rewrite their contents.
  return text
    .split(CODE_RE)
    .map((part, index) => (index % 2 === 0 ? transform(part) : part))
    .join('')
}

export function prepareMarkdown(content: string, streaming: boolean): string {
  let text = outsideCode(content, normalizeCitationBrackets)

  if (streaming) {
    // Hide an unfinished [c / [c1 token until the closing bracket arrives.
    text = outsideCode(text, (part) => part.replace(PARTIAL_CITATION_RE, ''))
    // An unclosed code fence would render half a diagram; hold it back.
    text = bufferUnclosedFence(text)
  }

  return outsideCode(text, (part) =>
    part.replace(
      /\[(c[1-6])\]([。，；：、！？.,;:!?])?/gi,
      (_match, key: string, trailingPunctuation: string | undefined) => {
        const lower = key.toLowerCase()
        const suffix = trailingPunctuation ?? ''
        return `[${lower}${suffix}](${CITATION_PREFIX}${lower})`
      },
    ),
  )
}

function bufferUnclosedFence(text: string): string {
  const lines = text.split('\n')
  let open = false
  let openingLine = -1

  for (let index = 0; index < lines.length; index += 1) {
    if (lines[index].trimStart().startsWith('```')) {
      if (open) {
        open = false
      } else {
        open = true
        openingLine = index
      }
    }
  }

  if (!open || openingLine < 0) {
    return text
  }
  const language = lines[openingLine].trimStart().slice(3).trim().toLowerCase()
  const placeholder =
    language === 'artifact'
      ? '（交互实验生成中…）'
      : ['chart', 'compare', 'quiz'].includes(language)
        ? '（组件生成中…）'
        : '（图表生成中…）'
  return [...lines.slice(0, openingLine), '', placeholder].join('\n')
}

export function citationKeyFromHref(href: string | undefined): string | null {
  if (!href || !href.startsWith(CITATION_PREFIX)) {
    return null
  }
  const key = href.slice(CITATION_PREFIX.length).toLowerCase()
  return /^c[1-6]$/.test(key) ? key : null
}
