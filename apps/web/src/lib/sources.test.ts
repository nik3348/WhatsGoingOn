import { describe, expect, it } from 'vitest'

import { groupSources } from './sources'

const CUTOFF = { show_slug: 'demo', season: 1, episode: 2, timestamp_sec: 100 }

function cite(episode: number, start: number, end: number, seen: number) {
  return {
    season: 1,
    episode,
    start_sec: start,
    end_sec: end,
    text: `line ${start}`,
    episode_seen_sec: seen,
  }
}

describe('groupSources', () => {
  it('groups by episode and places moments as percentages of what was seen', () => {
    const groups = groupSources(
      [cite(1, 10, 20, 40), cite(2, 0, 50, 100), cite(2, 90, 100, 100)],
      CUTOFF,
    )

    expect(groups).toHaveLength(2)
    expect(groups[0]).toMatchObject({ season: 1, episode: 1, isCurrent: false })
    expect(groups[0]?.moments).toMatchObject([{ left: 25, width: 25 }])
    expect(groups[1]).toMatchObject({ season: 1, episode: 2, isCurrent: true })
    expect(groups[1]?.moments).toMatchObject([
      { left: 0, width: 50 },
      { left: 90, width: 10 },
    ])
  })

  it('has no groups without citations', () => {
    expect(groupSources([], CUTOFF)).toEqual([])
  })

  it('does not divide by zero', () => {
    expect(groupSources([cite(2, 0, 0, 0)], CUTOFF)[0]?.moments).toMatchObject([
      { left: 0, width: 0 },
    ])
  })
})
