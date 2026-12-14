import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, API_URL, askQuestion, fetchHealth, fetchShows } from './api'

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

const SHOWS = [
  {
    slug: 'demo',
    title: 'Demo Show',
    seasons: [{ number: 1, episodes: [{ number: 1 }, { number: 2 }] }],
  },
]

describe('fetchShows', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('requests the shows endpoint and returns the payload', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(SHOWS, 200))

    await expect(fetchShows(fetchMock)).resolves.toEqual(SHOWS)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/shows`)
  })

  it('throws an ApiError carrying the status and detail', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ detail: 'database unavailable' }, 503),
    )

    await expect(fetchShows(fetchMock)).rejects.toMatchObject({
      name: 'ApiError',
      status: 503,
      detail: 'database unavailable',
    })
  })
})

describe('askQuestion', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const request = {
    show_slug: 'demo',
    season: 1,
    episode: 1,
    timestamp_sec: 600,
    question: 'Who is at the door?',
  }

  it('posts the request as JSON and returns the answer payload', async () => {
    const payload = {
      answer: 'Ada is at the door.',
      insufficient_context: false,
      citations: [{ season: 1, episode: 1, start_sec: 540, end_sec: 600 }],
      cutoff: { show_slug: 'demo', season: 1, episode: 1, timestamp_sec: 600 },
    }
    const fetchMock = vi.fn(async () => jsonResponse(payload, 200))

    await expect(askQuestion(request, fetchMock)).resolves.toEqual(payload)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(request),
    })
  })

  it('throws an ApiError with the server detail on 404', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ detail: 'episode not found' }, 404),
    )

    await expect(askQuestion(request, fetchMock)).rejects.toBeInstanceOf(
      ApiError,
    )
    await expect(askQuestion(request, fetchMock)).rejects.toMatchObject({
      status: 404,
      detail: 'episode not found',
    })
  })

  it('throws an ApiError on a non-JSON error body', async () => {
    const fetchMock = vi.fn(async () => new Response('boom', { status: 502 }))

    await expect(askQuestion(request, fetchMock)).rejects.toMatchObject({
      status: 502,
    })
  })
})
