import type { AskResponse } from '../lib/api'
import type { Span } from '../lib/answer-text'
import { parseAnswer } from '../lib/answer-text'
import type { EpisodeSources } from '../lib/sources'
import { groupSources } from '../lib/sources'
import { formatMmSs } from '../lib/timestamp'

/** More cited moments than this start folded. */
const OPEN_LINES_LIMIT = 2
/** Sources from more episodes than this start folded. */
const OPEN_EPISODES_LIMIT = 2

export function AnswerBody({ response }: { response: AskResponse }) {
  const sources = groupSources(response.citations, response.cutoff)
  return (
    <>
      <div className="answer-text" data-testid="answer-text">
        {parseAnswer(response.answer).map((block, index) =>
          block.type === 'paragraph' ? (
            <p key={index}>
              <Spans spans={block.spans} />
            </p>
          ) : (
            <ul key={index}>
              {block.items.map((spans, item) => (
                <li key={item}>
                  <Spans spans={spans} />
                </li>
              ))}
            </ul>
          ),
        )}
      </div>
      {sources.length > 0 && (
        <details
          className="sources"
          data-testid="citations"
          open={sources.length <= OPEN_EPISODES_LIMIT}
        >
          <summary>Where this comes from</summary>
          {sources.map((source) => (
            <Sources
              key={`${source.season}-${source.episode}`}
              source={source}
            />
          ))}
        </details>
      )}
    </>
  )
}

function Spans({ spans }: { spans: Array<Span> }) {
  return spans.map((span, index) =>
    span.bold ? <strong key={index}>{span.text}</strong> : span.text,
  )
}

function Sources({ source }: { source: EpisodeSources }) {
  const count = source.moments.length
  return (
    <section>
      <h3>
        Season {source.season}, episode {source.episode}
      </h3>
      <div className="strip" aria-hidden="true">
        <div className="strip-seen">
          {source.moments.map((moment) => (
            <span
              key={moment.citation.start_sec}
              className="strip-moment"
              style={{ left: `${moment.left}%`, width: `${moment.width}%` }}
            />
          ))}
        </div>
        {source.isCurrent && <div className="strip-unseen" />}
      </div>
      <div className="strip-labels" aria-hidden="true">
        <span>Start</span>
        <span>{source.isCurrent ? 'Not seen yet' : 'End'}</span>
      </div>
      <details open={count <= OPEN_LINES_LIMIT}>
        <summary>
          {count === 1 ? 'What was said' : `What was said, ${count} moments`}
        </summary>
        <ul className="lines">
          {source.moments.map(({ citation }) => (
            <li key={citation.start_sec}>
              <span className="time">
                {formatMmSs(citation.start_sec)} to{' '}
                {formatMmSs(citation.end_sec)}
              </span>
              <q>{citation.text}</q>
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}
