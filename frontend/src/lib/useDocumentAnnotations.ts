import { useCallback, useEffect, useState } from 'react'
import {
  createAnnotation,
  createCard,
  deleteAnnotation,
  listAnnotations,
  updateAnnotation,
} from './api'
import {
  buildAnnotationPayloadFromChunk,
  buildCardDraftFromAnnotation,
  parseAnnotation,
  sortAnnotations,
} from './annotations'
import type { ParsedAnnotation } from './annotations'
import type { Chunk, DocumentMeta } from '../types'

export function useDocumentAnnotations(
  document: DocumentMeta,
  onNotice: (message: string) => void,
) {
  const [annotations, setAnnotations] = useState<ParsedAnnotation[]>([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setAnnotations([])

    listAnnotations(document.id)
      .then((raw) => {
        if (!cancelled) {
          setAnnotations(sortAnnotations(raw.map(parseAnnotation)))
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAnnotations([])
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [document.id])

  const savePayload = useCallback(
    async (payload: Record<string, unknown>): Promise<ParsedAnnotation | null> => {
      try {
        const created = await createAnnotation(document.id, payload)
        const parsed = parseAnnotation(created)
        setAnnotations((current) =>
          sortAnnotations([
            ...current.filter((item) => item.storageId !== parsed.storageId),
            parsed,
          ]),
        )
        return parsed
      } catch (error) {
        onNotice(
          error instanceof Error && error.message ? error.message : '保存标注失败。',
        )
        return null
      }
    },
    [document.id, onNotice],
  )

  const saveFromChunk = useCallback(
    async (chunk: Chunk): Promise<void> => {
      const payload = buildAnnotationPayloadFromChunk(chunk, document.format)
      if (!payload) {
        onNotice('这条引用缺少可保存的定位信息。')
        return
      }
      await savePayload(payload)
    },
    [document.format, onNotice, savePayload],
  )

  const editNote = useCallback(
    async (storageId: string, note: string): Promise<void> => {
      try {
        const trimmed = note.trim()
        const updated = await updateAnnotation(document.id, storageId, {
          body: trimmed,
          motivation: trimmed ? 'commenting' : 'highlighting',
        })
        const parsed = parseAnnotation(updated)
        setAnnotations((current) =>
          sortAnnotations(
            current.map((item) => (item.storageId === storageId ? parsed : item)),
          ),
        )
      } catch (error) {
        onNotice(
          error instanceof Error && error.message ? error.message : '更新标注备注失败。',
        )
        throw error
      }
    },
    [document.id, onNotice],
  )

  const remove = useCallback(
    async (storageId: string): Promise<void> => {
      try {
        await deleteAnnotation(document.id, storageId)
        setAnnotations((current) =>
          current.filter((item) => item.storageId !== storageId),
        )
      } catch (error) {
        onNotice(
          error instanceof Error && error.message ? error.message : '删除标注失败。',
        )
        throw error
      }
    },
    [document.id, onNotice],
  )

  const addCard = useCallback(
    async (parsed: ParsedAnnotation): Promise<void> => {
      try {
        const draft = buildCardDraftFromAnnotation(parsed, document)
        await createCard({
          front: draft.front,
          back: draft.back,
          source: draft.source,
          status: 'pending',
        })
        window.dispatchEvent(new Event('review-cards-changed'))
      } catch (error) {
        onNotice(
          error instanceof Error && error.message ? error.message : '加入复习卡片失败。',
        )
        throw error
      }
    },
    [document, onNotice],
  )

  return {
    annotations,
    loading,
    savePayload,
    saveFromChunk,
    editNote,
    remove,
    addCard,
  }
}
