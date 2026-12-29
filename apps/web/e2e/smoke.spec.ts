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
  const starter = page.getByRole('button', { name: 'What is going on here?' })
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
