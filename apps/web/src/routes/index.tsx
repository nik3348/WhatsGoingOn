import { createFileRoute } from '@tanstack/react-router'
import { useCallback, useEffect, useRef, useState } from 'react'

import type {
  AskResponse,
  HealthResponse,
  MeResponse,
  ModelSummary,
  ShowSummary,
} from '../lib/api'
import {
  ApiError,
  GOOGLE_LOGIN_URL,
  askQuestion,
  fetchHealth,
  fetchMe,
  fetchModels,
  fetchShows,
  logout,
} from '../lib/api'
import { formatMmSs, parseMmSs } from '../lib/timestamp'

export const Route = createFileRoute('/')({ component: Home })

type HealthState =
  | { status: 'loading' }
  | { status: 'ok'; data: HealthResponse }
  | { status: 'error'; message: string }

type ShowsState =
  | { status: 'loading' }
  | { status: 'ok'; data: Array<ShowSummary> }
  | { status: 'error'; message: string }

type ModelsState =
  | { status: 'loading' }
  | { status: 'ok'; data: Array<ModelSummary> }
  | { status: 'error'; message: string }

const MAX_QUESTION_LENGTH = 500

function firstSelection(shows: Array<ShowSummary>) {
  const show = shows.at(0)
  const season = show?.seasons.at(0)
  return {
    showSlug: show?.slug ?? null,
    season: season?.number ?? null,
    episode: season?.episodes.at(0)?.number ?? null,
  }
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      switch (error.reason) {
        case 'guest_limit':
          return "Today's free questions are used up. Sign in for more questions."
        case 'user_limit':
          return "You've reached today's question limit — it resets at midnight."
        case 'global_limit':
          return "Today's questions are all used up — please come back tomorrow."
        case 'account_disabled':
          return 'This account is disabled.'
        default:
          break
      }
    }
    if (error.status === 503) {
      return 'The answering service is unavailable right now. Please try again later.'
    }
    if (error.status === 404) {
      return 'That show or episode is no longer available. The list has been refreshed — please pick again.'
    }
    if (error.status === 422) {
      return 'The API rejected those inputs — check the timestamp and question, then try again.'
    }
    return `Something went wrong (HTTP ${error.status}). Please try again.`
  }
  return 'Could not reach the API. Is it running?'
}

