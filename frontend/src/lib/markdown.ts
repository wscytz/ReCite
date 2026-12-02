const CITATION_PREFIX = '#cite-'
const PARTIAL_CITATION_RE = /\[c[0-9]{0,2}$/i

export function prepareMarkdown(content: string, streaming: boolean): string {
  let text = content

  if (streaming) {
    // Hide an unfinished [c / [c1 token until the closing bracket arrives.
    text = text.replace(PARTIAL_CITATION_RE, '')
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

export function citationKeyFromHref(href: string | undefined): string | null {
  if (!href || !href.startsWith(CITATION_PREFIX)) {
    return null
  }
  const key = href.slice(CITATION_PREFIX.length).toLowerCase()
  return /^c[1-6]$/.test(key) ? key : null
}
