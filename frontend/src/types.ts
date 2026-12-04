export type BBox = [number, number, number, number]

export type MaterialKind = 'textbook' | 'reference'
export type DocumentFormat = 'pdf' | 'epub' | 'md'
export type DocumentStatus = 'queued' | 'parsing' | 'indexing' | 'ready' | 'failed'
export type IndexState = 'none' | 'fts' | 'vector'
export type ContextState = 'none' | 'queued' | 'generating' | 'ready' | 'failed'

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

export interface ExternalSource {
  provider: 'zotero' | 'ai_note' | 'manual'
  attachment_key?: string
  parent_key?: string | null
  link_mode?: string
  /** True when the document was brought in by the opt-in Zotero auto-import. */
  auto?: boolean
  /** Source document IDs when this Markdown note was compiled from library docs. */
  source_doc_ids?: string[]
}

export interface MarkdownSection {
  section: number
  level: number
  title: string
  breadcrumb: string
  line_start: number
  line_end: number
  markdown: string
  first_chunk_id?: string | null
}

export interface MarkdownDocumentPayload {
  document: DocumentMeta
  raw: string
  sections: MarkdownSection[]
}

export type ExplainMode = 'hint' | 'expand' | 'verify'
export type ExplainVerdict = 'supported' | 'partial' | 'caution' | 'conflict' | 'unverified'

export interface ExplainLayer {
  title: string
  body: string
}

export interface ExplainResponse {
  mode: ExplainMode
  verdict: ExplainVerdict | null
  summary: string
  layers: ExplainLayer[]
  caveats: string[]
  check_question: string | null
  citations: CitationMap
  compared_docs: string[]
}

export interface QueuedChatPrompt {
  id: number
  text: string
  mode?: ChatMode
}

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
  context_state?: ContextState
  context_model?: string | null
  context_error?: string | null
  context_updated_at?: string | null
  external_source?: ExternalSource | null
}

export interface ZoteroBridgeStatus {
  available: boolean
  api_base: string
  data_dir: string | null
  linked_base_dir: string | null
  reason: string | null
}

export interface AnkiBridgeStatus {
  available: boolean
  url: string
  version: number | null
  decks: string[]
  default_deck: string
  note_type?: string
  reason: string | null
}

export interface IntegrationsStatus {
  zotero: ZoteroBridgeStatus
  anki: AnkiBridgeStatus
  obsidian: ObsidianExportStatus
}

export interface ObsidianExportStatus {
  configured: boolean
  available: boolean
  dir: string | null
  reason: string | null
}

export interface ZoteroAttachmentItem {
  attachment_key: string
  parent_key: string | null
  title: string
  filename: string
  link_mode: 'imported_file' | 'linked_file' | string
  format: DocumentFormat
  content_type: string
  resolvable: boolean
  error: string | null
  zotero_url: string | null
  already_imported_doc_id: string | null
}

export interface ZoteroAutoImportStatus {
  enabled: boolean
  enabled_at: string | null
  /** Attachments recorded as "already there" when auto-import was switched on. */
  known_count: number
  auto_imported_count: number
  errors: Array<{ attachment_key: string; error: string }>
  checked_at: string | null
  /** Set while Zotero is not running; cleared by the next successful check. */
  last_error: string | null
  check_interval_seconds: number
}

export interface AnkiPushResult {
  deck: string
  created: number
  updated: number
  skipped: number
  failed: number
  errors: string[]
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

export type BoardNodeKind = 'concept' | 'source'

export type BoardNodeData = {
  text: string
  title?: string
  chunk_id?: string
  doc_id?: string
  doc_name?: string
  page?: number
}

export interface BoardNode {
  id: string
  type: BoardNodeKind
  position: { x: number; y: number }
  data: BoardNodeData
}

export interface BoardEdge {
  id: string
  source: string
  target: string
  label?: string
}

export interface BoardGraph {
  nodes: BoardNode[]
  edges: BoardEdge[]
}

export interface BoardSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  node_count: number
  edge_count: number
}

export interface BoardDetail {
  id: string
  title: string
  graph: BoardGraph
  created_at: string
  updated_at: string
}

