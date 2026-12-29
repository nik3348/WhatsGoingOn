import { describe, expect, it } from 'vitest'

import { keyboardInset } from './keyboard'

describe('keyboardInset', () => {
  it.each([
    ['no keyboard', 800, { height: 800, offsetTop: 0, scale: 1 }, 0],
    ['keyboard open', 800, { height: 500, offsetTop: 0, scale: 1 }, 300],
    ['page shifted up', 800, { height: 500, offsetTop: 100, scale: 1 }, 200],
    ['never negative', 800, { height: 820, offsetTop: 0, scale: 1 }, 0],
    [
      'pinch zoom is not a keyboard',
      800,
      { height: 400, offsetTop: 0, scale: 2 },
      0,
    ],
  ])('%s', (_name, layoutHeight, viewport, expected) => {
    expect(keyboardInset(layoutHeight, viewport)).toBe(expected)
  })
})
