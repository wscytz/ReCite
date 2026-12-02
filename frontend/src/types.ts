export type BBox = [number, number, number, number]

export type MaterialKind = 'textbook' | 'reference'
export type DocumentFormat = 'pdf' | 'epub'
export type DocumentStatus = 'queued' | 'parsing' | 'indexing' | 'ready' | 'failed'
export type IndexState = 'none' | 'fts' | 'vector'

export interface Chunk {
  id: string
  doc_id: string
  doc_name: string
  page: number
  text: string
  bboxes: BBox[]
  cfi?: string
  heading?: string
}

export type CitationMap = Record<string, Chunk>

export interface DocumentMeta {
  id: string
  name: string
  kind: MaterialKind
  format: DocumentFormat
  pages: number
  chunk_count: number
  size: number
  created_at: string
  status: DocumentStatus
  error: string | null
  parser: string | null
  index_state: IndexState
}

export interface TocEntry {
  label: string
  href: string
  level: string
}

export interface DocumentDetail {
  document: DocumentMeta
  toc: TocEntry[]
}

export interface ServerStatus {
  worker_alive: boolean
  pending_jobs: number
  embedding: { configured: boolean; model: string | null; indexed_documents: number }
  parser: { pdf: string; docling: boolean }
}

export interface TextQuoteSelector {
  type: 'TextQuoteSelector'
  exact: string
  prefix: string
  suffix: string
}

export interface FragmentSelector {
  type: 'FragmentSelector'
  conformsTo?: string
  value: string
}

export interface SvgSelector {
  type: 'SVGSelector'
  value: string
}

export type AnnotationSelector = FragmentSelector | SvgSelector | TextQuoteSelector

export interface AnnotationTarget {
  source?: string
  selector: AnnotationSelector[]
}

export interface AnnotationBody {
  type: 'TextualBody'
  purpose: string
  value: string
}

export interface Annotation {
  '@context'?: string
  id: string
  type?: string
  motivation: string
  created?: string
  modified?: string
  target: AnnotationTarget
  body?: AnnotationBody[]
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
  bbox?: BBox
}

export interface ApiSettings {
  baseUrl: string
  apiKey: string
  model: string
  lightModel: string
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
