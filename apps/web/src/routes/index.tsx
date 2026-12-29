import { createFileRoute } from '@tanstack/react-router'
import { useCallback, useEffect, useRef, useState } from 'react'

import { AnswerBody } from '../components/AnswerCard'
import { FindShow } from '../components/FindShow'
import { TimingCheck } from '../components/TimingCheck'
import type {
  AskResponse,
  MeResponse,
  ModelSummary,
  ShowSummary,
} from '../lib/api'
import {
  ApiError,
  GOOGLE_LOGIN_URL,
  askQuestion,
  defaultModelId,
  fetchMe,
  fetchModels,
  fetchShows,
  logout,
} from '../lib/api'
import type { Place } from '../lib/place'
import { restorePlace, savePlace } from '../lib/place'
import { formatMmSs, nudgeTime, parseMmSs, typedTime } from '../lib/timestamp'

export const Route = createFileRoute('/')({ component: Home })

type ShowsState =
  | { status: 'loading' }
  | { status: 'ok'; data: Array<ShowSummary> }
  | { status: 'error' }

interface Entry {
  id: number
  question: string
  response: AskResponse
}

const MAX_QUESTION_LENGTH = 500
const NUDGES = [
  { label: '\u22121 min', deltaSec: -60 },
  { label: '+1 min', deltaSec: 60 },
  { label: '+5 min', deltaSec: 300 },
]
const STARTERS = [
  'What is going on here?',
  'Who are these people?',
  'Catch me up on the story so far',
]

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
    switch (error.reason) {
      case 'no_subtitles':
        return 'No usable English subtitles were found for this episode, so it can’t be answered yet. It will be checked again tomorrow.'
      case 'download_limit':
        return 'Today’s subtitle downloads are used up. Please try this episode again tomorrow.'
      case 'subtitles_unavailable':
        return 'The subtitles for this episode could not be fetched. Please try again in a few minutes.'
      default:
        break
    }
    if (error.status === 503) {
      return 'The answering service is unavailable right now. Please try again later.'
    }
    if (error.status === 404) {
      return 'That show or episode is no longer available. The list has been refreshed — please pick again.'
    }
    if (error.status === 422) {
      return 'That question could not be sent. Check the time and the question, then try again.'
    }
    return `Something went wrong (HTTP ${error.status}). Please try again.`
  }
  return 'Could not reach the answering service. Check your connection, then try again.'
}

