# Asking Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the viewer change the time, change the episode and ask again without scrolling past the last answer.

**Architecture:** Web only. The home route keeps the state and requests. The time and question controls move to an `AskBar` that sticks to the bottom of the screen. The selects and the show search move to a `ChangePlace` picker, shown in a native `<dialog>`, or directly on the page when there is no place yet.

**Tech Stack:** React 19, TanStack Start, plain CSS, Vitest (node environment, `src/**/*.test.ts` only), Playwright.

**Spec:** `docs/superpowers/specs/2026-12-29-asking-flow-design.md`

## Global Constraints

- Choosing another episode, including through "Next episode", clears the time.
- The clock never runs by itself.
- Episodes are listed by number only, because titles can be spoilers.
- No API, prompt, retrieval or cutoff change. No new dependency.
- Colours, type and the dark-only theme stay as they are. Reuse the CSS variables and the `.quiet`, `.primary`, `.link` and `.note` classes.
- Touch targets stay at least 2.75rem high.
- Keep existing `data-testid` values unless a task renames them.
- Work on a branch, not on `main`.

Commands run from the repo root. Browser tests need `docker compose up -d db` and migrations applied; set `WEB_PORT=3001` if port 3000 is taken.

## Review Focus

1. The iPhone keyboard covers a bar stuck to the bottom: the bar must sit above it (Task 4, `keyboardInset`, plus a check on a real phone).
2. Opening the panel, looking at another show and closing it: place and time must not change (Task 3).
3. Picking the episode already being watched: the time must stay (Task 3).
4. A long show title on a 320px screen: it must be cut short, with no sideways scrolling (Task 4).
5. Missing episode numbers or a season without episodes: "Next episode" must go to the next listed episode (Task 1).

---

### Task 1: Place helpers

**Files:**
- Modify: `apps/web/src/lib/place.ts`
- Test: `apps/web/src/lib/place.test.ts`

**Interfaces:**
- Consumes: `ShowSummary` from `lib/api`, `Place`.
- Produces:
  - `nextEpisode(show: ShowSummary, place: Place): { season: number; episode: number } | null`
  - `matchingShows(shows: Array<ShowSummary>, query: string): Array<ShowSummary>`

- [ ] **Step 1: Write the failing tests**

```ts
const listed = (...numbers: Array<number>) =>
  numbers.map((number) => ({ number, ready: true }))
const GAPS = {
  slug: 'gaps',
  title: 'The Gaps',
  seasons: [
    { number: 1, episodes: listed(1, 3) },
    { number: 2, episodes: [] },
    { number: 3, episodes: listed(1) },
  ],
}

describe('nextEpisode', () => {
  it.each([
    ['skips a missing number', 1, 1, { season: 1, episode: 3 }],
    ['skips an empty season', 1, 3, { season: 3, episode: 1 }],
    ['has nothing after the last', 3, 1, null],
    ['has nothing after an unknown episode', 9, 9, null],
  ])('%s', (_name, season, episode, expected) => {
    const place = { showSlug: 'gaps', season, episode, time: '9:00' }
    expect(nextEpisode(GAPS, place)).toEqual(expected)
  })
})

describe('matchingShows', () => {
  const shows = [...SHOWS, GAPS]
  it.each([
    ['  gAp ', ['gaps']],
    ['', ['harbor', 'gaps']],
    ['zzz', []],
  ])('filters titles by %j', (query, slugs) => {
    expect(matchingShows(shows, query).map((show) => show.slug)).toEqual(slugs)
  })
})
```

- [ ] **Step 2: Run them.** `pnpm --filter web test src/lib/place.test.ts`. Expected: FAIL, the functions are not exported.
- [ ] **Step 3: Implement both.** `nextEpisode` flattens the seasons in listed order, finds the current pair and returns the one after it. `matchingShows` is a trimmed, case-insensitive substring match on the title.
- [ ] **Step 4: Run them again.** Expected: PASS.
- [ ] **Step 5: Commit.** `web: add next-episode and show-filter helpers`

---

### Task 2: Fold everything that is not the answer

