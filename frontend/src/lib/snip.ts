import type { PDFDocumentProxy } from 'pdfjs-dist'
import type { BBox } from '../types'

interface CroppedImage {
  imageBase64: string
  previewUrl: string
  width: number
  height: number
}

const MAX_CROP_SIDE = 1600
const MAX_PAGE_TEXT = 12_000

export function cropPdfCanvas(canvas: HTMLCanvasElement, bbox: BBox): CroppedImage {
  const sourceX = Math.max(0, Math.floor(bbox[0] * canvas.width))
  const sourceY = Math.max(0, Math.floor(bbox[1] * canvas.height))
  const sourceWidth = Math.max(1, Math.round((bbox[2] - bbox[0]) * canvas.width))
  const sourceHeight = Math.max(1, Math.round((bbox[3] - bbox[1]) * canvas.height))

  const longestSide = Math.max(sourceWidth, sourceHeight)
  const downscale = Math.min(1, MAX_CROP_SIDE / longestSide)
  const width = Math.max(1, Math.round(sourceWidth * downscale))
  const height = Math.max(1, Math.round(sourceHeight * downscale))

  const output = document.createElement('canvas')
  output.width = width
  output.height = height
  const context = output.getContext('2d')
  if (!context) {
    throw new Error('Canvas 2D context is unavailable')
  }

  context.imageSmoothingEnabled = true
  context.imageSmoothingQuality = 'high'
  context.fillStyle = '#ffffff'
  context.fillRect(0, 0, width, height)
  context.drawImage(
    canvas,
    sourceX,
    sourceY,
    sourceWidth,
    sourceHeight,
    0,
    0,
    width,
    height,
  )

  const previewUrl = output.toDataURL('image/png')
  const imageBase64 = previewUrl.slice(previewUrl.indexOf(',') + 1)
  return { imageBase64, previewUrl, width, height }
}

export async function extractPageText(
  pdf: PDFDocumentProxy,
  pageNumber: number,
): Promise<string> {
  const page = await pdf.getPage(pageNumber)
  const content = await page.getTextContent()
  const parts: string[] = []

  for (const item of content.items) {
    if (!('str' in item) || typeof item.str !== 'string') {
      continue
    }
    parts.push(item.str)
    if ('hasEOL' in item && item.hasEOL) {
      parts.push('\n')
    } else {
      parts.push(' ')
    }
  }

  const text = parts
    .join('')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim()

  return text.slice(0, MAX_PAGE_TEXT)
}
