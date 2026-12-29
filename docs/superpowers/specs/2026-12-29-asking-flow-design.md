# Asking Flow Design

Status: approved 2026-12-29 (in conversation); implemented 2026-12-29
(commits `0ba4717`..`b41c5fe`). Builds on
`2026-12-28-viewer-ui-design.md`; anything not mentioned here stays as it is.

## Why

The viewer asks from a phone, in a dim room, partway through an episode. The
first question is quick, but the second is not: the time sits above the answer
and the question box below it, past the sources and the timing check.
Changing episode or finding a new show is also fiddly.

## Goals

- Change the time and ask again without scrolling, however long the answer is.
- Move to the next episode in two taps.
- Show the answer before anything about the answer.

## Design

- **Ask bar:** fixed to the bottom of the screen. Holds the time, −1/+1/+5
  minute buttons, the three one-tap questions (kept after the first answer)
  and the question box. Only the content above it scrolls. Errors about the
  time or the question show in the bar, next to what caused them.
- **Place line:** show, season and episode on one line at the top, with a
  "Change" button.
- **Change panel:** a "Next episode" button, the viewer's shows, then seasons
  and episodes. One search box filters the viewer's shows as they type;
  submitting it also searches for new ones. With no shows yet, the page shows
  the search directly. TVmaze and OpenSubtitles credits stay here.
- **Next episode:** the next number in the season, else the first episode of
  the next season. Hidden after the last known episode.
- **Answer:** sources, the timing check and earlier questions each start
  folded to one line. Until the timing is confirmed, its line still says that
  the last 30 seconds are left out.
- **Look:** unchanged colours, type and dark-only theme. The model picker
  stays in the Settings fold.

## Constraints

- Choosing another episode, including through "Next episode", clears the time.
- The clock never runs by itself.
- Episodes are listed by number only, because titles can be spoilers.
- Web only: no API, prompt, retrieval or cutoff change.
- No new dependency. Keyboard and screen-reader use must keep working,
  including closing the panel with Escape and returning focus to "Change".
- With the phone keyboard open, the question box and the time stay visible.

## Approaches

1. **Fixed ask bar with a change panel (chosen).** Fixes the scrolling at its
   cause. Costs some screen height, so the bar must stay compact.
2. **Keep the page and move the question box above the answer.** Smallest
   change, but a long answer still scrolls the time and box out of reach.
3. **Chat layout.** Also puts the box at the bottom, but implies follow-up
   questions, which the app does not support. Rejected in the previous design
   for the same reason.

## Not included

Follow-up questions, saved history, a light theme, episode titles.
