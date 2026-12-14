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
