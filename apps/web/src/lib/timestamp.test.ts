import { describe, expect, it } from 'vitest'

import { formatMmSs, nudgeTime, parseMmSs, typedTime } from './timestamp'

describe('parseMmSs', () => {
  it.each([
    ['10:30', 630],
    ['0:05', 5],
    ['0:00', 0],
    [' 9:59 ', 599],
    ['90:00', 5400],
    ['10:5', 605],
    ['1:02:03', 3723],
    ['2:00:00', 7200],
  ])('parses %j to %i seconds', (input, expected) => {
    expect(parseMmSs(input)).toBe(expected)
  })

  it.each([
    '',
    '   ',
    'abc',
    '10',
    '10:',
    ':30',
    '10:75',
    '10:60',
    '1:60:00',
    '-1:30',
    '10:-5',
    '1:2:3:4',
    '10:30.5',
    '1.5:30',
  ])('rejects %j', (input) => {
    expect(parseMmSs(input)).toBeNull()
  })
})

describe('formatMmSs', () => {
  it.each([
    [0, '00:00'],
    [5, '00:05'],
    [599.9, '09:59'],
    [600, '10:00'],
    [630, '10:30'],
    [3600, '1:00:00'],
    [3723, '1:02:03'],
    [-3, '00:00'],
  ])('formats %s as %s', (seconds, expected) => {
    expect(formatMmSs(seconds)).toBe(expected)
  })

  it('round-trips whole-second values', () => {
    for (const seconds of [0, 5, 65, 630, 3723]) {
      expect(parseMmSs(formatMmSs(seconds))).toBe(seconds)
    }
  })
})

describe('typedTime', () => {
  it.each([
    ['', ''],
    ['1', '1'],
    ['10', '10'],
    ['107', '1:07'],
    ['1:075', '10:75'],
    ['2410', '24:10'],
    ['24:10', '24:10'],
    ['1:02:30', '1:02:30'],
    ['10230', '1:02:30'],
    ['12ab', '12'],
    ['12345678', '12:34:56'],
  ])('turns %j into %j', (input, expected) => {
    expect(typedTime(input)).toBe(expected)
  })
})

describe('nudgeTime', () => {
  it.each([
    ['', 60, '01:00'],
    ['1:07', 60, '02:07'],
    ['0:30', -60, '00:00'],
    ['59:30', 60, '1:00:30'],
    ['10:75', 60, null],
  ])('moves %j by %d to %j', (input, delta, expected) => {
    expect(nudgeTime(input, delta)).toBe(expected)
  })
})
