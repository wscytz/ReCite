import type { Chunk, CitationMap } from '../types'
import { normalizeCitationBrackets } from './markdown'

function escapeInline(value: string): string {
  return value.replace(/([\\`*_\[\]])/g, '\\$1')
}

function quoteLines(text: string): string {
  return text
    .trim()
    .split(/\r?\n/)
    .map((line) => (line ? `> ${line}` : '>'))
    .join('\n')
}

export function citedKeysInAnswer(answer: string): string[] {
  const keys: string[] = []
  const seen = new Set<string>()
  const matcher = /\[(c[1-6])\]/gi
  let match: RegExpExecArray | null
  const normalized = normalizeCitationBrackets(answer)

  while ((match = matcher.exec(normalized)) !== null) {
    const key = match[1].toLowerCase()
    if (!seen.has(key)) {
      seen.add(key)
      keys.push(key)
    }
  }

  return keys
}

export function buildMarkdownCard(
  question: string,
  answer: string,
  citations: CitationMap,
): string {
  const normalizedAnswer = normalizeCitationBrackets(answer)
  const parts: string[] = [
    '## 问题',
    '',
    question.trim(),
    '',
    '## 回答',
    '',
    normalizedAnswer.trim(),
    '',
    '## 引用来源',
    '',
  ]

  const cited: Array<{ key: string; chunk: Chunk }> = []
  for (const key of citedKeysInAnswer(normalizedAnswer)) {
    const chunk = citations[key]
    if (chunk) {
      cited.push({ key, chunk })
    }
  }

  if (cited.length === 0) {
    parts.push('本次回答未标注引用。')
  } else {
    cited.forEach(({ key, chunk }, index) => {
      parts.push(
        `${index + 1}. **${escapeInline(chunk.doc_name)}** · 第 ${chunk.page} 页 · \`[${key}]\``,
        '',
        '> [!quote]',
        quoteLines(chunk.text),
        '',
      )
    })
  }

  return `${parts.join('\n').trim()}\n`
}
