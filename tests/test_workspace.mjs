import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Each standalone harness owns one fresh child, never the supplied parent.
const promo = fileURLToPath(new URL('../.promo', import.meta.url))

export function testWorkspace(parent, prefix) {
  if (!/^[a-z0-9-]+-$/.test(prefix)) throw new Error('Invalid test prefix')
  const dir = path.resolve(parent)
  if (dir !== promo && !dir.startsWith(promo + path.sep)) throw new Error('Expected a test directory in .promo')
  let base = path.dirname(promo)
  for (const part of path.relative(base, dir).split(path.sep)) {
    base = path.join(base, part)
    try {
      fs.mkdirSync(base)
    } catch (error) {
      if (error.code !== 'EEXIST') throw error
    }
    if (!fs.lstatSync(base).isDirectory() || fs.realpathSync(base) !== base) {
      throw new Error('Refusing a redirected test directory')
    }
  }
  const work = fs.mkdtempSync(path.join(base, prefix))
  const original = fs.lstatSync(work, { bigint: true })
  process.once('exit', () => {
    const current = fs.lstatSync(work, { bigint: true, throwIfNoEntry: false })
    if (!current) return
    if (!current.isDirectory() || current.dev !== original.dev || current.ino !== original.ino ||
        fs.realpathSync(work) !== work || path.dirname(work) !== base) {
      throw new Error('Test directory was replaced, refusing cleanup')
    }
    fs.rmSync(work, { recursive: true, maxRetries: 4, retryDelay: 100 })
  })
  return work
}
