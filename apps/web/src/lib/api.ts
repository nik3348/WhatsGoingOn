export const API_URL: string =
  import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export interface HealthResponse {
  status: 'ok' | 'error'
  db: string
}

/** Episode numbers only: episode titles can spoil later episodes. */
export interface EpisodeSummary {
  number: number
}

export interface SeasonSummary {
  number: number
  episodes: Array<EpisodeSummary>
}

export interface ShowSummary {
  slug: string
  title: string
  seasons: Array<SeasonSummary>
}

export interface AskRequest {
  show_slug: string
  season: number
  episode: number
  timestamp_sec: number
  question: string
}

export interface Citation {
  season: number
  episode: number
  start_sec: number
  end_sec: number
}

export interface Cutoff {
  show_slug: string
  season: number
  episode: number
  timestamp_sec: number
}

export interface AskResponse {
  answer: string
  insufficient_context: boolean
  citations: Array<Citation>
  cutoff: Cutoff
}

/** Non-2xx API response; `status` drives the UI error copy. */
export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail || `Request failed (HTTP ${status})`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

async function errorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (body !== null && typeof body === 'object' && 'detail' in body) {
      const detail = body.detail
      if (typeof detail === 'string') return detail
    }
  } catch {
    // Non-JSON error body; fall through to the status-only message.
  }
  return ''
}

async function throwIfNotOk(response: Response): Promise<void> {
  if (!response.ok) {
    throw new ApiError(response.status, await errorDetail(response))
  }
}

/** GET /health on the API; throws when the API is not healthy. */
export async function fetchHealth(
  fetchImpl: typeof fetch = fetch,
): Promise<HealthResponse> {
  const response = await fetchImpl(`${API_URL}/health`)
  if (!response.ok) {
    throw new Error(`Health check failed (HTTP ${response.status})`)
  }
  return (await response.json()) as HealthResponse
}

/** GET /shows for the picker: show titles plus season/episode numbers only. */
export async function fetchShows(
  fetchImpl: typeof fetch = fetch,
): Promise<Array<ShowSummary>> {
  const response = await fetchImpl(`${API_URL}/shows`)
  await throwIfNotOk(response)
  return (await response.json()) as Array<ShowSummary>
}

/** POST /ask; the server computes the spoiler cutoff from the request. */
export async function askQuestion(
  request: AskRequest,
  fetchImpl: typeof fetch = fetch,
): Promise<AskResponse> {
  const response = await fetchImpl(`${API_URL}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  await throwIfNotOk(response)
  return (await response.json()) as AskResponse
}
