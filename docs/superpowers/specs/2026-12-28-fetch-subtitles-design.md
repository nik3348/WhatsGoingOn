# Fetch subtitles for any show

**Status:** approved 2026-12-28 (approach and design agreed in conversation);
implemented 2026-12-28, commit `ec3bea5`.

## Why

The viewer picks any show, says where they are, and asks. They never upload
or handle a subtitle file. For now there is one viewer: the owner, on their
own server and their own free OpenSubtitles account.

## Approaches

- **Current episode first, then earlier ones (picked).** Fastest first
  answer; early answers may lack backstory and say so.
- Everything before answering. Full backstory, but slow, and a free account's
  20 downloads a day blocks it for any show past its second season.
- Current episode only. Never knows earlier episodes.

An agent was rejected: each step is a known lookup, and a wrong guess about a
file breaks the spoiler cutoff.

## Behaviour

1. **Find a show.** TVmaze search returns title and year only (no summaries or
   pictures: they spoil). Shows without an IMDb id are left out, because
   subtitles are looked up by it. Picking one stores its aired, numbered
   episodes with no titles. Picking it again refreshes the list.
2. **Ask.** If the episode has no subtitles yet, `/ask` fetches them, then
   answers. No file: say so. Limit reached: say so.
3. **Catch up.** After the answer, earlier episodes are fetched newest first,
   never later ones. This stops with 3 downloads left, so tomorrow's episode
   still works today. The next question resumes it. Answers state how many
   earlier episodes are unread, and the model is told dialogue is missing.
4. **Choose a file.** English, one file, right season and episode, not
   machine- or AI-translated, not foreign-parts-only. Files for the hard of
   hearing first (they name speakers), then most downloaded. The last line
   must fall between 50% and 150% of the listed running time. Three tries.
5. **Timing.** A file may be cut differently from the viewer's video. Until
   the viewer confirms an episode's timing, its cutoff is 30 seconds earlier.
   The page quotes the last line it counted; the viewer confirms it, or types
   when they heard it, which moves the episode's chunks. Cues keep the file's
   own times.

## Constraints

- Spoiler invariant unchanged: `chunk.end_sec <= timestamp_sec` in SQL. The
  margin only lowers `timestamp_sec`. Moving chunks down clamps at zero, which
  can only delay a line, never reveal it early.
- OpenSubtitles terms: no serving stored files to other users, no pre-filling,
  credit shown where shows are picked. So this is **single-viewer only**:
  opening the app to others needs separate copies per person first.
- TVmaze data is CC BY-SA: credit shown.
- No test calls a real provider.

## Known limits

- A constant shift is corrected; a different playback speed (25 against
  23.976 fps) or advert breaks are not.
- English subtitles only.
- Catch-up runs in the API process and stops if it restarts.
