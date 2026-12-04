declare module 'foliate-js/view.js' {
  export interface FoliateOverlayer {
    add(key: string, range: Range, draw: unknown, options?: unknown): void
    remove(key: string): void
  }

  export interface FoliateContent {
    index: number
    doc: Document
    overlayer?: FoliateOverlayer
  }

  export interface FoliateResolved {
    index: number
    anchor?: (doc: Document) => Range
  }

  export interface FoliateView extends HTMLElement {
    open(book: unknown): Promise<void>
    close(): void
    goTo(target: unknown): Promise<FoliateResolved | undefined>
    goToFraction(fraction: number): Promise<void>
    goToTextStart(): Promise<FoliateResolved | undefined>
    next(distance?: number): Promise<void>
    prev(distance?: number): Promise<void>
    goLeft(): Promise<void>
    goRight(): Promise<void>
    resolveNavigation(target: unknown): FoliateResolved | undefined
    getCFI(index: number, range?: Range): string
    renderer?: HTMLElement & { getContents(): FoliateContent[]; next?(distance?: number): Promise<void> }
  }

  export interface FoliateTocItem {
    label?: string
    href?: string
    subitems?: FoliateTocItem[]
    children?: FoliateTocItem[]
  }

  export interface FoliateBook {
    toc?: FoliateTocItem[]
    metadata?: { title?: string; language?: string }
  }

  export const makeBook: (file: File | Blob | string) => Promise<FoliateBook>
}

declare module 'foliate-js/overlayer.js' {
  export interface OverlayerInstance {
    add(key: string, range: Range, draw: unknown, options?: unknown): void
    remove(key: string): void
    hitTest(point: { x: number; y: number }): [string | null, Range | null]
  }

  export const Overlayer: {
    highlight: unknown
    outline: unknown
    underline: unknown
    new (doc: Document): OverlayerInstance
  }
}
