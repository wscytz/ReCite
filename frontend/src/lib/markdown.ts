const CITATION_PREFIX = '#cite-'
const PARTIAL_CITATION_RE = /\[c[0-9]{0,2}$/i

export function prepareMarkdown(content: string, streaming: boolean): string {
  // Some Chinese models emit fullwidth brackets around citations; normalize
  // them so the badge parser and copy/export paths see the same protocol.
  let text = content.replace(/［(c[1-6])］/gi, '[$1]')

  if (streaming) {
    // Hide an unfinished [c / [c1 token until the closing bracket arrives.
    text = text.replace(PARTIAL_CITATION_RE, '')
    // An unclosed code fence would render half a diagram; hold it back.
    text = bufferUnclosedFence(text)
  }

  return text.replace(
    /\[(c[1-6])\]([。，；：、！？.,;:!?])?/gi,
    (_match, key: string, trailingPunctuation: string | undefined) => {
      const lower = key.toLowerCase()
      const suffix = trailingPunctuation ?? ''
      return `[${lower}${suffix}](${CITATION_PREFIX}${lower})`
    },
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
