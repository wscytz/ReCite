import type {
  Annotation,
  ApiSettings,
  CitationMap,
  DocumentDetail,
  DocumentMeta,
  MaterialKind,
  ServerStatus,
  SnipAttachment,
  TocEntry,
} from '../types'

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

interface DocumentResponse {
  document: DocumentMeta
}

interface DocumentsResponse {
  documents: DocumentMeta[]
}

type StreamEvent =
  | { type: 'citations'; data: CitationMap }
  | { type: 'delta'; content: string }
  | { type: 'error'; message: string }
  | { type: 'done' }

export interface ChatStreamHandlers {
  onCitations: (citations: CitationMap) => void
  onDelta: (content: string) => void
  onError: (message: string) => void
  onDone: () => void
}

export async function listDocuments(): Promise<DocumentMeta[]> {
  const response = await fetch(`${API_BASE}/api/documents`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentsResponse
  return body.documents
}

export async function getDocument(docId: string): Promise<DocumentDetail> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as DocumentDetail
}

export async function uploadDocument(
  file: File,
  kind: MaterialKind,
): Promise<DocumentMeta> {
  const form = new FormData()
  form.append('file', file)
  form.append('kind', kind)
  const response = await fetch(`${API_BASE}/api/documents`, {
    method: 'POST',
    body: form,
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentResponse
  return body.document
}

export async function deleteDocument(docId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export async function reparseDocument(docId: string): Promise<DocumentMeta> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/reparse`,
    { method: 'POST' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as DocumentResponse
  return body.document
}

export async function fetchDocumentBytes(docId: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/file`,
    { signal },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return response.arrayBuffer()
}

export async function fetchStatus(): Promise<ServerStatus> {
  const response = await fetch(`${API_BASE}/api/status`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  return (await response.json()) as ServerStatus
}

export async function listAnnotations(docId: string): Promise<Annotation[]> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations`)
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { annotations: Annotation[] }
  return body.annotations
}

export async function createAnnotation(
  docId: string,
  payload: unknown,
): Promise<Annotation> {
  const response = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  const body = (await response.json()) as { annotation: Annotation }
  return body.annotation
}

export async function deleteAnnotation(docId: string, annotationId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(docId)}/annotations/${encodeURIComponent(annotationId)}`,
    { method: 'DELETE' },
  )
  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
}

export interface ChatStreamParams {
  docIds: string[]
  question: string
  settings: ApiSettings
  snip: SnipAttachment | null
  signal: AbortSignal
  handlers: ChatStreamHandlers
}

export async function streamChat({
  docIds,
  question,
  settings,
  snip,
  signal,
  handlers,
}: ChatStreamParams): Promise<void> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  if (settings.apiKey.trim()) {
    headers['X-API-Key'] = settings.apiKey.trim()
  }
  if (settings.baseUrl.trim()) {
    headers['X-Base-URL'] = settings.baseUrl.trim()
  }
  if (settings.model.trim()) {
    headers['X-Model'] = settings.model.trim()
  }
  if (settings.lightModel.trim()) {
    headers['X-Light-Model'] = settings.lightModel.trim()
  }

  const body: Record<string, unknown> = {
    doc_ids: docIds,
    question,
  }
  if (snip) {
    body.image_base64 = snip.imageBase64
    body.page = snip.page
    body.page_text = snip.pageText
    body.snip_doc_id = snip.docId
  }

  const response = await fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
  })

  if (!response.ok) {
    throw new ApiError(await extractError(response), response.status)
  }
  if (!response.body) {
    throw new ApiError('浏览器无法读取流式响应。', 0)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let isDone = false

  const handleBlock = (block: string): void => {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n')

    if (!data) {
      return
    }

    let event: StreamEvent
    try {
      event = JSON.parse(data) as StreamEvent
    } catch {
      return
    }

    if (event.type === 'citations') {
      handlers.onCitations(event.data)
    } else if (event.type === 'delta') {
      handlers.onDelta(event.content)
    } else if (event.type === 'error') {
      handlers.onError(event.message)
    } else if (event.type === 'done') {
      isDone = true
      handlers.onDone()
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        break
      }
      buffer += decoder.decode(value, { stream: true })

      let separator = /\r?\n\r?\n/.exec(buffer)
      while (separator) {
        const block = buffer.slice(0, separator.index)
        buffer = buffer.slice(separator.index + separator[0].length)
        handleBlock(block)
        separator = /\r?\n\r?\n/.exec(buffer)
      }
    }

    buffer += decoder.decode()
    if (buffer.trim()) {
      handleBlock(buffer)
    }
  } finally {
    reader.releaseLock()
  }

  if (!isDone) {
    handlers.onDone()
  }
}

export async function repairDiagram(
  kind: 'mermaid' | 'markmap',
  source: string,
  error: string,
  settings: ApiSettings,
): Promise<string | null> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (settings.apiKey.trim()) {
    headers['X-API-Key'] = settings.apiKey.trim()
  }
  if (settings.baseUrl.trim()) {
    headers['X-Base-URL'] = settings.baseUrl.trim()
  }
  if (settings.model.trim()) {
    headers['X-Model'] = settings.model.trim()
  }
  if (settings.lightModel.trim()) {
    headers['X-Light-Model'] = settings.lightModel.trim()
  }
  const response = await fetch(`${API_BASE}/api/diagrams/repair`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ kind, source, error }),
  })
  if (!response.ok) {
    return null
  }
  const body = (await response.json()) as { repaired: string | null }
  return body.repaired
}

export type { TocEntry }

async function extractError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') {
      return body.detail
    }
    if (Array.isArray(body.detail)) {
      const messages = body.detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String(item.msg)
          }
          return null
        })
        .filter((item): item is string => Boolean(item))
      if (messages.length > 0) {
        return messages.join('；')
      }
    }
  } catch {
    // Fall through to the status-based message.
  }

  if (response.status === 401) {
    return '模型服务拒绝了请求，请检查 API Key。'
  }
  if (response.status === 404) {
    return '请求的资源不存在。'
  }
  if (response.status === 409) {
    return '资料还在解析中，请稍候。'
  }
  return `请求失败（HTTP ${response.status}）。`
}
