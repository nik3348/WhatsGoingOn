import { afterEach, describe, expect, it, vi } from 'vitest'

import { restorePlace, savePlace } from './place'

const SHOWS = [
  {
    slug: 'harbor',
    title: 'Harbor',
    seasons: [
      {
        number: 1,
        episodes: [
          { number: 1, ready: true },
          { number: 2, ready: true },
        ],
      },
      { number: 2, episodes: [{ number: 1, ready: true }] },
    ],
  },
]
const FIRST = { showSlug: 'harbor', season: 1, episode: 1, time: '' }

function stubStorage(initial: string | null) {
  let stored = initial
  vi.stubGlobal('localStorage', {
    getItem: () => stored,
    setItem: (_key: string, value: string) => {
      stored = value
    },
  })
}

describe('remembered place', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('restores what was saved', () => {
    stubStorage(null)
    const place = { showSlug: 'harbor', season: 1, episode: 2, time: '24:10' }
    savePlace(place)
    expect(restorePlace(SHOWS)).toEqual(place)
  })

  it.each([
    ['nothing saved', null],
    ['corrupt JSON', '{oops'],
    ['not an object', '7'],
    [
      'an unknown show',
      '{"showSlug":"x","season":1,"episode":1,"time":"9:00"}',
    ],
    [
      'an unknown episode',
      '{"showSlug":"harbor","season":2,"episode":2,"time":"9:00"}',
    ],
  ])('falls back to the first episode with no time for %s', (_name, stored) => {
    stubStorage(stored)
    expect(restorePlace(SHOWS)).toEqual(FIRST)
  })

  it('ignores a stored time that is not text', () => {
    stubStorage('{"showSlug":"harbor","season":1,"episode":2,"time":90}')
    expect(restorePlace(SHOWS)).toEqual({ ...FIRST, episode: 2 })
  })

  it('works when storage is blocked', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
    })
    savePlace(FIRST)
    expect(restorePlace(SHOWS)).toEqual(FIRST)
  })

  it('has no place without shows', () => {
    stubStorage(null)
    expect(restorePlace([])).toBeNull()
  })
})
