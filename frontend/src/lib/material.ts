import type { MaterialKind } from '../types'

export interface MaterialMeta {
  kind: MaterialKind
  label: string
  shortLabel: string
  color: string
  rgb: string
}

export const MATERIAL_META: Record<MaterialKind, MaterialMeta> = {
  textbook: {
    kind: 'textbook',
    label: '课本 / 主教材',
    shortLabel: '课本',
    color: '#2563EB',
    rgb: '37, 99, 235',
  },
  reference: {
    kind: 'reference',
    label: '现实资料 / 论文',
    shortLabel: '资料',
    color: '#D97706',
    rgb: '217, 119, 6',
  },
}

export const MATERIAL_KIND_OPTIONS: MaterialKind[] = ['textbook', 'reference']

export function materialMeta(kind: MaterialKind | undefined): MaterialMeta {
  return MATERIAL_META[kind ?? 'textbook'] ?? MATERIAL_META.textbook
}
