export const API_URL: string =
  import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export const GOOGLE_LOGIN_URL = `${API_URL}/auth/google/login`

/** Episode numbers only: episode titles can spoil later episodes. */
export interface EpisodeSummary {
  number: number
  /** False when asking will fetch the subtitles first. */
  ready: boolean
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

export interface FoundShow {
  tvmaze_id: number
  title: string
  year: string | null
}

export interface ModelSummary {
  id: string
  label: string
  default: boolean
}

export interface AskRequest {
  show_slug: string
  season: number
  episode: number
  timestamp_sec: number
  question: string
  model?: string
}

export interface Citation {
  season: number
  episode: number
  start_sec: number
  end_sec: number
  text: string
  /** How far into this episode the viewer has seen. */
  episode_seen_sec: number
}

export interface Cutoff {
  show_slug: string
  season: number
  episode: number
  timestamp_sec: number
}

/** The last line counted as seen, to check a fetched file's timing. */
export interface TimingLine {
  chunk_id: number
  start_sec: number
  text: string
  confirmed: boolean
}

export interface AskResponse {
  answer: string
  insufficient_context: boolean
  citations: Array<Citation>
  cutoff: Cutoff
  model: string
  timing: TimingLine | null
  /** Earlier episodes left out: still to fetch, and without subtitles. */
  earlier_waiting: number
  earlier_missing: number
}

export interface MeResponse {
  signed_in: boolean
  sign_in_available: boolean
  email: string | null
  display_name: string | null
}

/** Non-2xx API response; `status`/`reason` drive the UI error copy. */
export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  readonly reason: string | null

  constructor(status: number, detail: string, reason: string | null = null) {
    super(detail || `Request failed (HTTP ${status})`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.reason = reason
  }
}

async function errorInfo(
  response: Response,
): Promise<{ detail: string; reason: string | null }> {
  try {
    const body: unknown = await response.json()
    if (body !== null && typeof body === 'object') {
      const detail =
        'detail' in body && typeof body.detail === 'string' ? body.detail : ''
      const reason =
        'reason' in body && typeof body.reason === 'string' ? body.reason : null
      return { detail, reason }
    }
  } catch {
    // Non-JSON error body; fall through to the status-only message.
  }
  return { detail: '', reason: null }
}

async function throwIfNotOk(response: Response): Promise<void> {
  if (!response.ok) {
    const { detail, reason } = await errorInfo(response)
    throw new ApiError(response.status, detail, reason)
  }
}

/** GET /shows for the picker: show titles plus season/episode numbers only. */
export async function fetchShows(
  fetchImpl: typeof fetch = fetch,
): Promise<Array<ShowSummary>> {
  const response = await fetchImpl(`${API_URL}/shows`)
  await throwIfNotOk(response)
  return (await response.json()) as Array<ShowSummary>
}

/** GET /shows/search: any show by name, not only added ones. */
export async function searchShows(
  query: string,
  fetchImpl: typeof fetch = fetch,
): Promise<Array<FoundShow>> {
  const response = await fetchImpl(
    `${API_URL}/shows/search?q=${encodeURIComponent(query)}`,
  )
  await throwIfNotOk(response)
  return (await response.json()) as Array<FoundShow>
}

/** POST /shows: add a found show, or refresh its episode list. */
export async function addShow(
  tvmazeId: number,
  fetchImpl: typeof fetch = fetch,
): Promise<ShowSummary> {
  const response = await postJson('/shows', { tvmaze_id: tvmazeId }, fetchImpl)
  return (await response.json()) as ShowSummary
}

/** POST /timing: confirm a line's time, or say when it was heard. */
export async function confirmTiming(
  chunkId: number,
  heardSec: number | null,
  fetchImpl: typeof fetch = fetch,
): Promise<void> {
  await postJson(
    '/timing',
    { chunk_id: chunkId, heard_sec: heardSec },
    fetchImpl,
  )
}

async function postJson(
  path: string,
  body: unknown,
  fetchImpl: typeof fetch,
): Promise<Response> {
  const response = await fetchImpl(`${API_URL}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  await throwIfNotOk(response)
  return response
}

/**
 * Picker preselection: the server-flagged default, else the first advertised
 * model (the configured default may not be advertised — e.g. its key is
 * unset while another provider's is), else null.
 */
export function defaultModelId(models: Array<ModelSummary>): string | null {
  return (models.find((model) => model.default) ?? models.at(0))?.id ?? null
}

/** GET /models for the model picker: server-advertised answer models. */
export async function fetchModels(
  fetchImpl: typeof fetch = fetch,
): Promise<Array<ModelSummary>> {
  const response = await fetchImpl(`${API_URL}/models`)
  await throwIfNotOk(response)
  return (await response.json()) as Array<ModelSummary>
}

/** POST /ask; the server computes the spoiler cutoff from the request. */
export async function askQuestion(
  request: AskRequest,
  fetchImpl: typeof fetch = fetch,
): Promise<AskResponse> {
  const response = await postJson('/ask', request, fetchImpl)
  return (await response.json()) as AskResponse
}

/** GET /auth/me for the header sign-in UI; session cookie rides along. */
export async function fetchMe(
  fetchImpl: typeof fetch = fetch,
): Promise<MeResponse> {
  const response = await fetchImpl(`${API_URL}/auth/me`, {
    credentials: 'include',
  })
  await throwIfNotOk(response)
  return (await response.json()) as MeResponse
}

/** POST /auth/logout; deletes the server session behind the cookie. */
export async function logout(fetchImpl: typeof fetch = fetch): Promise<void> {
  const response = await fetchImpl(`${API_URL}/auth/logout`, {
    method: 'POST',
    credentials: 'include',
  })
  await throwIfNotOk(response)
}
