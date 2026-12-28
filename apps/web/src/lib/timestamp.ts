/**
 * Client-side mm:ss <-> seconds conversion.
 *
 * Mirrors the server's `format_timestamp` (floor to whole seconds, `h:mm:ss`
 * past an hour) so cutoff/citation ranges render exactly as the API labels
 * them. Parsing accepts `m:ss` (minutes may exceed 59 for long episodes)
 * and `h:mm:ss`; the seconds field — and minutes in the h:mm:ss form — must
 * be under 60. Returns null for anything else.
 */
export function parseMmSs(input: string): number | null {
  const trimmed = input.trim()
  if (trimmed === '') return null

  const parts = trimmed.split(':')
  if (parts.length !== 2 && parts.length !== 3) return null
  if (parts.some((part) => !/^\d+$/.test(part))) return null

  const values = parts.map((part) => Number.parseInt(part, 10))
  const seconds = values.at(-1) ?? 0
  if (seconds > 59) return null

  if (values.length === 2) {
    const minutes = values.at(0) ?? 0
    return minutes * 60 + seconds
  }

  const hours = values.at(0) ?? 0
  const minutes = values.at(1) ?? 0
  if (minutes > 59) return null
  return hours * 3600 + minutes * 60 + seconds
}

/** Format seconds as `mm:ss` (or `h:mm:ss`), flooring like the server. */
export function formatMmSs(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  const mm = String(minutes).padStart(2, '0')
  const ss = String(secs).padStart(2, '0')
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`
}

/**
 * Format a time while it is typed, from its digits alone: phone number pads
 * have no colon key. "107" becomes "1:07" and "10230" becomes "1:02:30".
 */
export function typedTime(input: string): string {
  const digits = input.replace(/\D/g, '').slice(0, 6)
  if (digits.length < 3) return digits
  const seconds = digits.slice(-2)
  if (digits.length < 5) return `${digits.slice(0, -2)}:${seconds}`
  return `${digits.slice(0, -4)}:${digits.slice(-4, -2)}:${seconds}`
}

/** Move a time by some seconds; empty counts as 0:00, invalid gives null. */
export function nudgeTime(input: string, deltaSec: number): string | null {
  const current = input.trim() === '' ? 0 : parseMmSs(input)
  return current === null ? null : formatMmSs(current + deltaSec)
}
