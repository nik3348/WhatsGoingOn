import { useState } from 'react'

import type { TimingLine } from '../lib/api'
import { confirmTiming } from '../lib/api'
import { formatMmSs, parseMmSs, typedTime } from '../lib/timestamp'

/** Check a fetched file's timing against the viewer's video. */
export function TimingCheck({ timing }: { timing: TimingLine }) {
  const [heard, setHeard] = useState('')
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'failed'>(
    'idle',
  )
  const heardSec = parseMmSs(heard)

  async function save(value: number | null) {
    setState('saving')
    try {
      await confirmTiming(timing.chunk_id, value)
      setState('saved')
    } catch {
      setState('failed')
    }
  }

  if (state === 'saved') {
    return (
      <p className="note" role="status" data-testid="timing-saved">
        Thanks, the timing is set for this episode. New answers will go right up
        to your time.
      </p>
    )
  }

  return (
    <details
      className="timing"
      data-testid="timing-check"
      open={!timing.confirmed}
    >
      <summary>
        {timing.confirmed ? 'Timing off?' : 'Does the timing match your video?'}
      </summary>
      {!timing.confirmed && (
        <p>
          Until you check, answers leave out the last 30 seconds in case the
          subtitles run ahead.
        </p>
      )}
      <p>
        By my count, this starts at {formatMmSs(timing.start_sec)}:{' '}
        <q>{timing.text}</q>
      </p>
      {!timing.confirmed && (
        <button
          type="button"
          className="quiet"
          disabled={state === 'saving'}
          onClick={() => void save(null)}
        >
          Yes, that’s right
        </button>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (heardSec !== null) void save(heardSec)
        }}
      >
        <label>
          No, I heard it at{' '}
          <input
            data-testid="timing-input"
            inputMode="numeric"
            autoComplete="off"
            placeholder="mm:ss"
            value={heard}
            onChange={(event) => setHeard(typedTime(event.target.value))}
          />
        </label>
        <button
          type="submit"
          className="quiet"
          disabled={state === 'saving' || heardSec === null}
        >
          Fix timing
        </button>
      </form>
      {state === 'failed' && (
        <p role="alert" className="error-text">
          The timing could not be saved. Please try again.
        </p>
      )}
    </details>
  )
}
