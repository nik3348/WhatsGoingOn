import type { ShowSummary } from './api'

/** Where the viewer is. `time` is kept as typed. */
export interface Place {
  showSlug: string
  season: number
  episode: number
  time: string
}

const STORAGE_KEY = 'place'

export function savePlace(place: Place): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(place))
  } catch {
    // Storage is blocked or full; the place just is not remembered.
  }
}

/** The saved place if that episode still exists, else the first episode. */
export function restorePlace(shows: Array<ShowSummary>): Place | null {
  const saved = readSaved()
  const savedExists = shows
    .find((show) => show.slug === saved?.showSlug)
    ?.seasons.find((season) => season.number === saved?.season)
    ?.episodes.some((episode) => episode.number === saved?.episode)
  if (saved && savedExists) {
    return {
      showSlug: saved.showSlug as string,
      season: saved.season as number,
      episode: saved.episode as number,
      time: typeof saved.time === 'string' ? saved.time : '',
    }
  }

  const show = shows.at(0)
  const season = show?.seasons.at(0)
  const episode = season?.episodes.at(0)
  if (!show || !season || !episode) return null
  return {
    showSlug: show.slug,
    season: season.number,
    episode: episode.number,
    time: '',
  }
}

/** Whether nothing in the show comes before this episode. */
export function isFirstEpisode(show: ShowSummary, place: Place): boolean {
  const season = show.seasons.at(0)
  return (
    season?.number === place.season &&
    season.episodes.at(0)?.number === place.episode
  )
}

/** The next listed episode after this one, or null after the last. */
export function nextEpisode(
  show: ShowSummary,
  place: Place,
): { season: number; episode: number } | null {
  const all = show.seasons.flatMap((season) =>
    season.episodes.map((episode) => ({
      season: season.number,
      episode: episode.number,
    })),
  )
  const current = all.findIndex(
    (item) => item.season === place.season && item.episode === place.episode,
  )
  return current === -1 ? null : (all.at(current + 1) ?? null)
}

/** The shows whose title contains what was typed. */
export function matchingShows(
  shows: Array<ShowSummary>,
  query: string,
): Array<ShowSummary> {
  const wanted = query.trim().toLowerCase()
  return shows.filter((show) => show.title.toLowerCase().includes(wanted))
}

function readSaved(): { [Key in keyof Place]?: unknown } | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '')
    return typeof value === 'object' ? value : null
  } catch {
    return null
  }
}
