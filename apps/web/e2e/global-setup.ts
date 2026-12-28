import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Seed two demo episodes through the real ingest CLI with the fake embedder.
 *
 * The fake answer cites excerpt [1], which is the first episode's only cue.
 */
export default function globalSetup(): void {
  const e2eDir = path.dirname(fileURLToPath(import.meta.url))
  const webRoot = path.resolve(e2eDir, '..')
  const apiRoot = path.resolve(webRoot, '..', 'api')
  const fixture = path.join(e2eDir, 'fixtures', 'demo.srt')

  for (const episode of ['1', '2']) {
    execFileSync(
      'uv',
      [
        'run',
        'python',
        '-m',
        'app.ingest',
        fixture,
        '--show-slug',
        'e2e-demo',
        '--show-title',
        'E2E Demo Show',
        '--season',
        '1',
        '--episode',
        episode,
        '--fake-embedder',
      ],
      { cwd: apiRoot, stdio: 'inherit' },
    )
  }
}
