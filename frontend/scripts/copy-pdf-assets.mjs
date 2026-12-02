import { cpSync, existsSync, mkdirSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const pdfjsRoot = resolve(projectRoot, 'node_modules/pdfjs-dist')
const publicTarget = resolve(projectRoot, 'public/pdfjs')

if (!existsSync(pdfjsRoot)) {
  process.exit(0)
}

mkdirSync(publicTarget, { recursive: true })

for (const directory of ['cmaps', 'standard_fonts', 'wasm', 'iccs']) {
  const source = resolve(pdfjsRoot, directory)
  if (!existsSync(source)) {
    continue
  }
  cpSync(source, resolve(publicTarget, directory), {
    recursive: true,
    force: true,
  })
}
