import { describe, expect, it } from 'vitest'
import {
  buildReaderLink,
  firstChunkIdOnPage,
  parseReaderLink,
} from './deeplink'

const DOC = 'abcdefabcdef'

describe('parseReaderLink', () => {
  it('reads a document with a chunk and a page', () => {
    expect(parseReaderLink(`?doc=${DOC}&chunk=${DOC}_p7_0&page=7`)).toEqual({
      docId: DOC,
      chunkId: `${DOC}_p7_0`,
      page: 7,
    })
    expect(parseReaderLink(`doc=${DOC}&page=3`)).toEqual({ docId: DOC, page: 3 })
  })

  it('accepts upper-case ids and ignores unknown parameters', () => {
    expect(parseReaderLink(`?doc=${DOC.toUpperCase()}&utm_source=chat&page=2`)).toEqual({
      docId: DOC,
      page: 2,
    })
  })

  it('rejects anything that is not a valid document id', () => {
    expect(parseReaderLink('')).toBeNull()
    expect(parseReaderLink('?page=3')).toBeNull()
    expect(parseReaderLink('?doc=../../etc')).toBeNull()
    expect(parseReaderLink('?doc=abcdefabcde')).toBeNull()
    expect(parseReaderLink('?doc=abcdefabcdef0')).toBeNull()
    expect(parseReaderLink('?doc=zotero%3A%2F%2Fopen-pdf')).toBeNull()
  })

  it('ignores a chunk that belongs to another document or is malformed', () => {
    // A chunk id carries its own document; never let it override the target.
    expect(parseReaderLink(`?doc=${DOC}&chunk=feedfacefeed_p1_0&page=1`)).toEqual({
      docId: DOC,
      page: 1,
    })
    expect(parseReaderLink(`?doc=${DOC}&chunk=${DOC}_p1_0%3Cscript%3E`)).toEqual({ docId: DOC })
    expect(parseReaderLink(`?doc=${DOC}&chunk=${DOC}_p0_0`)).toEqual({ docId: DOC })
  })

  it('drops impossible pages', () => {
    expect(parseReaderLink(`?doc=${DOC}&page=0`)).toEqual({ docId: DOC })
    expect(parseReaderLink(`?doc=${DOC}&page=-4`)).toEqual({ docId: DOC })
    expect(parseReaderLink(`?doc=${DOC}&page=1e9`)).toEqual({ docId: DOC })
    expect(parseReaderLink(`?doc=${DOC}&page=99999`)).toEqual({ docId: DOC, page: 99999 })
  })
})

describe('buildReaderLink', () => {
  it('round-trips through the parser and matches the MCP server shape', () => {
    const link = buildReaderLink({ docId: DOC, chunkId: `${DOC}_p3_0`, page: 3 }, 'http://127.0.0.1:8000')
    expect(link).toBe(`http://127.0.0.1:8000/?doc=${DOC}&chunk=${DOC}_p3_0&page=3`)
    const query = link.slice(link.indexOf('?'))
    expect(parseReaderLink(query)).toEqual({
      docId: DOC,
      chunkId: `${DOC}_p3_0`,
      page: 3,
    })
  })

  it('omits empty parts and tolerates a trailing slash on the origin', () => {
    expect(buildReaderLink({ docId: DOC, page: 12 }, 'http://localhost:5173/')).toBe(
      `http://localhost:5173/?doc=${DOC}&page=12`,
    )
    expect(buildReaderLink({ docId: DOC, chunkId: null, page: 0 }, 'http://127.0.0.1:8000')).toBe(
      `http://127.0.0.1:8000/?doc=${DOC}`,
    )
  })
})

describe('firstChunkIdOnPage', () => {
  it('points at the first chunk stored on the page', () => {
    expect(firstChunkIdOnPage(DOC, 5)).toBe(`${DOC}_p5_0`)
  })
})
