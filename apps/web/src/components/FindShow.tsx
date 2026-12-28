import { useState } from 'react'

import type { FoundShow, ShowSummary } from '../lib/api'
import { ApiError, addShow, searchShows } from '../lib/api'

/** Search every show by name and add the chosen one. */
export function FindShow({
  open,
  onAdded,
}: {
  open?: boolean
  onAdded: (show: ShowSummary) => void
}) {
  const [expanded, setExpanded] = useState(open ?? false)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Array<FoundShow> | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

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

  return (
    <details
      className="find"
      open={expanded}
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary data-testid="find-show">Find a show</summary>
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
          placeholder="Show name"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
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
      <div aria-live="polite">
        {results?.length === 0 && <p>No show by that name was found.</p>}
        {results && results.length > 0 && (
          <ul>
            {results.map((show) => (
              <li key={show.tvmaze_id}>
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      onAdded(await addShow(show.tvmaze_id))
                      setResults(null)
                      setQuery('')
                      setExpanded(false)
                    })
                  }
                >
                  {show.title}
                  {show.year && <span className="note"> {show.year}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="note">
        Show list from <a href="https://www.tvmaze.com">TVmaze</a>. Subtitles
        provided by <a href="https://opensubtitles.com">OpenSubtitles.com</a>.
      </p>
    </details>
  )
}