**Files:**
- Modify: `apps/web/src/components/AnswerCard.tsx`, `apps/web/src/components/TimingCheck.tsx`, `apps/web/src/routes/index.tsx` (earlier questions), `apps/web/src/styles.css`
- Test: `apps/web/e2e/smoke.spec.ts`

**Interfaces:**
- Produces: `data-testid="earlier"` on the fold around all earlier questions.

- [ ] **Step 1: Change the browser tests first**
  - First test, before the existing source checks:

```ts
await expect(citations).not.toHaveAttribute('open')
await citations.getByText('Where this comes from (1 moment)').click()
await expect(citations.getByText('09:00 to 10:00')).toBeVisible()
```

  - One-tap test, before the existing `earlier-question` check:

```ts
const earlier = page.getByTestId('earlier')
await expect(earlier).not.toHaveAttribute('open')
await earlier.getByText('Earlier questions (1)').click()
```

  - Timing test, before using `timing-input`:

```ts
const timing = page.getByTestId('timing-check')
await expect(timing).not.toHaveAttribute('open')
await timing
  .getByText('Check subtitle timing. Until then, the last 30 seconds are left out.')
  .click()
```

- [ ] **Step 2: Run them.** `pnpm --filter web test:e2e`. Expected: those three tests FAIL.
- [ ] **Step 3: Implement**
  - Sources: never open at first; delete `OPEN_EPISODES_LIMIT`. Summary is `Where this comes from (N moments)`, or `(1 moment)`, counted over all episodes. The inner "What was said" fold keeps its current rule.
  - Timing: never open at first. The unconfirmed summary is the exact text in Step 1; delete the paragraph inside that repeats it. The confirmed summary stays "Timing off?".
  - Earlier questions: one outer `<details>` with the summary `Earlier questions (N)`, holding the existing per-question folds.
- [ ] **Step 4: Run them again.** Expected: PASS.
- [ ] **Step 5: Commit.** `web: fold sources, timing and earlier questions under the answer`

---

### Task 3: Change panel

**Files:**
- Create: `apps/web/src/components/ChangePlace.tsx`
- Delete: `apps/web/src/components/FindShow.tsx` (its search, add and error handling move over)
- Modify: `apps/web/src/routes/index.tsx`, `apps/web/src/styles.css`
- Test: `apps/web/e2e/smoke.spec.ts`

**Interfaces:**
- Consumes: `nextEpisode`, `matchingShows`.
- Produces:
  - `PlacePicker({ shows, place, onPick, onAdded })`: `place: Place | null`, `onPick: (show: ShowSummary, season: number, episode: number) => void`, `onAdded: (show: ShowSummary) => void`
  - `ChangePanel`: the same props with a non-null `place`, plus `onClose: () => void`; wraps the picker in a `<dialog>`
  - Test ids: `place-line`, `change-place`, `change-panel`, `next-episode`, `season-select`, `find-input`. Removed: `show-select`, `episode-select`, `find-show`.

- [ ] **Step 1: Change the browser tests first.** Replace `openReady` and every use of the removed test ids with this helper. Assert the place through `place-line`, for example `toContainText('S1 E2')`.

```ts
async function pick(page: Page, show: string, episode: number) {
  await page.getByTestId('change-place').click()
  const panel = page.getByTestId('change-panel')
  await panel.getByRole('button', { name: show, exact: true }).click()
  await panel
    .getByRole('button', { name: `Episode ${episode}`, exact: true })
    .click()
  await expect(panel).toHaveCount(0)
}

async function openReady(page: Page) {
  await page.goto('/')
  await pick(page, 'E2E Demo Show', 1)
}
```

  In the find-a-show test, open the panel, search, click the result, then click `Episode 2`. Add these two tests:

