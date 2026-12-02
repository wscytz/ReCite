import { describe, expect, it } from 'vitest'
import {
  ARTIFACT_CSP,
  buildArtifactDocument,
  sanitizeArtifact,
} from './artifact'

describe('sanitizeArtifact', () => {
  it('removes navigation and embedding tags', () => {
    const dirty = [
      '<meta http-equiv="refresh" content="0;url=https://example.com/nav">',
      '<base href="https://example.com/">',
      '<link rel="stylesheet" href="https://example.com/x.css">',
      '<iframe src="https://example.com/"></iframe>',
      '<p>正常内容</p>',
    ].join('')
    const clean = sanitizeArtifact(dirty)
    expect(clean).not.toContain('<meta')
    expect(clean).not.toContain('<base')
    expect(clean).not.toContain('<link')
    expect(clean).not.toContain('<iframe')
    expect(clean).toContain('<p>正常内容</p>')
  })
})

describe('buildArtifactDocument', () => {
  it('wraps the source with the zero-egress policy and a height reporter', () => {
    const document = buildArtifactDocument('<p>hello</p><script>1</script>')
    expect(document).toContain(ARTIFACT_CSP)
    expect(document).toContain("connect-src 'none'")
    expect(document).toContain('artifact-resize')
    expect(document).toContain('<p>hello</p>')
    expect(document).toContain('<meta http-equiv="Content-Security-Policy"')
  })

  it('keeps ordinary inline scripts for the sandbox to run', () => {
    const document = buildArtifactDocument(
      '<script>document.title = "x"</script>',
    )
    expect(document).toContain('<script>document.title = "x"</script>')
  })
})
