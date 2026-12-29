import { useEffect, useState } from 'react'

import { GOOGLE_LOGIN_URL } from '../lib/api'
import { keyboardInset } from '../lib/keyboard'
import { formatMmSs, nudgeTime, parseMmSs, typedTime } from '../lib/timestamp'

const MAX_QUESTION_LENGTH = 500
const NUDGES = [
  { label: '\u22121', deltaSec: -60 },
  { label: '+1', deltaSec: 60 },
  { label: '+5', deltaSec: 300 },
]
const STARTERS = [
  { label: 'What’s going on?', question: 'What is going on here?' },
  { label: 'Who are they?', question: 'Who are these people?' },
  { label: 'Catch up', question: 'Catch me up on the story so far' },
]

/** The time and the question, always at the bottom of the screen. */
export function AskBar({
  time,
  onTimeChange,
  question,
  onQuestionChange,
  pending,
  onAsk,
  canRecap,
  onRecap,
  error,
  showSignIn,
}: {
  time: string
  onTimeChange: (value: string) => void
  question: string
  onQuestionChange: (value: string) => void
  pending: boolean
  onAsk: (question: string) => void
  /** Whether anything comes before this episode. */
  canRecap: boolean
  onRecap: () => void
  error: string | null
  showSignIn: boolean
}) {
  const [timeLeft, setTimeLeft] = useState(false)
  useKeyboardInset()

  const timeSec = parseMmSs(time)
  // While "10" is still being typed it is unfinished, not wrong.
  const timeError =
    time !== '' && timeSec === null && (time.includes(':') || timeLeft)
      ? 'Enter the time as minutes and seconds, for example 10:30.'
      : null
  const ready = timeSec !== null && !pending

  return (
    <section aria-label="Ask" className="ask-bar" data-testid="ask-bar">
      <div className="time-row">
        <input
          aria-label="Time in the episode"
          data-testid="timestamp-input"
          type="text"
          inputMode="numeric"
          autoComplete="off"
          placeholder="mm:ss"
          value={time}
          onChange={(event) => {
            setTimeLeft(false)
            onTimeChange(typedTime(event.target.value))
          }}
          onBlur={() => setTimeLeft(true)}
          aria-invalid={timeError !== null}
          aria-describedby={timeError ? 'time-error' : undefined}
        />
        {NUDGES.map(({ label, deltaSec }) => {
          const moved = nudgeTime(time, deltaSec)
          return (
            <button
              key={label}
              type="button"
              className="quiet"
              aria-label={`${label} min`}
              disabled={moved === null}
              onClick={() => moved !== null && onTimeChange(moved)}
            >
              {label}
              <span className="unit"> min</span>
            </button>
          )
        })}
      </div>
      {timeError && (
        <p id="time-error" data-testid="timestamp-error" className="error-text">
          {timeError}
        </p>
      )}
      <div className="starters" role="group" aria-label="One-tap questions">
        {canRecap && (time === '' || timeSec === 0) ? (
          <button
            type="button"
            className="quiet"
            // Truly disabling the tapped button would drop keyboard focus.
            aria-disabled={pending}
            onClick={() => !pending && onRecap()}
          >
            What do I need to know?
          </button>
        ) : (
          STARTERS.map((starter) => (
            <button
              key={starter.label}
              type="button"
              className="quiet"
              disabled={timeSec === null}
              aria-disabled={pending}
              onClick={() => !pending && onAsk(starter.question)}
            >
              {starter.label}
            </button>
          ))
        )}
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          onAsk(question)
        }}
      >
        <textarea
          aria-label="Your question"
          data-testid="question-input"
          rows={1}
          maxLength={MAX_QUESTION_LENGTH}
          value={question}
          enterKeyHint="send"
          onChange={(event) => onQuestionChange(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === 'Enter' &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault()
              onAsk(question)
            }
          }}
          placeholder={
            timeSec === null
              ? 'Set the time first'
              : `Ask up to ${formatMmSs(timeSec)}`
          }
        />
        <button
          type="submit"
          className="primary"
          data-testid="ask-submit"
          disabled={!ready || question.trim() === ''}
        >
          {pending ? 'Asking…' : 'Ask'}
        </button>
      </form>
      {error !== null && (
        <p data-testid="form-error" role="alert" className="error-text">
          {error}
        </p>
      )}
      {showSignIn && (
        <p>
          <a data-testid="sign-in-link-limit" href={GOOGLE_LOGIN_URL}>
            Sign in with Google
          </a>{' '}
          for more questions.
        </p>
      )}
    </section>
  )
}

/** Smaller differences are browser bars sliding, not a keyboard. */
const MIN_KEYBOARD_PX = 100

/** Lift the bar above an iPhone keyboard, and mark the page while it is open. */
function useKeyboardInset() {
  useEffect(() => {
    const viewport = window.visualViewport
    if (!viewport) return
    const root = document.documentElement
    const update = () => {
      const inset = keyboardInset(window.innerHeight, viewport)
      root.style.setProperty('--keyboard', `${inset}px`)
      root.toggleAttribute('data-keyboard', inset >= MIN_KEYBOARD_PX)
    }
    update()
    viewport.addEventListener('resize', update)
    viewport.addEventListener('scroll', update)
    return () => {
      viewport.removeEventListener('resize', update)
      viewport.removeEventListener('scroll', update)
      root.style.removeProperty('--keyboard')
      root.removeAttribute('data-keyboard')
    }
  }, [])
}
