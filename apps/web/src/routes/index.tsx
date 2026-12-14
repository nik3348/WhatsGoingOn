import { createFileRoute } from '@tanstack/react-router'
import { useEffect, useState } from 'react'

import type { HealthResponse } from '../lib/api'
import { fetchHealth } from '../lib/api'

export const Route = createFileRoute('/')({ component: Home })

type HealthState =
  | { status: 'loading' }
  | { status: 'ok'; data: HealthResponse }
  | { status: 'error'; message: string }

function Home() {
  const [health, setHealth] = useState<HealthState>({ status: 'loading' })

  useEffect(() => {
    let active = true

    fetchHealth()
      .then((data) => {
        if (active) setHealth({ status: 'ok', data })
      })
      .catch((error: unknown) => {
        if (active) {
          setHealth({
            status: 'error',
            message: error instanceof Error ? error.message : String(error),
          })
        }
      })

    return () => {
      active = false
    }
  }, [])

  return (
    <main>
      <h1>What Is Going On</h1>
      <p>Spoiler-free answers about the episode you are watching.</p>

      <section>
        <h2>API</h2>
        {health.status === 'loading' && <p>Checking the API…</p>}
        {health.status === 'ok' && (
          <p data-testid="api-status">Online — database {health.data.db}</p>
        )}
        {health.status === 'error' && (
          <p data-testid="api-status">Unavailable: {health.message}</p>
        )}
      </section>
    </main>
  )
}
