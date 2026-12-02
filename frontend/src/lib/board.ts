import type { BoardEdge, BoardNode, BoardSeed, ChatMessage, CitationMap } from '../types'

const MAX_SOURCES = 8
const EXCERPT_CHARS = 600
const SOURCE_CHARS = 420
const FENCE = /```[\s\S]*?```/g

function excerpt(content: string, limit: number): string {
  const plain = content.replace(FENCE, ' ').replace(/\s+/g, ' ').trim()
  if (plain.length <= limit) {
    return plain
  }
  return `${plain.slice(0, limit).trimEnd()}…`
}

function sourceNodes(citations: CitationMap): { nodes: BoardNode[]; edges: BoardEdge[] } {
  const nodes: BoardNode[] = []
  const edges: BoardEdge[] = []
  Object.entries(citations)
    .slice(0, MAX_SOURCES)
    .forEach(([key, chunk], index) => {
      const id = `source-${key}`
      nodes.push({
        id,
        type: 'source',
        position: { x: 0, y: index * 150 },
        data: {
          text: excerpt(chunk.text, SOURCE_CHARS),
          title: chunk.doc_name,
          chunk_id: chunk.id,
          doc_id: chunk.doc_id,
          doc_name: chunk.doc_name,
          page: chunk.page,
        },
      })
      edges.push({
        id: `edge-${key}`,
        source: id,
        target: 'concept',
      })
    })
  return { nodes, edges }
}

/** Build a spatial starting point from one finished answer. */
export function buildBoardSeed(message: ChatMessage): BoardSeed {
  const concept: BoardNode = {
    id: 'concept',
    type: 'concept',
    position: { x: 360, y: 0 },
    data: {
      text: excerpt(message.content, EXCERPT_CHARS) || '（这条回答没有可用的文字内容）',
      title: '回答要点',
    },
  }
  const sources = sourceNodes(message.citations)
  return {
    title: '回答概念图',
    nodes: [concept, ...sources.nodes],
    edges: sources.edges,
  }
}

export { excerpt }
