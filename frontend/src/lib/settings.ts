import type { ApiSettings } from '../types'

const SETTINGS_KEY = 'justasimple-reader.api-settings'
const LAST_DOCUMENT_KEY = 'justasimple-reader.last-document'

export const EMPTY_API_SETTINGS: ApiSettings = {
  baseUrl: '',
  apiKey: '',
  model: '',
  lightModel: '',
}

export function loadApiSettings(): ApiSettings {
  try {
    const raw = window.localStorage.getItem(SETTINGS_KEY)
    if (!raw) {
      return { ...EMPTY_API_SETTINGS }
    }
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') {
      return { ...EMPTY_API_SETTINGS }
    }
    const values = parsed as Record<string, unknown>
    return {
      baseUrl: typeof values.baseUrl === 'string' ? values.baseUrl : '',
      apiKey: typeof values.apiKey === 'string' ? values.apiKey : '',
      model: typeof values.model === 'string' ? values.model : '',
      lightModel: typeof values.lightModel === 'string' ? values.lightModel : '',
    }
  } catch {
    return { ...EMPTY_API_SETTINGS }
  }
}

export function saveApiSettings(settings: ApiSettings): void {
  try {
    window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings))
  } catch {
    // Storage can be unavailable in private browsing contexts.
  }
}

export function loadLastDocumentId(): string | null {
  try {
    return window.localStorage.getItem(LAST_DOCUMENT_KEY)
  } catch {
    return null
  }
}

export function saveLastDocumentId(docId: string): void {
  try {
    window.localStorage.setItem(LAST_DOCUMENT_KEY, docId)
  } catch {
    // Ignore storage failures; the reader still works for this session.
  }
}

export function clearLastDocumentId(): void {
  try {
    window.localStorage.removeItem(LAST_DOCUMENT_KEY)
  } catch {
    // Ignore storage failures.
  }
}