function Home() {
  const [health, setHealth] = useState<HealthState>({ status: 'loading' })
  const [showsState, setShowsState] = useState<ShowsState>({
    status: 'loading',
  })
  const [modelsState, setModelsState] = useState<ModelsState>({
    status: 'loading',
  })
  const [modelId, setModelId] = useState<string | null>(null)
  const [showSlug, setShowSlug] = useState<string | null>(null)
  const [season, setSeason] = useState<number | null>(null)
  const [episode, setEpisode] = useState<number | null>(null)
  const [timestamp, setTimestamp] = useState('')
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<AskResponse | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [me, setMe] = useState<MeResponse | null>(null)
  const [authError, setAuthError] = useState(false)
  const [limitReason, setLimitReason] = useState<string | null>(null)
  const requestId = useRef(0)

  const loadShows = useCallback(async () => {
    setShowsState({ status: 'loading' })
    try {
      const shows = await fetchShows()
      setShowsState({ status: 'ok', data: shows })
      const first = firstSelection(shows)
      setShowSlug(first.showSlug)
      setSeason(first.season)
      setEpisode(first.episode)
    } catch (error: unknown) {
      setShowsState({
        status: 'error',
        message: error instanceof Error ? error.message : String(error),
      })
    }
  }, [])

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

    fetchMe()
      .then((data) => {
        if (active) setMe(data)
      })
      .catch(() => {
        if (active) setMe(null)
      })

    fetchModels()
      .then((data) => {
        if (!active) return
        setModelsState({ status: 'ok', data })
        const serverDefault = data.find((model) => model.default)
        if (serverDefault) setModelId(serverDefault.id)
      })
      .catch((error: unknown) => {
        // Picker stays disabled; asks go out model-less (server default).
        if (active) {
          setModelsState({
            status: 'error',
            message: error instanceof Error ? error.message : String(error),
          })
        }
      })

    if (
      new URLSearchParams(window.location.search).get('auth_error') ===
      'sign_in_failed'
    ) {
      setAuthError(true)
    }

    void loadShows()

    return () => {
      active = false
    }
  }, [loadShows])

  const shows = showsState.status === 'ok' ? showsState.data : []
  const selectedShow =
    shows.find((show) => show.slug === showSlug) ?? shows.at(0) ?? null
  const selectedSeason =
    selectedShow?.seasons.find((item) => item.number === season) ??
    selectedShow?.seasons.at(0) ??
    null
  const episodeExists =
    episode !== null &&
    (selectedSeason?.episodes.some((item) => item.number === episode) ?? false)
  const selectedEpisodeNumber = episodeExists
    ? episode
    : (selectedSeason?.episodes.at(0)?.number ?? null)

  const timestampSec = parseMmSs(timestamp)
  const timestampError =
    timestamp.trim() !== '' && timestampSec === null
      ? 'Enter a timestamp as mm:ss (for example 10:30).'
      : null
  const questionTooLong = question.length > MAX_QUESTION_LENGTH
  const canSubmit =
    showsState.status === 'ok' &&
    selectedShow !== null &&
    selectedSeason !== null &&
    selectedEpisodeNumber !== null &&
    timestampSec !== null &&
    question.trim().length > 0 &&
    !questionTooLong &&
    !pending

  function handleShowChange(slug: string) {
    const show = shows.find((item) => item.slug === slug)
    const firstSeason = show?.seasons.at(0) ?? null
    setShowSlug(slug)
    setSeason(firstSeason?.number ?? null)
    setEpisode(firstSeason?.episodes.at(0)?.number ?? null)
  }

  function handleSeasonChange(number: number) {
    const nextSeason = selectedShow?.seasons.find(
      (item) => item.number === number,
    )
    setSeason(number)
    setEpisode(nextSeason?.episodes.at(0)?.number ?? null)
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    // `canSubmit` is an aliased condition, so TS narrows the selections
    // and timestamp to non-null past this guard.
    if (!canSubmit) {
      return
    }

    const id = ++requestId.current
    setPending(true)
    setSubmitError(null)
    setLimitReason(null)
    setResult(null)
    try {
      const answer = await askQuestion({
        show_slug: selectedShow.slug,
        season: selectedSeason.number,
        episode: selectedEpisodeNumber,
        timestamp_sec: timestampSec,
        question: question.trim(),
        ...(modelId ? { model: modelId } : {}),
      })
      if (requestId.current === id) setResult(answer)
    } catch (error: unknown) {
      if (requestId.current !== id) return
      const reason = error instanceof ApiError ? error.reason : null
      setLimitReason(reason)
      setSubmitError(
        reason === 'guest_limit' && !me?.sign_in_available
          ? "Today's free questions are used up — please come back tomorrow."
          : errorMessage(error),
      )
      if (error instanceof ApiError && error.status === 404) {
        void loadShows()
      }
    } finally {
      if (requestId.current === id) setPending(false)
    }
  }

  async function handleSignOut() {
    try {
      await logout()
    } catch {
      // Local sign-out state clears either way; the server session may
      // already be gone, which is the same end state.
    } finally {
      setMe((prev) =>
        prev
          ? { ...prev, signed_in: false, email: null, display_name: null }
          : prev,
      )
    }
  }

  const cutoffShowTitle = result
    ? (shows.find((show) => show.slug === result.cutoff.show_slug)?.title ??
      result.cutoff.show_slug)
    : null

  return (
    <main>
      <h1>What Is Going On</h1>
      <p>Spoiler-free answers about the episode you are watching.</p>

      <section aria-label="API status">
        {health.status === 'loading' && <p>Checking the API…</p>}
        {health.status === 'ok' && (
          <p data-testid="api-status">API online — database {health.data.db}</p>
        )}
        {health.status === 'error' && (
          <p data-testid="api-status">API unavailable: {health.message}</p>
        )}
      </section>

      {authError && (
        <p data-testid="auth-error" role="alert" className="error-text">
          Sign-in failed — please try again.
        </p>
      )}
      {me?.signed_in ? (
        <p data-testid="signed-in-as">
          Signed in as {me.display_name ?? me.email}{' '}
          <button
            type="button"
            data-testid="sign-out-button"
            onClick={() => void handleSignOut()}
          >
            Sign out
          </button>
        </p>
      ) : me?.sign_in_available ? (
        <a data-testid="sign-in-link" href={GOOGLE_LOGIN_URL}>
          Sign in with Google
        </a>
      ) : null}

      <section>
        <h2>Ask about this scene</h2>

        {showsState.status === 'loading' && (
          <p data-testid="shows-loading">Loading shows…</p>
        )}
        {showsState.status === 'error' && (
          <div>
            <p data-testid="shows-error" role="alert">
              Could not load shows: {showsState.message}
            </p>
            <button type="button" onClick={() => void loadShows()}>
              Retry
            </button>
          </div>
        )}
        {showsState.status === 'ok' && shows.length === 0 && (
          <p data-testid="shows-empty">No shows have been ingested yet.</p>
        )}

        <form onSubmit={handleSubmit} noValidate>
          <div className="field">
            <label htmlFor="show-select">Show</label>
            <select
              id="show-select"
              data-testid="show-select"
              value={selectedShow?.slug ?? ''}
              onChange={(event) => handleShowChange(event.target.value)}
              disabled={showsState.status !== 'ok' || shows.length === 0}
            >
              {shows.map((show) => (
                <option key={show.slug} value={show.slug}>
                  {show.title}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="season-select">Season</label>
            <select
              id="season-select"
              data-testid="season-select"
              value={selectedSeason?.number ?? ''}
              onChange={(event) =>
                handleSeasonChange(Number(event.target.value))
              }
              disabled={selectedShow === null}
            >
              {(selectedShow?.seasons ?? []).map((item) => (
                <option key={item.number} value={item.number}>
                  Season {item.number}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="episode-select">Episode</label>
            <select
              id="episode-select"
              data-testid="episode-select"
              value={selectedEpisodeNumber ?? ''}
              onChange={(event) => setEpisode(Number(event.target.value))}
              disabled={selectedSeason === null}
            >
              {(selectedSeason?.episodes ?? []).map((item) => (
                <option key={item.number} value={item.number}>
                  Episode {item.number}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="model-select">Answer model</label>
            <select
              id="model-select"
              data-testid="model-select"
              value={modelId ?? ''}
              onChange={(event) => setModelId(event.target.value || null)}
              disabled={
                modelsState.status !== 'ok' || modelsState.data.length === 0
              }
            >
              {modelsState.status === 'ok' &&
                modelsState.data.map((model) => (
                  <option key={model.id} value={model.id}>
                    {model.label}
                  </option>
                ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="timestamp-input">Timestamp (mm:ss)</label>
            <input
              id="timestamp-input"
              data-testid="timestamp-input"
              type="text"
              inputMode="numeric"
              autoComplete="off"
              placeholder="10:30"
              value={timestamp}
              onChange={(event) => setTimestamp(event.target.value)}
              aria-invalid={timestampError !== null}
              aria-describedby={
                timestampError !== null ? 'timestamp-error' : undefined
              }
            />
            {timestampError !== null && (
              <p
                id="timestamp-error"
                data-testid="timestamp-error"
                className="error-text"
              >
                {timestampError}
              </p>
            )}
          </div>

          <div className="field">
            <label htmlFor="question-input">Question</label>
            <textarea
              id="question-input"
              data-testid="question-input"
              rows={3}
              maxLength={MAX_QUESTION_LENGTH}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="What is going on here?"
            />
          </div>

          <button type="submit" data-testid="ask-submit" disabled={!canSubmit}>
            {pending ? 'Asking…' : 'Ask'}
          </button>
        </form>

        {submitError !== null && (
          <p data-testid="form-error" role="alert" className="error-text">
            {submitError}
          </p>
        )}
        {limitReason === 'guest_limit' && me?.sign_in_available && (
          <p>
            <a data-testid="sign-in-link-limit" href={GOOGLE_LOGIN_URL}>
              Sign in with Google
            </a>{' '}
            for more questions.
          </p>
        )}
      </section>

      {result !== null && (
        <section
          aria-label="Answer"
          aria-live="polite"
          data-testid="answer-panel"
          className="answer-panel"
        >
          <h2>Answer</h2>
          <p data-testid="answer-text">{result.answer}</p>
          <p data-testid="answer-model">
            Answered by{' '}
            {modelsState.status === 'ok'
              ? (modelsState.data.find((model) => model.id === result.model)
                  ?.label ?? result.model)
              : result.model}
          </p>
          <p data-testid="cutoff-line">
            Through {cutoffShowTitle} S{result.cutoff.season}E
            {result.cutoff.episode} at {formatMmSs(result.cutoff.timestamp_sec)}
          </p>
          {result.citations.length > 0 && (
            <>
              <h3>Citations</h3>
              <ul data-testid="citations">
                {result.citations.map((citation, index) => (
                  <li key={index}>
                    S{citation.season}E{citation.episode} ·{' '}
                    {formatMmSs(citation.start_sec)}–
                    {formatMmSs(citation.end_sec)}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
    </main>
  )
}