function Home() {
  const [showsState, setShowsState] = useState<ShowsState>({
    status: 'loading',
  })
  const [models, setModels] = useState<Array<ModelSummary>>([])
  const [modelId, setModelId] = useState<string | null>(null)
  const [place, setPlace] = useState<Place | null>(null)
  const [timeLeft, setTimeLeft] = useState(false)
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  // Newest first; kept until reload.
  const [entries, setEntries] = useState<Array<Entry>>([])
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [me, setMe] = useState<MeResponse | null>(null)
  const [authError, setAuthError] = useState(false)
  const [limitReason, setLimitReason] = useState<string | null>(null)
  const answerRef = useRef<HTMLElement>(null)

  const loadShows = useCallback(async () => {
    setShowsState({ status: 'loading' })
    try {
      const data = await fetchShows()
      setPlace(restorePlace(data))
      setShowsState({ status: 'ok', data })
    } catch {
      setShowsState({ status: 'error' })
    }
  }, [])

  useEffect(() => {
    let active = true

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
        setModels(data)
        setModelId(defaultModelId(data))
      })
      .catch(() => {
        // No picker; asks go out model-less (server default).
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

  useEffect(() => {
    if (place) savePlace(place)
  }, [place])

  useEffect(() => {
    if (pending !== null) answerRef.current?.scrollIntoView({ block: 'start' })
  }, [pending])

  const shows = showsState.status === 'ok' ? showsState.data : []
  const selectedShow = shows.find((show) => show.slug === place?.showSlug)
  const selectedSeason = selectedShow?.seasons.find(
    (season) => season.number === place?.season,
  )

  const episodeReady = selectedSeason?.episodes.find(
    (episode) => episode.number === place?.episode,
  )?.ready

  const time = place?.time ?? ''
  const timeSec = parseMmSs(time)
  // While "10" is still being typed it is unfinished, not wrong.
  const timeError =
    time !== '' && timeSec === null && (time.includes(':') || timeLeft)
      ? 'Enter the time as minutes and seconds, for example 10:30.'
      : null
  const ready = place !== null && timeSec !== null && pending === null

  /** Move to another episode. Keeping the time could reveal that episode. */
  function goTo(show: ShowSummary, seasonNumber?: number, episode?: number) {
    const season =
      show.seasons.find((item) => item.number === seasonNumber) ??
      show.seasons.at(0)
    const episodeNumber = episode ?? season?.episodes.at(0)?.number
    if (!season || episodeNumber === undefined) return
    setPlace({
      showSlug: show.slug,
      season: season.number,
      episode: episodeNumber,
      time: '',
    })
  }

  function setTime(value: string) {
    setPlace((prev) => prev && { ...prev, time: value })
  }

  function handleAdded(show: ShowSummary) {
    setShowsState((prev) => {
      const others =
        prev.status === 'ok'
          ? prev.data.filter((item) => item.slug !== show.slug)
          : []
      return {
        status: 'ok',
        data: [...others, show].sort((a, b) => a.title.localeCompare(b.title)),
      }
    })
    goTo(show)
  }

  async function ask(text: string) {
    const asked = text.trim()
    if (!ready || asked === '') return

    setPending(asked)
    setSubmitError(null)
    setLimitReason(null)
    try {
      const response = await askQuestion({
        show_slug: place.showSlug,
        season: place.season,
        episode: place.episode,
        timestamp_sec: timeSec,
        question: asked,
        ...(modelId ? { model: modelId } : {}),
      })
      setEntries((prev) => [
        { id: prev.length, question: asked, response },
        ...prev,
      ])
      setQuestion('')
      if (!episodeReady) {
        // The list still says this episode needs fetching.
        fetchShows()
          .then((data) => setShowsState({ status: 'ok', data }))
          .catch(() => undefined)
      }
    } catch (error: unknown) {
      const reason = error instanceof ApiError ? error.reason : null
      setQuestion(asked)
      setLimitReason(reason)
      setSubmitError(
        reason === 'guest_limit' && !me?.sign_in_available
          ? "Today's free questions are used up. Please come back tomorrow."
          : errorMessage(error),
      )
      if (error instanceof ApiError && error.status === 404 && !reason) {
        void loadShows()
      }
    } finally {
      setPending(null)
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

  const latest = pending === null ? entries.at(0) : undefined
  const earlier = pending === null ? entries.slice(1) : entries
  const started = pending !== null || entries.length > 0

  return (
    <main>
      <header>
        <h1>What Is Going On</h1>
        {me?.signed_in ? (
          <p data-testid="signed-in-as">
            {me.display_name ?? me.email}{' '}
            <button
              type="button"
              className="link"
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
      </header>

      {authError && (
        <p data-testid="auth-error" role="alert" className="error-text">
          Sign-in failed. Please try again.
        </p>
      )}

      {showsState.status === 'loading' && (
        <p data-testid="shows-loading">Loading shows…</p>
      )}
      {showsState.status === 'error' && (
        <div data-testid="shows-error" role="alert">
          <p className="error-text">
            Could not load the shows. Check your connection, then try again.
          </p>
          <button
            type="button"
            className="quiet"
            onClick={() => void loadShows()}
          >
            Try again
          </button>
        </div>
      )}
      {showsState.status === 'ok' && place === null && (
        <FindShow open onAdded={handleAdded} />
      )}

      {place && selectedShow && selectedSeason && (
        <>
          <section
            aria-label="Where you are"
            className={started ? 'place place-compact' : 'place'}
          >
            <p className="sentence">
              I’m watching{' '}
              <select
                aria-label="Show"
                data-testid="show-select"
                value={place.showSlug}
                onChange={(event) => {
                  const show = shows.find(
                    (item) => item.slug === event.target.value,
                  )
                  if (show) goTo(show)
                }}
              >
                {shows.map((show) => (
                  <option key={show.slug} value={show.slug}>
                    {show.title}
                  </option>
                ))}
              </select>
              , season{' '}
              <select
                aria-label="Season"
                data-testid="season-select"
                value={place.season}
                onChange={(event) =>
                  goTo(selectedShow, Number(event.target.value))
                }
              >
                {selectedShow.seasons.map((item) => (
                  <option key={item.number} value={item.number}>
                    {item.number}
                  </option>
                ))}
              </select>
              , episode{' '}
              <select
                aria-label="Episode"
                data-testid="episode-select"
                value={place.episode}
                onChange={(event) =>
                  goTo(selectedShow, place.season, Number(event.target.value))
                }
              >
                {selectedSeason.episodes.map((item) => (
                  <option key={item.number} value={item.number}>
                    {item.number}
                  </option>
                ))}
              </select>
              , at{' '}
              <input
                aria-label="Time in the episode"
                data-testid="timestamp-input"
                type="text"
                inputMode="numeric"
                autoComplete="off"
                placeholder="mm:ss"
                value={time}
                onChange={(event) => {
                  setTimeLeft(false)
                  setTime(typedTime(event.target.value))
                }}
                onBlur={() => setTimeLeft(true)}
                aria-invalid={timeError !== null}
                aria-describedby={timeError ? 'time-error' : undefined}
              />
            </p>
            <div className="nudges">
              {NUDGES.map(({ label, deltaSec }) => {
                const moved = nudgeTime(time, deltaSec)
                return (
                  <button
                    key={label}
                    type="button"
                    className="quiet"
                    disabled={moved === null}
                    onClick={() => moved !== null && setTime(moved)}
                  >
                    {label}
                  </button>
                )
              })}
            </div>
            {timeError && (
              <p
                id="time-error"
                data-testid="timestamp-error"
                className="error-text"
              >
                {timeError}
              </p>
            )}
            <FindShow onAdded={handleAdded} />
          </section>

          <section
            ref={answerRef}
            aria-label="Answer"
            aria-live="polite"
            className="answer"
          >
            {pending !== null && (
              <>
                <h2>{pending}</h2>
                <p className="waiting">
                  {episodeReady
                    ? 'Going over what you’ve seen so far…'
                    : 'Getting this episode’s subtitles, then answering…'}
                </p>
              </>
            )}
            {latest && (
              <div key={latest.id} data-testid="answer-panel">
                <h2>{latest.question}</h2>
                <AnswerBody response={latest.response} />
                <p className="note" data-testid="cutoff-line">
                  {askedAt(latest.response, shows)}
                </p>
                <Unread response={latest.response} />
                {latest.response.timing && (
                  <TimingCheck timing={latest.response.timing} />
                )}
              </div>
            )}
          </section>

          <form
            onSubmit={(event) => {
              event.preventDefault()
              void ask(question)
            }}
          >
            <textarea
              aria-label="Your question"
              data-testid="question-input"
              rows={started ? 2 : 3}
              maxLength={MAX_QUESTION_LENGTH}
              value={question}
              enterKeyHint="send"
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (
                  event.key === 'Enter' &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault()
                  void ask(question)
                }
              }}
              placeholder={
                timeSec === null
                  ? 'Set the time above, then ask'
                  : `Ask about anything up to ${formatMmSs(timeSec)}`
              }
            />
            <button
              type="submit"
              className="primary"
              data-testid="ask-submit"
              disabled={!ready || question.trim() === ''}
            >
              {pending === null ? 'Ask' : 'Asking…'}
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

          {!started && (
            <section className="starters" aria-labelledby="starters-title">
              <h2 id="starters-title">Or start with one of these</h2>
              {STARTERS.map((starter) => (
                <button
                  key={starter}
                  type="button"
                  className="quiet"
                  disabled={!ready}
                  onClick={() => void ask(starter)}
                >
                  {starter}
                </button>
              ))}
            </section>
          )}

          {earlier.length > 0 && (
            <details className="earlier" data-testid="earlier">
              <summary>{`Earlier questions (${earlier.length})`}</summary>
              {earlier.map((entry) => (
                <details key={entry.id} data-testid="earlier-question">
                  <summary>
                    {entry.question}
                    <span className="note">
                      {askedAt(entry.response, shows)}
                    </span>
                  </summary>
                  <AnswerBody response={entry.response} />
                </details>
              ))}
            </details>
          )}

          {models.length > 0 && (
            <details className="settings">
              <summary>Settings</summary>
              <label htmlFor="model-select">Answers written by</label>
              <select
                id="model-select"
                data-testid="model-select"
                value={modelId ?? ''}
                onChange={(event) => setModelId(event.target.value || null)}
              >
                {models.map((model) => (
                  <option key={model.id} value={model.id}>
                    {model.label}
                  </option>
                ))}
              </select>
            </details>
          )}
        </>
      )}
    </main>
  )
}

/** Which earlier episodes an answer could not use. */
function Unread({ response }: { response: AskResponse }) {
  const { earlier_waiting: waiting, earlier_missing: missing } = response
  if (waiting + missing === 0) return null
  return (
    <p className="note" data-testid="unread">
      {waiting > 0 &&
        `This answer leaves out ${episodes(waiting)} I haven’t read yet. I’m reading them now, as far as today’s download limit allows. `}
      {missing > 0 && `I couldn’t find subtitles for ${episodes(missing)}.`}
    </p>
  )
}

function episodes(count: number): string {
  return count === 1 ? '1 earlier episode' : `${count} earlier episodes`
}

/** The server's cutoff in words, so a kept answer still says what it covers. */
function askedAt({ cutoff }: AskResponse, shows: Array<ShowSummary>): string {
  const title =
    shows.find((show) => show.slug === cutoff.show_slug)?.title ??
    cutoff.show_slug
  return `Asked at ${formatMmSs(cutoff.timestamp_sec)} in ${title}, season ${cutoff.season}, episode ${cutoff.episode}`
}
