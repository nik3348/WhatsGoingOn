import { afterEach, describe, expect, it, vi } from 'vitest'

import { API_URL, fetchHealth } from './api'

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('fetchHealth', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('requests the health endpoint and returns the payload', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ status: 'ok', db: 'ok' }, 200),
    )

    await expect(fetchHealth(fetchMock)).resolves.toEqual({
      status: 'ok',
      db: 'ok',
    })
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/health`)
  })

  it('throws when the API reports unavailable', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ status: 'error', db: 'unavailable' }, 503),
    )

    await expect(fetchHealth(fetchMock)).rejects.toThrow('HTTP 503')
  })
})
