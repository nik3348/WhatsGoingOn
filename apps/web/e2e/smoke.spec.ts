import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const QUESTION = 'Who is standing at the door?'

/** Open the page, wait for the shows, and pick the seeded one. */
async function openReady(page: Page) {
  await page.goto('/')
  await expect(page.getByTestId('show-select')).toBeVisible()
  await page.getByTestId('show-select').selectOption('e2e-demo')
}

test('an answer shows its place and the lines it came from', async ({
  page,
}) => {
  await openReady(page)
  await expect(page.getByTestId('season-select')).toHaveValue('1')
  await expect(page.getByTestId('episode-select')).toHaveValue('1')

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
  await page.getByTestId('episode-select').selectOption('2')
  await page.getByTestId('timestamp-input').fill('09:30')
  await page.getByRole('button', { name: '+1 min' }).click()
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:30')

  await page.reload()
  await expect(page.getByTestId('show-select')).toHaveValue('e2e-demo')
  await expect(page.getByTestId('episode-select')).toHaveValue('2')
  await expect(page.getByTestId('timestamp-input')).toHaveValue('10:30')

  await page.getByTestId('episode-select').selectOption('1')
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
  await page.getByTestId('find-show').click()
  await page.getByTestId('find-input').fill('fetched demo')
  await page.getByTestId('find-input').press('Enter')
  await page.getByRole('button', { name: /Fetched Demo Show/ }).click()
  await expect(page.getByTestId('show-select')).toHaveValue('tvmaze-0')

  await page.getByTestId('episode-select').selectOption('2')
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
