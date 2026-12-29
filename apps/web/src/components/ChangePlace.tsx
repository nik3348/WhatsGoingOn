import { useEffect, useRef, useState } from 'react'

import type { FoundShow, ShowSummary } from '../lib/api'
import { ApiError, addShow, searchShows } from '../lib/api'
import type { Place } from '../lib/place'
import { matchingShows, nextEpisode } from '../lib/place'

interface PickerProps {
  shows: Array<ShowSummary>
  place: Place | null
  onPick: (show: ShowSummary, season: number, episode: number) => void
  onAdded: (show: ShowSummary) => void
}

/** The picker in a panel over the page. Render it only while it is open. */
export function ChangePanel({
  onClose,
  onPick,
  ...picker
}: PickerProps & { place: Place; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    // No closing cleanup: Strict Mode would run it and fire onClose.
    if (!dialogRef.current?.open) dialogRef.current?.showModal()
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className="panel"
      data-testid="change-panel"
      aria-labelledby="change-title"
      onClose={onClose}
    >
      <div className="panel-head">
        <h2 id="change-title">Change what you’re watching</h2>
        <button
          type="button"
          className="quiet"
          onClick={() => dialogRef.current?.close()}
        >
          Close
        </button>
      </div>
      <PlacePicker
        {...picker}
        onPick={(...picked) => {
          onPick(...picked)
          // Closing, not just unmounting, returns the focus to "Change".
          dialogRef.current?.close()
        }}
      />
    </dialog>
  )
}

/** Choose an episode of the viewer's shows, or find a new show. */
export function PlacePicker({ shows, place, onPick, onAdded }: PickerProps) {
  // Looking around changes only these; picking an episode changes the place.
  const [browsed, setBrowsed] = useState(place?.showSlug)
  const [seasonNumber, setSeasonNumber] = useState(place?.season)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Array<FoundShow> | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const browsedRef = useRef<HTMLLIElement>(null)
  const justAdded = useRef(false)

  useEffect(() => {
    browsedRef.current?.scrollIntoView({ block: 'nearest' })
    // The search result that had the focus is gone.
    if (justAdded.current) browsedRef.current?.querySelector('button')?.focus()
    justAdded.current = false
  }, [browsed])

  function browse(slug: string) {
    setBrowsed(slug)
    setSeasonNumber(slug === place?.showSlug ? place.season : undefined)
  }

  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (failure: unknown) {
      setError(
        failure instanceof ApiError && failure.status === 404
          ? 'That show has no episodes to ask about yet.'
          : 'The show search is not working right now. Please try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  const current = shows.find((show) => show.slug === place?.showSlug)
  const next = current && place && nextEpisode(current, place)
  const matching = matchingShows(shows, query)

  return (
    <div className="picker">
      {next && (
        <button
          type="button"
          className="primary"
          data-testid="next-episode"
          onClick={() => onPick(current, next.season, next.episode)}
        >
          {`Next episode, S${next.season} E${next.episode}`}
        </button>
      )}
      <form
        role="search"
        onSubmit={(event) => {
          event.preventDefault()
          const wanted = query.trim()
          if (wanted === '') return
          void run(async () => setResults(await searchShows(wanted)))
        }}
      >
        <input
          aria-label="Show name"
          data-testid="find-input"
          type="search"
          maxLength={100}
          autoComplete="off"
          enterKeyHint="search"
          placeholder="Find any show"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            setResults(null)
          }}
        />
        <button
          type="submit"
          className="quiet"
          disabled={busy || query.trim() === ''}
        >
          Search
        </button>
      </form>
      {error && (
        <p role="alert" className="error-text">
          {error}
        </p>
      )}
      {matching.length > 0 && (
        <ul aria-label="Your shows">
          {matching.map((show) => {
            const open = show.slug === browsed
            return (
              <li key={show.slug} ref={open ? browsedRef : undefined}>
                <button
                  type="button"
                  className="quiet"
                  aria-pressed={open}
                  onClick={() => browse(show.slug)}
                >
                  {show.title}
                </button>
                {open && (
                  <Episodes
                    show={show}
                    place={place}
                    seasonNumber={seasonNumber}
                    onSeason={setSeasonNumber}
                    onPick={onPick}
                  />
                )}
              </li>
            )
          })}
        </ul>
      )}
      <div aria-live="polite">
        {results?.length === 0 && <p>No show by that name was found.</p>}
        {results && results.length > 0 && (
          <>
            <h3>More shows</h3>
            <ul>
              {results.map((show) => (
                <li key={show.tvmaze_id}>
                  <button
                    type="button"
                    className="quiet"
                    disabled={busy}
                    onClick={() =>
                      void run(async () => {
                        const added = await addShow(show.tvmaze_id)
                        justAdded.current = true
                        onAdded(added)
                        browse(added.slug)
                        setResults(null)
                        setQuery('')
                      })
                    }
                  >
                    {show.title}
                    {show.year && <span className="note"> {show.year}</span>}
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <p className="note">
        Show list from <a href="https://www.tvmaze.com">TVmaze</a>. Subtitles
        provided by <a href="https://opensubtitles.com">OpenSubtitles.com</a>.
      </p>
    </div>
  )
}

function Episodes({
  show,
  place,
  seasonNumber,
  onSeason,
  onPick,
}: Pick<PickerProps, 'place' | 'onPick'> & {
  show: ShowSummary
  seasonNumber: number | undefined
  onSeason: (season: number) => void
}) {
  const season =
    show.seasons.find((item) => item.number === seasonNumber) ??
    show.seasons.at(0)
  if (!season) return null
  return (
    <div className="episodes">
      <label>
        Season{' '}
        <select
          data-testid="season-select"
          value={season.number}
          onChange={(event) => onSeason(Number(event.target.value))}
        >
          {show.seasons.map((item) => (
            <option key={item.number} value={item.number}>
              {item.number}
            </option>
          ))}
        </select>
      </label>
      <div className="episode-grid" role="group" aria-label="Episodes">
        {season.episodes.map(({ number }) => (
          <button
            key={number}
            type="button"
            className="quiet"
            aria-label={`Episode ${number}`}
            aria-current={
              show.slug === place?.showSlug &&
              season.number === place.season &&
              number === place.episode
                ? 'true'
                : undefined
            }
            onClick={() => onPick(show, season.number, number)}
          >
            {number}
          </button>
        ))}
      </div>
    </div>
  )
}
