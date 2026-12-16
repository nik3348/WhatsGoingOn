import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  ApiError,
  API_URL,
  askQuestion,
  defaultModelId,
  fetchHealth,
  fetchMe,
  fetchModels,
  fetchShows,
  logout,
} from './api'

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

describe('fetchModels', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const MODELS = [
    { id: 'deepseek-flash', label: 'DeepSeek Flash', default: true },
    { id: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', default: false },
  ]

  it('requests the models endpoint and returns the payload', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(MODELS, 200))

    await expect(fetchModels(fetchMock)).resolves.toEqual(MODELS)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/models`)
  })

  it('throws an ApiError carrying the status and detail', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ detail: 'database unavailable' }, 503),
    )

    await expect(fetchModels(fetchMock)).rejects.toMatchObject({
      status: 503,
      detail: 'database unavailable',
    })
  })
})

describe('defaultModelId', () => {
  it('prefers the entry flagged default', () => {
    expect(
      defaultModelId([
        { id: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', default: false },
        { id: 'deepseek-flash', label: 'DeepSeek Flash', default: true },
      ]),
    ).toBe('deepseek-flash')
  })

  it('falls back to the first advertised model when none is flagged', () => {
    expect(
      defaultModelId([
        { id: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', default: false },
      ]),
    ).toBe('claude-haiku-5-5')
  })

  it('returns null when no models are advertised', () => {
    expect(defaultModelId([])).toBeNull()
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
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(request),
    })
  })

  it('posts the selected model in the request body', async () => {
    const payload = {
      answer: 'Ada is at the door.',
      insufficient_context: false,
      citations: [{ season: 1, episode: 1, start_sec: 540, end_sec: 600 }],
      cutoff: { show_slug: 'demo', season: 1, episode: 1, timestamp_sec: 600 },
      model: 'deepseek-flash',
    }
    const fetchMock = vi.fn(async () => jsonResponse(payload, 200))
    const withModel = { ...request, model: 'deepseek-flash' }

    await expect(askQuestion(withModel, fetchMock)).resolves.toEqual(payload)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/ask`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(withModel),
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

  it('parses the reason from a 429 limit response', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(
        { detail: "today's free questions are used up", reason: 'guest_limit' },
        429,
      ),
    )

    await expect(askQuestion(request, fetchMock)).rejects.toMatchObject({
      status: 429,
      reason: 'guest_limit',
    })
  })

  it('throws an ApiError on a non-JSON error body', async () => {
    const fetchMock = vi.fn(async () => new Response('boom', { status: 502 }))

    await expect(askQuestion(request, fetchMock)).rejects.toMatchObject({
      status: 502,
    })
  })
})

describe('fetchMe', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('requests /auth/me with credentials and returns the payload', async () => {
    const payload = {
      signed_in: true,
      sign_in_available: true,
      email: 'ada@example.com',
      display_name: 'Ada',
    }
    const fetchMock = vi.fn(async () => jsonResponse(payload, 200))

    await expect(fetchMe(fetchMock)).resolves.toEqual(payload)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/auth/me`, {
      credentials: 'include',
    })
  })
})

describe('logout', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('posts to /auth/logout with credentials', async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }))

    await expect(logout(fetchMock)).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/auth/logout`, {
      method: 'POST',
      credentials: 'include',
    })
  })
})
