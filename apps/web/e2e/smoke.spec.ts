import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const QUESTION = 'Who is standing at the door?'

/** Choose a show and episode in the change panel. */
async function pick(page: Page, show: string, episode: number) {
  await page.getByTestId('change-place').click()
  const panel = page.getByTestId('change-panel')
  await panel.getByRole('button', { name: show, exact: true }).click()
  await panel
    .getByRole('button', { name: `Episode ${episode}`, exact: true })
    .click()
  await expect(panel).toHaveCount(0)
}

/** Open the page and pick the seeded show. */
async function openReady(page: Page) {
  await page.goto('/')
  await pick(page, 'E2E Demo Show', 1)
}

test('an answer shows its place and the lines it came from', async ({
  page,
}) => {
  await openReady(page)
  await expect(page.getByTestId('place-line')).toContainText('S1 E1')

  // Digits only, as on a phone number pad.
  await page.getByTestId('timestamp-input').pressSequentially('1000')
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:00')
  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()

  await expect(page.getByTestId('answer-text')).toContainText('Fake answer')
  const place = page.getByTestId('cutoff-line')
  await expect(place).toContainText('10:00 in E2E Demo Show')
  await expect(place).toContainText('season 1, episode 1')
  const citations = page.getByTestId('citations')
  await expect(citations).not.toHaveAttribute('open')
  await citations.getByText('Where this comes from (1 moment)').click()
  await expect(citations.getByText('09:00 to 10:00')).toBeVisible()
  await expect(citations).toContainText(QUESTION)
  await expect(citations).toContainText('Not seen yet')
  await expect(page.getByTestId('question-input')).toHaveValue('')
})

test('asking before the line is spoken gives no answer and no lines', async ({
  page,
}) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('05:00')
  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('question-input').press('Enter')

  await expect(page.getByTestId('answer-text')).toContainText(
    "don't have enough information up to this point",
  )
  await expect(page.getByTestId('cutoff-line')).toContainText('05:00')
  await expect(page.getByTestId('citations')).toHaveCount(0)
})

test('an impossible time is explained and blocks asking', async ({ page }) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:75')
  await page.getByTestId('question-input').fill(QUESTION)

  await expect(page.getByTestId('timestamp-error')).toBeVisible()
  await expect(page.getByTestId('ask-submit')).toBeDisabled()
})

test('the place is remembered, but the time never follows to another episode', async ({
  page,
}) => {
  await openReady(page)
  await pick(page, 'E2E Demo Show', 2)
  await page.getByTestId('timestamp-input').fill('09:30')
  await page.getByRole('button', { name: '+1 min' }).click()
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:30')

  await page.reload()
  await expect(page.getByTestId('place-line')).toContainText('E2E Demo Show')
  await expect(page.getByTestId('place-line')).toContainText('S1 E2')
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:30')

  await pick(page, 'E2E Demo Show', 1)
  await expect(page.getByTestId('timestamp-input')).toHaveValue('')
})

test('one-tap questions ask at once and earlier ones stay', async ({
  page,
}) => {
  await openReady(page)
  const starter = page.getByRole('button', { name: 'What’s going on?' })
  await expect(starter).toBeDisabled()
  await page.getByTestId('timestamp-input').fill('10:00')
  await starter.click()
  await expect(page.getByTestId('answer-panel')).toContainText(
    'What is going on here?',
  )

  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()
  await expect(page.getByTestId('answer-panel')).toContainText(QUESTION)
  const earlier = page.getByTestId('earlier')
  await expect(earlier).not.toHaveAttribute('open')
  await earlier.getByText('Earlier questions (1)').click()
  await expect(page.getByTestId('earlier-question')).toContainText(
    'What is going on here?',
  )
})

test('any show can be found, asked about and its timing checked', async ({
  page,
}) => {
  await openReady(page)
  await page.getByTestId('change-place').click()
  await page.getByTestId('find-input').fill('fetched demo')
  await page.getByTestId('find-input').press('Enter')
  await page.getByRole('button', { name: /Fetched Demo Show/ }).click()
  await page.getByRole('button', { name: 'Episode 2', exact: true }).click()
  await expect(page.getByTestId('place-line')).toContainText(
    'Fetched Demo Show',
  )
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()

  await expect(page.getByTestId('answer-text')).toContainText('Fake answer')
  await expect(page.getByTestId('unread')).toContainText('1 earlier episode')
  const timing = page.getByTestId('timing-check')
  await expect(timing).not.toHaveAttribute('open')
  await timing
    .getByText(
      'Check subtitle timing. Until then, the last 30 seconds are left out.',
    )
    .click()
  await expect(page.getByTestId('timing-check')).toContainText('09:00')
  await expect(page.getByTestId('timing-check')).toContainText(
    'It was the lighthouse keeper.',
  )
  await page.getByTestId('timing-input').pressSequentially('905')
  await page.getByRole('button', { name: 'Fix timing' }).click()
  await expect(page.getByTestId('timing-saved')).toBeVisible()

  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()
  await expect(page.getByTestId('timing-check')).toContainText('Timing off?')
  await expect(page.getByTestId('timing-check')).toContainText('09:05')
  await expect(page.getByTestId('unread')).toHaveCount(0)
})