```ts
test('next episode clears the time and stops at the last one', async ({ page }) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('change-place').click()
  await page.getByTestId('next-episode').click()
  await expect(page.getByTestId('place-line')).toContainText('S1 E2')
  await expect(page.getByTestId('timestamp-input')).toHaveValue('')
  await page.getByTestId('change-place').click()
  await expect(page.getByTestId('change-panel')).toBeVisible()
  await expect(page.getByTestId('next-episode')).toHaveCount(0)
})

test('looking around in the panel keeps the place and time', async ({ page }) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('change-place').click()
  await page.getByTestId('find-input').fill('zzz')
  await expect(
    page.getByRole('button', { name: 'E2E Demo Show', exact: true }),
  ).toHaveCount(0)
  await page.keyboard.press('Escape')
  // The search field may use the first Escape to clear itself.
  if (await page.getByTestId('change-panel').count())
    await page.keyboard.press('Escape')
  await expect(page.getByTestId('change-panel')).toHaveCount(0)
  await expect(page.getByTestId('change-place')).toBeFocused()
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:00')

  await pick(page, 'E2E Demo Show', 1)
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:00')
})
```

- [ ] **Step 2: Run them.** Expected: FAIL, `change-place` does not exist.
- [ ] **Step 3: Build `PlacePicker`,** top to bottom:
  1. "Next episode" button when `place` is set and `nextEpisode` finds one; it calls `onPick`.
  2. Search form. Typing filters the viewer's shows with `matchingShows` and clears old online results. Submitting calls `searchShows`; results appear under the heading "More shows". Keep `FindShow`'s error texts, busy state and "No show by that name was found."
  3. The viewer's shows as buttons, the browsed one marked with `aria-pressed`. Choosing one only changes which show is being browsed (local state, starting from `place`).
  4. For the browsed show: a season `<select>`, then a grid of episode buttons showing the number, labelled `Episode N`, the current one marked with `aria-current="true"`. Only these and "Next episode" call `onPick`.
  5. The TVmaze and OpenSubtitles credits.

  Adding a found show calls `onAdded`, clears the search and browses that show; the viewer then picks the episode.
- [ ] **Step 4: Build `ChangePanel`.** Render it only while open, so browsing starts fresh each time. Call `showModal()` in an effect, guarded by `!dialog.open`, with no closing cleanup: closing there would fire `onClose` in Strict Mode. Picking calls `onPick`, then `dialog.close()`; the parent removes the panel in `onClose`, which lets the browser return focus to "Change". Include a "Close" button and label the dialog "Change what you’re watching".
- [ ] **Step 5: Wire up the home route.** Show the place line `{title} · S1 E2` with the "Change" button; the time and nudges stay under it until Task 4. When `place` is null, show `PlacePicker` directly on the page. `goTo` does nothing when the show, season and episode are all unchanged. `handleAdded` only updates the show list and no longer calls `goTo`.
- [ ] **Step 6: Run** the browser tests, then `pnpm --filter web lint` and `typecheck`. Expected: all PASS.
- [ ] **Step 7: Commit.** `web: choose show and episode in one panel`

---

### Task 4: Ask bar

**Files:**
- Create: `apps/web/src/components/AskBar.tsx`, `apps/web/src/lib/keyboard.ts`, `apps/web/src/lib/keyboard.test.ts`
- Modify: `apps/web/src/routes/index.tsx`, `apps/web/src/routes/__root.tsx`, `apps/web/src/styles.css`
- Test: `apps/web/e2e/smoke.spec.ts`

**Interfaces:**
- Produces:
  - `keyboardInset(layoutHeight: number, viewport: { height: number; offsetTop: number; scale: number }): number`
  - `AskBar({ time, onTimeChange, question, onQuestionChange, pending, onAsk, error, showSignIn })`: strings and `(value: string) => void` handlers, `pending: boolean`, `error: string | null`, `showSignIn: boolean`; test id `ask-bar`

- [ ] **Step 1: Write the failing unit test**

```ts
it.each([
  ['no keyboard', 800, { height: 800, offsetTop: 0, scale: 1 }, 0],
  ['keyboard open', 800, { height: 500, offsetTop: 0, scale: 1 }, 300],
  ['page shifted up', 800, { height: 500, offsetTop: 100, scale: 1 }, 200],
  ['never negative', 800, { height: 820, offsetTop: 0, scale: 1 }, 0],
  ['pinch zoom is not a keyboard', 800, { height: 400, offsetTop: 0, scale: 2 }, 0],
])('%s', (_name, layoutHeight, viewport, expected) => {
  expect(keyboardInset(layoutHeight, viewport)).toBe(expected)
})
```

