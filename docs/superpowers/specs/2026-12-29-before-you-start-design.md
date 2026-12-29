# "What do I need to know?" before an episode

**Status:** approved 2026-12-29 (behaviour agreed in conversation; the two
points marked *changed* are for the owner to confirm with the plan).

## Why

Sitting down to a new episode, the viewer wants to know what they need from
everything before it, without rewatching and without a recap that spoils.

## Behaviour

1. **Button.** While the time is empty or 0:00, "What do I need to know?"
   replaces the three one-tap questions. It needs no time. It is not shown on
   a show's first listed episode, where nothing comes before.
2. **Answer.** Who matters and how they stand with each other, where things
   were left, and what is still open. Typing the question at 0:00 works the
   same way.
3. **Spoilers.** Only earlier episodes are used. The answer never says or
   hints which points will matter in the new episode.
4. **New episode without subtitles.** At 0:00 nothing in it has been said, so
   its subtitles are neither needed nor fetched. If the episode just before it
   is unread, that one is fetched first, so even a newly added show gets
   "where things were left".
5. **Long shows.** One answer holds about 400,000 characters of dialogue,
   which is around 18 episodes of Emily in Paris. Older episodes are sent as
   short summaries, each made once and kept.
6. **Gaps.** The existing note gives the number of earlier episodes not used,
   now including those too old to send whole and not yet summarised.

*Changed:* summaries are per episode, not per season. A season summary cannot
be used by someone partway through that season, and it goes out of date as
episodes arrive. The amount of text read to make them is the same.

*Changed:* summaries help every question on a long show, not only this one,
because they are added wherever old dialogue is left out.

## Approaches

- **Summaries per episode, prepared after an answer (picked).** The button
  stays quick. The first question on a long show may come before they exist,
  and says so.
- Summaries made while the viewer waits: complete the first time, but dozens
  of model calls at several seconds each.
- A larger limit instead of summaries: no new parts, but every question on a
  long show costs more, and the longest shows still would not fit.

## Constraints

- A summary is written from one episode's own dialogue and is used only when
  that whole episode is earlier than the viewer's: same show, and
  `(season, episode) < (now.season, now.episode)`, filtered in SQL.
- Summaries are made only for shows over the limit, and only for episodes
  before the viewer's.
- No test calls a paid provider.

## Not in this step

Films. They come next, with their own design: a film search, and a way to put
a series in order.

## Known limits

- Points taken from a summary have no quoted lines under "Where this comes
  from".
- Summaries use the server's default answer model, whichever one the viewer
  picks for answers. They do not count towards the daily question limits.
- A model may know a famous show already. The prompt forbids using that, but
  nothing can prove it did not.
