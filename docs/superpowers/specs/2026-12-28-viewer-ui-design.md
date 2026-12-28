# Viewer UI Design

Status: approved 2026-12-28 from a mockup; implemented 2026-12-28
(commits `c8a2d61`..`d698757`).

## Why

People ask from a phone, in a dim room, partway through an episode. The page
was a stacked form that made them set their place again for every question.

## Design

- **Place:** one sentence, "I'm watching [show], season [1], episode [2], at
  [01:07]", plus −1/+1/+5 minute buttons. Remembered on the device. Choosing
  another episode clears the time: keeping it could reveal that episode.
- **Time entry:** digits only, colon added while typing ("107" → "1:07"),
  because phone number pads have no colon.
- **Asking:** Enter asks, Shift+Enter adds a line. Three one-tap questions
  show until the first answer.
- **Answer:** newest at the top, the form under it, earlier questions folded
  below until reload.
- **Sources:** one strip per cited episode with the cited moments marked. The
  current episode's strip ends in a hatched "Not seen yet" part. Cited lines
  are listed below, folded when there are more than two.
- **Formatting:** the prompt allows bullets and bold names; the page renders
  those two and treats everything else as text. Sources from more than two
  episodes start folded.
- **API:** each citation gains `text` and `episode_seen_sec` (how far into
  that episode the viewer has seen, for scale). Both come from chunks that
  already passed the cutoff.
- **Technical parts:** the model picker sits in a Settings fold. The API status
  line is gone; a failed show list reports the problem.
- **Look:** dark only. Night blue `#22304a`, lift `#30415f`, deep `#192439`,
  ink `#f1f4f9`, soft `#b9c5d8`, subtitle yellow `#ffdf5a` for the place and
  the main action. Atkinson Hyperlegible, self-hosted.

## Approaches

A chat layout was rejected because questions are answered independently, and a
running clock because a paused TV would let it run ahead and spoil something.

## Not included

Follow-up questions, a light theme, saved history, episode lengths.