test('next episode clears the time and stops at the last one', async ({
  page,
}) => {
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

test('looking around in the panel keeps the place and time', async ({
  page,
}) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('change-place').click()
  await page
    .getByTestId('change-panel')
    .getByRole('button', { name: 'Fetched Demo Show', exact: true })
    .click()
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

test('with no shows yet, the search is on the page', async ({ page }) => {
  await page.route('**/shows', (route) =>
    route.request().method() === 'GET'
      ? route.fulfill({ json: [] })
      : route.continue(),
  )
  await page.goto('/')
  await page.getByTestId('find-input').fill('fetched demo')
  await page.getByTestId('find-input').press('Enter')
  await page.getByRole('button', { name: /Fetched Demo Show/ }).click()
  await page.getByRole('button', { name: 'Episode 1', exact: true }).click()
  await expect(page.getByTestId('place-line')).toContainText('S1 E1')
})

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

  // Tapping the question box must not move the answer being read.
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement)
      document.activeElement.blur()
    window.scrollTo(0, 20)
  })
  await page.getByTestId('question-input').focus()
  expect(await page.evaluate(() => window.scrollY)).toBe(20)

  // Focused content must not end up behind the bar.
  await page.getByTestId('model-select').evaluate((select) => {
    select.closest('details')?.setAttribute('open', '')
  })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.getByTestId('model-select').focus()
  const bar = await page.getByTestId('ask-bar').boundingBox()
  const select = await page.getByTestId('model-select').boundingBox()
  expect((select?.y ?? 0) + (select?.height ?? 0)).toBeLessThanOrEqual(
    bar?.y ?? 0,
  )

  await page.getByTestId('place-line').evaluate((line) => {
    const title = line.querySelector('.place-title')
    if (title) title.textContent = 'A Very Long Show Title '.repeat(6)
  })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320)
  await page.evaluate(() => window.scrollTo(0, 0))
  await expect(page.getByTestId('change-place')).toBeInViewport({ ratio: 1 })
})

/** Six shows of 24 episodes, watching the last one. */
async function stubShows(page: Page, time = '10:00') {
  const episodes = Array.from({ length: 24 }, (_, index) => ({
    number: index + 1,
    ready: true,
  }))
  const shows = ['a', 'b', 'c', 'd', 'e', 'f'].map((slug) => ({
    slug,
    title: `Show ${slug}`,
    seasons: [{ number: 1, episodes }],
  }))
  await page.route('**/shows', (route) => route.fulfill({ json: shows }))
  await page.addInitScript((saved) => {
    localStorage.setItem(
      'place',
      JSON.stringify({ showSlug: 'f', season: 1, episode: 2, time: saved }),
    )
  }, time)
}

test('an error says which episode it is about after moving on', async ({
  page,
}) => {
  await stubShows(page)
  let release = () => {}
  await page.route('**/ask', async (route) => {
    await new Promise<void>((resolve) => (release = resolve))
    await route.fulfill({
      status: 503,
      json: { detail: 'none', reason: 'no_subtitles' },
    })
  })
  await page.goto('/')
  const error = page.getByTestId('form-error')
  const catchUp = page.getByRole('button', { name: 'Catch up' })

  let asked = page.waitForRequest('**/ask')
  await catchUp.click()
  await asked
  release()
  await expect(error).toHaveText(/^No usable English subtitles/)
  await page.getByTestId('change-place').click()
  await page.getByTestId('next-episode').click()
  await expect(error).toHaveCount(0)

  await page.getByTestId('timestamp-input').fill('10:00')
  asked = page.waitForRequest('**/ask')
  await catchUp.click()
  await asked
  await page.getByTestId('change-place').click()
  await page.getByTestId('next-episode').click()
  release()
  await expect(error).toHaveText(/^Show f S1 E3: No usable/)
})

test('a newer search replaces a slow older one', async ({ page }) => {
  await stubShows(page)
  let releaseOld = () => {}
  await page.route('**/shows/search?*', async (route) => {
    if (route.request().url().includes('severence')) {
      await new Promise<void>((resolve) => (releaseOld = resolve))
      await route.fulfill({ json: [] })
    } else {
      await route.fulfill({
        json: [{ tvmaze_id: 5, title: 'Severance', year: '2022' }],
      })
    }
  })
  await page.goto('/')
  await page.getByTestId('change-place').click()
  const box = page.getByTestId('find-input')
  const old = page.waitForRequest(/severence/)
  await box.fill('severence')
  await box.press('Enter')
  await old
  await box.fill('severance')
  await box.press('Enter')
  const found = page.getByRole('button', { name: /Severance/ })
  await expect(found).toBeVisible()
  const oldDone = page.waitForResponse(/severence/)
  releaseOld()
  await oldDone
  await page.waitForTimeout(100)
  await expect(found).toBeVisible()
})