export interface BoardSeed {
  title: string
  nodes: BoardNode[]
  edges: BoardEdge[]
}

export interface ContextualSettings {
  enabled: boolean
  available: boolean
  reason: string | null
  model: string | null
  max_doc_chars: number
  max_chunks: number
  auto: boolean
}

export interface RerankStatus {
  available: boolean
  model: string | null
  host: string | null
  reason: string | null
}

export interface PodcastStatusInfo {
  available: boolean
  reason: string | null
  tts_model: string | null
  voices: string[]
  ffmpeg: boolean
  pause_ms: number
}

export type PodcastStatus = 'queued' | 'generating' | 'ready' | 'failed'

export interface PodcastTurn {
  index: number
  speaker: 'A' | 'B'
  text: string
  start_ms: number
  end_ms: number
}

export interface PodcastSummary {
  id: string
  title: string
  doc_ids: string[]
  focus: string
  status: PodcastStatus
  error: string | null
  duration_ms: number
  audio_available: boolean
  created_at: string
  updated_at: string
}

export interface PodcastScript {
  title?: string
  turns?: Array<{ speaker: 'A' | 'B'; text: string }>
}

export interface PodcastDetail extends PodcastSummary {
  script: PodcastScript
  timeline: PodcastTurn[]
}

export interface ContextualStats extends ContextualSettings {  documents: {
    total: number
    none: number
    queued: number
    generating: number
    ready: number
    failed: number
  }
  chunks: { total: number; with_context: number }
  usage: {
    requests: number
    prompt_tokens: number
    completion_tokens: number
    cached_tokens: number
    cache_read_ratio: number
  }
  rerank: RerankStatus
  pending_jobs: number
}

export interface ServerStatus {
  worker_alive: boolean
  pending_jobs: number
  embedding: { configured: boolean; model: string | null; indexed_documents: number }
  parser: { pdf: string; docling: boolean }
  contextual: ContextualSettings
  rerank: RerankStatus
  podcast: PodcastStatusInfo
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
  tutor?: TutorState
}

export type ChatMode = 'quick' | 'socratic'

export type TutorPhase =
  | 'diagnostic'
  | 'scaffolding'
  | 'retrieval_check'
  | 'consolidation'
  | 'complete'

export type TutorVerdict = 'correct' | 'partial' | 'wrong'

export interface TutorState {
  session_id: string
  state: TutorPhase
  attempt_count: number
  turns: number
  topic: string
  verdict: TutorVerdict | null
  misconception: string | null
}

export type CardStatus = 'pending' | 'active' | 'suspended'

export interface CardSource {
  chunk_id?: string | null
  doc_id?: string | null
  doc_name?: string | null
  page?: number | null
  quote?: string | null
  session_id?: string | null
}

export interface CardFsrs {
  state: number
  due: string | null
  stability: number | null
  difficulty: number | null
  reps: number
  retrievability: number | null
}

export interface ReviewCard {
  id: string
  deck_id: string
  front: string
  back: string
  source: CardSource
  status: CardStatus
  created_at: string
  updated_at: string
  fsrs: CardFsrs | null
}

export interface Deck {
  id: string
  name: string
  exam_date: string | null
  desired_retention: number
  active_cards?: number
  due_cards?: number
  readiness?: number | null
}

export interface ReviewSummary {
  decks: Deck[]
  pending_cards: number
  due_cards: number
  active_cards: number
  total_reviews: number
  generated_at: string
}

export interface ReviewDaily {
  date: string
  again: number
  hard: number
  good: number
  easy: number
  total: number
}

export interface ReviewForecastDay {
  date: string
  due: number
}

export interface ReviewStats {
  days: number
  start: string
  end: string
  daily: ReviewDaily[]
  ratings: { again: number; hard: number; good: number; easy: number }
  reviews_in_window: number
  retention: number | null
  active_cards: number
  due_today: number
  forecast: ReviewForecastDay[]
}

export interface HighlightTarget {
  chunk: Chunk
  nonce: number
  kind: MaterialKind
}
