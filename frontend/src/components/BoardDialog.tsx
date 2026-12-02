import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  addEdge,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
  type NodeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import ELK from 'elkjs/lib/elk.bundled.js'
import { Crosshair, LayoutGrid, Loader2, Plus, Save, Trash2, X } from 'lucide-react'
import {
  createBoard,
  deleteBoard,
  fetchChunk,
  listBoards,
  loadBoard,
  saveBoard,
} from '../lib/api'
import type {
  BoardDetail,
  BoardEdge,
  BoardGraph,
  BoardNode,
  BoardNodeData,
  BoardSeed,
  BoardSummary,
  Chunk,
} from '../types'

interface BoardDialogProps {
  open: boolean
  seed: BoardSeed | null
  onClose: () => void
  onSeedConsumed?: () => void
  onJump?: (chunk: Chunk) => void
}

type FlowNode = Node<BoardNodeData>

const NODE_WIDTH = 236
const NODE_HEIGHT = 118
const EDGE_STYLE = { stroke: '#B9B9B2', strokeWidth: 1.5 } as const
const EDGE_MARKER = { type: MarkerType.ArrowClosed, color: '#B9B9B2' } as const

const nodeTypes = {
  concept: ConceptNode,
  source: SourceNode,
} satisfies NodeTypes

function ConceptNode({ data, selected }: NodeProps<FlowNode>) {
  return (
    <div
      className={`w-[236px] rounded-lg border bg-white shadow-[0_2px_10px_rgba(20,20,20,0.06)] transition-colors ${
        selected ? 'border-accent/60 ring-2 ring-accent/10' : 'border-[#DEDED9]'
      }`}
    >
      <div className="flex items-center gap-1.5 border-b border-line px-2.5 py-1.5">
        <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden="true" />
        <span className="text-[10px] font-medium tracking-[0.04em] text-[#6F6F6A]">
          概念
        </span>
        {data.title ? (
          <span className="truncate text-[10.5px] text-[#9A9A95]" title={data.title}>
            {data.title}
          </span>
        ) : null}
      </div>
      <p className="max-h-[74px] overflow-hidden whitespace-pre-wrap break-words px-2.5 py-2 text-[12px] leading-[1.55] text-[#333]">
        {data.text}
      </p>
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !border-2 !border-white !bg-[#B9B9B2]" />
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !border-2 !border-white !bg-[#B9B9B2]" />
    </div>
  )
}

function SourceNode({ data, selected }: NodeProps<FlowNode>) {
  return (
    <div
      className={`w-[236px] rounded-lg border bg-[#FCFCFA] shadow-[0_2px_10px_rgba(20,20,20,0.06)] transition-colors ${
        selected ? 'border-[#D97706]/60 ring-2 ring-[#D97706]/10' : 'border-[#E4D6C2]'
      }`}
    >
      <div className="flex items-center gap-1.5 border-b border-[#EADFCB] px-2.5 py-1.5">
        <span className="h-1.5 w-1.5 rounded-full bg-[#D97706]" aria-hidden="true" />
        <span className="text-[10px] font-medium tracking-[0.04em] text-[#8A5B18]">
          原文
        </span>
        {data.page ? (
          <span className="font-mono text-[9.5px] text-[#A08A68]">P{data.page}</span>
        ) : null}
        {data.doc_name ? (
          <span className="truncate text-[10px] text-[#A08A68]" title={data.doc_name}>
            {data.doc_name}
          </span>
        ) : null}
      </div>
      <p className="max-h-[74px] overflow-hidden whitespace-pre-wrap break-words px-2.5 py-2 text-[11.5px] leading-[1.55] text-[#4A4A45]">
        {data.text}
      </p>
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !border-2 !border-white !bg-[#D9B27C]" />
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !border-2 !border-white !bg-[#D9B27C]" />
    </div>
  )
}

function toFlowNode(node: BoardNode): FlowNode {
  return {
    id: node.id,
    type: node.type === 'source' ? 'source' : 'concept',
    position: { x: node.position.x, y: node.position.y },
    data: { ...node.data },
  }
}

function toFlowEdge(edge: BoardEdge): Edge {
  return {
    id: edge.id,
    source: edge.source,
    target: edge.target,
    label: edge.label,
    type: 'smoothstep',
    style: EDGE_STYLE,
    markerEnd: EDGE_MARKER,
  }
}

function cleanData(data: BoardNodeData): BoardNodeData {
  const cleaned: BoardNodeData = { text: data.text.trim() }
  if (data.title?.trim()) cleaned.title = data.title.trim()
  for (const field of ['chunk_id', 'doc_id', 'doc_name'] as const) {
    if (data[field]?.trim()) cleaned[field] = data[field]!.trim()
  }
  if (typeof data.page === 'number') cleaned.page = data.page
  return cleaned
}

function serialize(nodes: FlowNode[], edges: Edge[]): BoardGraph {
  return {
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.type === 'source' ? 'source' : 'concept',
      position: { x: Math.round(node.position.x), y: Math.round(node.position.y) },
      data: cleanData(node.data),
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      ...(typeof edge.label === 'string' && edge.label.trim()
        ? { label: edge.label.trim() }
        : {}),
    })),
  }
}

function summarize(board: BoardDetail): BoardSummary {
  return {
    id: board.id,
    title: board.title,
    created_at: board.created_at,
    updated_at: board.updated_at,
    node_count: board.graph.nodes.length,
    edge_count: board.graph.edges.length,
  }
}

export function BoardDialog({ open, seed, onClose, onSeedConsumed, onJump }: BoardDialogProps) {
  if (!open) {
    return null
  }
  return createPortal(
    <ReactFlowProvider>
      <BoardDialogInner
        seed={seed}
        onClose={onClose}
        onSeedConsumed={onSeedConsumed}
        onJump={onJump}
      />
    </ReactFlowProvider>,
    document.body,
  )
}

function BoardDialogInner({
  seed,
  onClose,
  onSeedConsumed,
  onJump,
}: Omit<BoardDialogProps, 'open'>) {
  const [boards, setBoards] = useState<BoardSummary[]>([])
  const [board, setBoard] = useState<BoardDetail | null>(null)
  const [title, setTitle] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [pendingDeleteBoard, setPendingDeleteBoard] = useState(false)
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([])
  const { fitView } = useReactFlow()
  const suppressSave = useRef(true)
  const lastSaved = useRef('')
  const closeRef = useRef<() => void>(() => {})
  const bootedRef = useRef(false)

  const selectedNode = useMemo(
    () => nodes.find((node) => node.id === selectedId) ?? null,
    [nodes, selectedId],
  )

  const applyBoard = useCallback(
    (next: BoardDetail) => {
      suppressSave.current = true
      setBoard(next)
      setTitle(next.title)
      setNodes(next.graph.nodes.map(toFlowNode))
      setEdges(next.graph.edges.map(toFlowEdge))
      setSelectedId(null)
      lastSaved.current = JSON.stringify({
        title: next.title,
        graph: serialize(next.graph.nodes.map(toFlowNode), next.graph.edges.map(toFlowEdge)),
      })
      window.setTimeout(() => {
        suppressSave.current = false
      }, 30)
      window.setTimeout(() => {
        void fitView({ padding: 0.22, duration: 250 })
      }, 60)
    },
    [fitView, setEdges, setNodes],
  )

  useEffect(() => {
    if (bootedRef.current) {
      return
    }
    bootedRef.current = true
    suppressSave.current = true
    setLoading(true)
    setError(null)
    setStatus('idle')

    const boot = async () => {
      try {
        if (seed) {
          const created = await createBoard(seed.title)
          const saved = await saveBoard(
            created.id,
            { nodes: seed.nodes, edges: seed.edges },
            seed.title,
          )
          setBoards((current) => [summarize(saved), ...current.filter((item) => item.id !== saved.id)])
          applyBoard(saved)
          onSeedConsumed?.()
        } else {
          const summaries = await listBoards()
          setBoards(summaries)
          const target = summaries[0]
            ? await loadBoard(summaries[0].id)
            : await createBoard('我的白板')
          if (!summaries.length) {
            setBoards([summarize(target)])
          }
          applyBoard(target)
        }
      } catch (bootError) {
        setError(bootError instanceof Error ? bootError.message : '无法读取白板。')
      } finally {
        setLoading(false)
      }
    }

    void boot()
    // The seed is consumed once per opening; it is not a live dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [applyBoard])

  const persist = useCallback(async () => {
    if (!board) {
      return true
    }
    const graph = serialize(nodes, edges)
    if (graph.nodes.some((node) => !node.data.text.trim())) {
      setStatus('error')
      setError('节点文本不能为空。')
      return false
    }
    const signature = JSON.stringify({ title, graph })
    if (signature === lastSaved.current) {
      setStatus('saved')
      return true
    }

    setStatus('saving')
    setError(null)
    try {
      const saved = await saveBoard(board.id, graph, title)
      lastSaved.current = signature
      setBoards((current) =>
        current.map((item) => (item.id === saved.id ? summarize(saved) : item)),
      )
      setBoard((current) =>
        current ? { ...current, title: saved.title, updated_at: saved.updated_at } : current,
      )
      setStatus('saved')
      return true
    } catch (saveError) {
      setStatus('error')
      setError(saveError instanceof Error ? saveError.message : '保存白板失败。')
      return false
    }
  }, [board, edges, nodes, title])

  useEffect(() => {
    if (!board || suppressSave.current) {
      return
    }
    const signature = JSON.stringify({ title, graph: serialize(nodes, edges) })
    if (signature === lastSaved.current) {
      return
    }
    const timer = window.setTimeout(() => {
      void persist()
    }, 700)
    return () => window.clearTimeout(timer)
  }, [board, edges, nodes, persist, title])

  const handleClose = useCallback(async () => {
    await persist()
    onClose()
  }, [onClose, persist])
  closeRef.current = () => void handleClose()

  useEffect(() => {
    const bodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeRef.current()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = bodyOverflow
    }
  }, [])

  const switchBoard = async (boardId: string) => {
    if (!board || boardId === board.id) {
      return
    }
    await persist()
    setLoading(true)
    setError(null)
    try {
      const next = await loadBoard(boardId)
      applyBoard(next)
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : '无法读取白板。')
    } finally {
      setLoading(false)
    }
  }

  const handleNewBoard = async () => {
    await persist()
    setLoading(true)
    setError(null)
    try {
      const created = await createBoard(`白板 ${boards.length + 1}`)
      setBoards((current) => [summarize(created), ...current])
      applyBoard(created)
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : '无法新建白板。')
    } finally {
      setLoading(false)
    }
  }

  const handleDeleteBoard = async () => {
    if (!board) {
      return
    }
    if (!pendingDeleteBoard) {
      setPendingDeleteBoard(true)
      window.setTimeout(() => setPendingDeleteBoard(false), 3000)
      return
    }
    setPendingDeleteBoard(false)
    setLoading(true)
    try {
      await deleteBoard(board.id)
      const remaining = boards.filter((item) => item.id !== board.id)
      setBoards(remaining)
      if (remaining.length > 0) {
        applyBoard(await loadBoard(remaining[0].id))
      } else {
        const created = await createBoard('我的白板')
        setBoards([summarize(created)])
        applyBoard(created)
      }
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : '无法删除白板。')
    } finally {
      setLoading(false)
    }
  }

  const addConcept = () => {
    const id = `n${Date.now().toString(36)}`
    const position = {
      x: 80 + (nodes.length % 4) * 260,
      y: 70 + Math.floor(nodes.length / 4) * 170,
    }
    setNodes((current) => [
      ...current,
      { id, type: 'concept', position, data: { text: '新概念' } },
    ])
    setSelectedId(id)
    window.setTimeout(() => {
      void fitView({ padding: 0.22, duration: 250 })
    }, 40)
  }

  const updateSelected = (patch: Partial<BoardNodeData>) => {
    if (!selectedId) {
      return
    }
    setNodes((current) =>
      current.map((node) =>
        node.id === selectedId ? { ...node, data: { ...node.data, ...patch } } : node,
      ),
    )
  }

  const deleteSelected = () => {
    if (!selectedId) {
      return
    }
    setNodes((current) => current.filter((node) => node.id !== selectedId))
    setEdges((current) =>
      current.filter((edge) => edge.source !== selectedId && edge.target !== selectedId),
    )
    setSelectedId(null)
  }

  const jumpToSource = async () => {
    const chunkId = selectedNode?.data.chunk_id
    if (!chunkId || !onJump) {
      return
    }
    try {
      const chunk = await fetchChunk(chunkId)
      onJump(chunk)
      onClose()
    } catch (jumpError) {
      setError(jumpError instanceof Error ? jumpError.message : '无法打开原文。')
    }
  }

  const autoLayout = async () => {
    if (nodes.length === 0) {
      return
    }
    setStatus('saving')
    try {
      const elk = new ELK()
      const layout = await elk.layout({
        id: 'root',
        layoutOptions: {
          'elk.algorithm': 'layered',
          'elk.direction': 'RIGHT',
          'elk.spacing.nodeNode': '42',
          'elk.layered.spacing.nodeNodeBetweenLayers': '82',
          'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
        },
        children: nodes.map((node) => ({
          id: node.id,
          width: NODE_WIDTH,
          height: NODE_HEIGHT,
        })),
        edges: edges.map((edge) => ({
          id: edge.id,
          sources: [edge.source],
          targets: [edge.target],
        })),
      })
      const positions = new Map(
        (layout.children ?? []).map((child) => [
          child.id,
          { x: Math.round(child.x ?? 0), y: Math.round(child.y ?? 0) },
        ]),
      )
      setNodes((current) =>
        current.map((node) => ({
          ...node,
          position: positions.get(node.id) ?? node.position,
        })),
      )
      window.setTimeout(() => {
        void fitView({ padding: 0.22, duration: 300 })
      }, 50)
      setStatus('idle')
    } catch (layoutError) {
      setStatus('error')
      setError(layoutError instanceof Error ? layoutError.message : '自动布局失败。')
    }
  }

  const onConnect = useCallback(
    (connection: Connection) => {
      setEdges((current) =>
        addEdge(
          {
            ...connection,
            id: `e${Date.now().toString(36)}`,
            type: 'smoothstep',
            style: EDGE_STYLE,
            markerEnd: EDGE_MARKER,
          },
          current,
        ),
      )
    },
    [setEdges],
  )

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/25 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          void handleClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="board-dialog-title"
        className="flex h-[min(86vh,780px)] w-full max-w-[1120px] flex-col overflow-hidden rounded-xl border border-[#DEDED9] bg-white shadow-[0_24px_80px_rgba(0,0,0,0.18)]"
      >
        <h2 id="board-dialog-title" className="sr-only">
          白板
        </h2>
        <div className="flex shrink-0 items-center gap-2 border-b border-line px-4 py-2.5">
          <span className="text-[11px] font-medium tracking-[0.04em] text-[#8C8C87]">
            白板
          </span>
          <input
            id="board-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={120}
            aria-label="白板标题"
            className="h-7 min-w-0 flex-1 rounded border border-transparent px-1.5 text-[13px] font-medium text-ink outline-none transition-colors hover:border-line focus:border-accent/50 focus:bg-white"
          />
          <select
            value={board?.id ?? ''}
            onChange={(event) => void switchBoard(event.target.value)}
            aria-label="切换白板"
            className="h-7 max-w-[180px] rounded border border-line bg-white px-1.5 text-[11px] text-[#4A4A45] outline-none focus:border-accent/50"
          >
            {boards.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void handleNewBoard()}
            title="新建白板"
            aria-label="新建白板"
            className="flex h-7 w-7 items-center justify-center rounded text-[#777772] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
          >
            <Plus size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => void handleDeleteBoard()}
            title={pendingDeleteBoard ? '再次点击确认删除白板' : '删除当前白板'}
            aria-label={pendingDeleteBoard ? '确认删除白板' : '删除当前白板'}
            className={`flex h-7 items-center justify-center rounded transition-colors ${
              pendingDeleteBoard
                ? 'gap-1 bg-[#F7E8E8] px-2 text-[10px] text-[#9B2C2C]'
                : 'w-7 text-[#9A9A95] hover:bg-[#F5F5F2] hover:text-[#9B2C2C]'
            }`}
          >
            <Trash2 size={13} aria-hidden="true" />
            {pendingDeleteBoard ? '确认' : null}
          </button>
          <span className="mx-1 h-4 w-px bg-line" aria-hidden="true" />
          <button
            type="button"
            onClick={() => void persist()}
            className="inline-flex h-7 items-center gap-1 rounded px-1.5 text-[11px] text-[#777772] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
          >
            {status === 'saving' ? (
              <Loader2 size={12} className="animate-spin" aria-hidden="true" />
            ) : (
              <Save size={12} aria-hidden="true" />
            )}
            {status === 'saving' ? '保存中' : status === 'saved' ? '已保存' : '保存'}
          </button>
          <button
            type="button"
            onClick={() => void handleClose()}
            aria-label="关闭白板"
            className="flex h-7 w-7 items-center justify-center rounded text-[#777772] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1">
          <div className="relative min-w-0 flex-1 bg-[#FAFAF8]">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_event, node) => setSelectedId(node.id)}
              onPaneClick={() => setSelectedId(null)}
              deleteKeyCode={['Backspace', 'Delete']}
              fitView
              minZoom={0.2}
              maxZoom={2}
              panOnScroll
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={18} size={1} color="#E4E4DF" />
              <Controls showInteractive={false} />
            </ReactFlow>

            <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-2">
              <div className="pointer-events-auto flex items-center gap-1 rounded-md border border-line bg-white/95 p-1 shadow-sm">
                <button
                  type="button"
                  onClick={addConcept}
                  className="inline-flex h-7 items-center gap-1 rounded px-2 text-[11px] text-[#3D3D3D] transition-colors hover:bg-[#F4F4F1]"
                >
                  <Plus size={12} aria-hidden="true" />
                  概念卡
                </button>
                <button
                  type="button"
                  onClick={() => void autoLayout()}
                  disabled={nodes.length === 0}
                  className="inline-flex h-7 items-center gap-1 rounded px-2 text-[11px] text-[#3D3D3D] transition-colors hover:bg-[#F4F4F1] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <LayoutGrid size={12} aria-hidden="true" />
                  自动布局
                </button>
                <button
                  type="button"
                  onClick={() => void fitView({ padding: 0.22, duration: 250 })}
                  className="flex h-7 w-7 items-center justify-center rounded text-[#777772] transition-colors hover:bg-[#F4F4F1] hover:text-ink"
                  aria-label="适应画布"
                  title="适应画布"
                >
                  <Crosshair size={12} aria-hidden="true" />
                </button>
              </div>
            </div>

            {nodes.length === 0 && !loading ? (
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <p className="max-w-[280px] text-center text-[12px] leading-5 text-[#9A9A95]">
                  从回答点「加入白板」生成概念图，或点左上角「概念卡」开始。
                  拖动节点右侧的圆点可以连线。
                </p>
              </div>
            ) : null}

            {loading ? (
              <div className="absolute inset-0 flex items-center justify-center bg-white/60">
                <span className="inline-flex items-center gap-2 text-[12px] text-[#6F6F6A]">
                  <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                  正在读取白板
                </span>
              </div>
            ) : null}
          </div>

          <aside className="flex w-[272px] shrink-0 flex-col border-l border-line bg-white">
            <div className="border-b border-line px-3.5 py-2.5">
              <span className="text-[11px] font-medium text-[#5B5B56]">节点</span>
              <span className="ml-1.5 font-mono text-[10px] text-[#9A9A95]">
                {nodes.length} / {edges.length}
              </span>
            </div>
            {selectedNode ? (
              <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
                <div className="flex items-center gap-1.5">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      selectedNode.type === 'source' ? 'bg-[#D97706]' : 'bg-accent'
                    }`}
                    aria-hidden="true"
                  />
                  <span className="text-[11px] text-[#6F6F6A]">
                    {selectedNode.type === 'source' ? '原文片段' : '概念卡'}
                  </span>
                </div>
                <label className="block">
                  <span className="mb-1 block text-[10.5px] text-[#8C8C87]">标题（可选）</span>
                  <input
                    value={selectedNode.data.title ?? ''}
                    onChange={(event) => updateSelected({ title: event.target.value })}
                    maxLength={120}
                    className="h-8 w-full rounded border border-line px-2 text-[11.5px] text-ink outline-none focus:border-accent/50"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block text-[10.5px] text-[#8C8C87]">
                    内容（{selectedNode.data.text.length}/2000）
                  </span>
                  <textarea
                    value={selectedNode.data.text}
                    onChange={(event) => updateSelected({ text: event.target.value })}
                    maxLength={2000}
                    rows={7}
                    className="w-full resize-none rounded border border-line px-2 py-1.5 text-[11.5px] leading-[1.6] text-ink outline-none focus:border-accent/50"
                  />
                </label>
                {selectedNode.type === 'source' ? (
                  <div className="rounded-md border border-[#EADFCB] bg-[#FFFBF2] px-2.5 py-2 text-[10.5px] leading-4 text-[#8A5B18]">
                    {selectedNode.data.doc_name ?? '未知资料'}
                    {selectedNode.data.page ? ` · 第 ${selectedNode.data.page} 页` : ''}
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-1.5">
                  {selectedNode.data.chunk_id && onJump ? (
                    <button
                      type="button"
                      onClick={() => void jumpToSource()}
                      className="h-7 rounded border border-line px-2 text-[10.5px] text-[#4A4A45] transition-colors hover:bg-[#F7F7F4]"
                    >
                      跳到原文
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={deleteSelected}
                    className="h-7 rounded border border-[#EDD0D0] px-2 text-[10.5px] text-[#9B2C2C] transition-colors hover:bg-[#FFF8F8]"
                  >
                    删除节点
                  </button>
                </div>
              </div>
            ) : (
              <div className="flex-1 space-y-2 px-3.5 py-3 text-[11px] leading-[1.7] text-[#8C8C87]">
                <p>选择节点后编辑标题、内容与来源。</p>
                <p>拖动节点移动位置；从节点右侧圆点拖到另一个节点即可连线。</p>
                <p>选中节点或连线后按 Delete 或 Backspace 删除。</p>
              </div>
            )}
            {error ? (
              <p role="alert" className="border-t border-line px-3.5 py-2 text-[10.5px] leading-4 text-[#9B2C2C]">
                {error}
              </p>
            ) : null}
          </aside>
        </div>
      </div>
    </div>
  )
}