test('the panel opens on next episode and the current show', async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 667 })
  await stubShows(page)
  await page.goto('/')
  await page.getByTestId('change-place').click()
  await expect(page.getByTestId('next-episode')).toBeInViewport({ ratio: 1 })
  await expect(
    page.getByRole('button', { name: 'Episode 2', exact: true }),
  ).toBeInViewport({ ratio: 1 })
})

test('a one-tap question keeps a half-written one', async ({ page }) => {
  await openReady(page)
  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('question-input').fill('Why did she')
  await page.getByRole('button', { name: 'Catch up' }).click()
  await expect(page.getByTestId('answer-text')).toBeVisible()
  await expect(page.getByTestId('question-input')).toHaveValue('Why did she')
})

test('the bar sits above an iPhone keyboard, without the one-tap row', async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 667 })
  await page.addInitScript(() => {
    const viewport = Object.assign(new EventTarget(), {
      height: 667,
      offsetTop: 0,
      scale: 1,
    })
    Object.defineProperty(window, 'visualViewport', { value: viewport })
  })
  await stubShows(page)
  await page.goto('/')
  const starters = page.getByRole('button', { name: 'Catch up' })
  await expect(starters).toBeVisible()

  const setHeight = (height: number) =>
    page.evaluate((value) => {
      Object.assign(window.visualViewport ?? {}, { height: value })
      window.visualViewport?.dispatchEvent(new Event('resize'))
    }, height)
  await setHeight(367)
  await expect(starters).toBeHidden()
  const bar = await page.getByTestId('ask-bar').boundingBox()
  expect((bar?.y ?? 0) + (bar?.height ?? 0)).toBeCloseTo(367, 0)

  await setHeight(667)
  await expect(starters).toBeVisible()
})

test('a one-tap question keeps keyboard focus and asks only once', async ({
  page,
}) => {
  await stubShows(page)
  let asks = 0
  let release = () => {}
  await page.route('**/ask', async (route) => {
    asks += 1
    await new Promise<void>((resolve) => (release = resolve))
    await route.fulfill({
      status: 503,
      json: { detail: 'none', reason: 'no_subtitles' },
    })
  })
  await page.goto('/')
  const catchUp = page.getByRole('button', { name: 'Catch up' })
  const asked = page.waitForRequest('**/ask')
  await catchUp.press('Enter')
  await asked
  await expect(catchUp).toBeDisabled()
  await expect(catchUp).toBeFocused()
  await page.keyboard.press('Enter')

  release()
  await expect(page.getByTestId('form-error')).toBeVisible()
  await expect(catchUp).toBeEnabled()
  await expect(catchUp).toBeFocused()
  expect(asks).toBe(1)
})

test('before starting, one tap asks what you need to know', async ({
  page,
}) => {
  await stubShows(page, '')
  let release = () => {}
  await page.route('**/ask', async (route) => {
    await new Promise<void>((resolve) => (release = resolve))
    await route.fulfill({
      status: 503,
      json: { detail: 'none', reason: 'download_limit' },
    })
  })
  await page.goto('/')
  const recap = page.getByRole('button', { name: 'What do I need to know?' })
  const catchUp = page.getByRole('button', { name: 'Catch up' })
  await expect(recap).toBeEnabled()
  await expect(catchUp).toHaveCount(0)

  const asked = page.waitForRequest('**/ask')
  await recap.press('Enter')
  expect((await asked).postDataJSON()).toMatchObject({
    season: 1,
    episode: 2,
    timestamp_sec: 0,
    question: 'What do I need to know before this episode?',
  })
  await expect(recap).toBeDisabled()
  release()
  await expect(page.getByTestId('form-error')).toBeVisible()
  await expect(recap).toBeFocused()

  await page.getByTestId('timestamp-input').fill('10:00')
  await expect(recap).toHaveCount(0)
  await expect(catchUp).toBeEnabled()
  await page.getByTestId('timestamp-input').fill('00:00')
  await expect(recap).toBeEnabled()
  await expect(catchUp).toHaveCount(0)
})

test('the first episode has nothing to catch up on', async ({ page }) => {
  await openReady(page)
  await expect(
    page.getByRole('button', { name: 'What do I need to know?' }),
  ).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Catch up' })).toBeDisabled()
})
