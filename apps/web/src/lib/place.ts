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

function readSaved(): { [Key in keyof Place]?: unknown } | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '')
    return typeof value === 'object' ? value : null
  } catch {
    return null
  }
}
