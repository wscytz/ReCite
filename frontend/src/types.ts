export type BBox = [number, number, number, number]

export type MaterialKind = 'textbook' | 'reference'

export interface Chunk {
  id: string
  doc_id: string
  doc_name: string
  page: number
  text: string
  bboxes: BBox[]
}

export type CitationMap = Record<string, Chunk>

export interface DocumentMeta {
  id: string
  name: string
  kind: MaterialKind
  pages: number
  chunk_count: number
  size: number
  created_at: string
}

export interface SnipAttachment {
  id: string
  docId: string
  docName: string
  page: number
  imageBase64: string
  previewUrl: string
  pageText: string
  width: number
  height: number
}

export interface ApiSettings {
  baseUrl: string
  apiKey: string
  model: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: CitationMap
  attachment?: SnipAttachment
  streaming?: boolean
  error?: string
}

export interface HighlightTarget {
  chunk: Chunk
  nonce: number
  kind: MaterialKind
}