- [ ] **Step 2: Write the failing browser test, and rename the one-tap button** in the existing test to `What’s going on?`. Its answer heading and earlier entry still read "What is going on here?".

```ts
test('time and question stay on a small screen', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 })
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByRole('button', { name: 'Who are they?' }).click()
  await expect(page.getByTestId('answer-text')).toBeVisible()
  await page.getByTestId('citations').locator('summary').first().click()

  for (const top of [0, 100_000]) {
    await page.evaluate((y) => window.scrollTo(0, y), top)
    for (const id of ['timestamp-input', 'question-input', 'ask-submit'])
      await expect(page.getByTestId(id)).toBeInViewport({ ratio: 1 })
  }
  await expect(page.getByRole('button', { name: 'Catch up' })).toBeEnabled()

  await page.getByTestId('place-line').evaluate((line) => {
    const title = line.querySelector('.place-title')
    if (title) title.textContent = 'A Very Long Show Title '.repeat(6)
  })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320)
  await expect(page.getByTestId('change-place')).toBeInViewport({ ratio: 1 })
})
```

- [ ] **Step 3: Run both.** Expected: FAIL.
- [ ] **Step 4: Implement `keyboardInset`:** layout height minus viewport height minus `offsetTop`, at least 0, and 0 when `scale` is above 1.01.
- [ ] **Step 5: Build `AskBar`,** moving the existing controls out of the home route. Order: time with nudges; time error; one-tap questions; question box with Ask; request error; sign-in link. The time input stays outside the form, so Enter there does not ask. The bar owns the "left the time field" state. The one-tap questions always show, are disabled as now, and send the current wording:

| Label | Question sent |
|---|---|
| What’s going on? | What is going on here? |
| Who are they? | Who are these people? |
| Catch up | Catch me up on the story so far |

- [ ] **Step 6: Lay it out**
  - `main` is a column at least `100dvh` high. The bar is its last child, after Settings, with `margin-top: auto`, `position: sticky` and `bottom: var(--keyboard, 0px)`, on the `--deep` background. `main` has no bottom padding.
  - The bar listens to `visualViewport` `resize` and `scroll`, sets `--keyboard` on the root element from `keyboardInset(window.innerHeight, visualViewport)`, and removes both listeners and the property on unmount.
  - Add `interactive-widget=resizes-content` to the viewport meta tag, so Android resizes the page itself.
  - The question box starts at one row, grows to about five with `field-sizing: content`, then scrolls.
  - One-tap questions sit in one row that scrolls sideways inside itself. Hide the row when the screen is under 22rem high, so an open keyboard leaves room for the answer.
  - Give `html` a `scroll-padding-bottom` of about the bar's height, so focused items are not hidden behind it.
  - `.place-title` is cut with an ellipsis; "S1 E2" and "Change" never shrink.
  - Delete CSS that nothing uses any more (`.sentence`, `.place-compact`, `.find`).
- [ ] **Step 7: Run everything.** `pnpm --filter web lint`, `typecheck`, `test`, `test:e2e`, `build`. Expected: all PASS.
- [ ] **Step 8: Commit.** `web: keep the time and question at the bottom of the screen`

---

### Task 5: Documentation and phone check

**Files:**
- Modify: `AGENTS.md` (the `apps/web` line: place line, change panel, ask bar), `docs/Codemap.md` (web section: `ChangePlace`, `AskBar`, `keyboard`, no `FindShow`), `docs/superpowers/README.md` and the spec's Status line (implemented, date, commits)

- [ ] **Step 1: Update the four files.** Keep the rule in `AGENTS.md` that changing episode must clear the time.
- [ ] **Step 2: Check for leftovers.** `git grep -n "FindShow\|place sentence" -- AGENTS.md docs/Codemap.md apps/web` prints nothing.
- [ ] **Step 3: Ask the owner to check on their phone:** with the keyboard open, the time and question box are both visible; closing the keyboard puts the bar back; VoiceOver or TalkBack reads the panel's name. Playwright cannot open a phone keyboard, so report this as unchecked until they answer.
- [ ] **Step 4: Commit.** `docs: mark asking flow implemented`
