import type { Citation, Cutoff } from './api'

export interface Moment {
  citation: Citation
  /** Position in the seen part of the episode, in percent. */
  left: number
  width: number
}

export interface EpisodeSources {
  season: number
  episode: number
  /** The episode being watched: the rest of it has not been seen. */
  isCurrent: boolean
  moments: Array<Moment>
}

/** Group citations by episode, keeping the server's story order. */
export function groupSources(
  citations: Array<Citation>,
  cutoff: Cutoff,
): Array<EpisodeSources> {
  const groups: Array<EpisodeSources> = []
  for (const citation of citations) {
    const { season, episode } = citation
    let group = groups.find(
      (item) => item.season === season && item.episode === episode,
    )
    if (!group) {
      const isCurrent = season === cutoff.season && episode === cutoff.episode
      group = { season, episode, isCurrent, moments: [] }
      groups.push(group)
    }
    const percent = 100 / Math.max(citation.episode_seen_sec, 1)
    group.moments.push({
      citation,
      left: citation.start_sec * percent,
      width: (citation.end_sec - citation.start_sec) * percent,
    })
  }
  return groups
}
