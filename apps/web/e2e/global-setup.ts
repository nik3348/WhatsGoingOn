import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Seed the demo episode through the real ingest CLI with the fake embedder.
 *
 * The single cue's text is exactly the question the smoke test asks, so the
 * deterministic FakeEmbedder gives the chunk and the query the same vector
 * (distance 0) and the grounded path fires without any provider keys.
 */
export default function globalSetup(): void {
  const e2eDir = path.dirname(fileURLToPath(import.meta.url))
  const webRoot = path.resolve(e2eDir, '..')
  const apiRoot = path.resolve(webRoot, '..', 'api')
  const fixture = path.join(e2eDir, 'fixtures', 'demo.srt')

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
      '1',
      '--episode-title',
      'Demo Episode',
      '--fake-embedder',
    ],
    { cwd: apiRoot, stdio: 'inherit' },
  )
}
