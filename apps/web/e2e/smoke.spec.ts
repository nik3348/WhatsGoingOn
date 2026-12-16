import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Must match the single cue in fixtures/demo.srt exactly: with the fake
// embedder only an identical string produces a zero-distance chunk.
const QUESTION = 'Who is standing at the door?'

/** Open the page and wait until hydration + /shows have settled. */
async function openReady(page: Page) {
  await page.goto('/')
  await expect(page.getByTestId('api-status')).toContainText('API online')
  // Wait for the picker to populate (auto-selects the first show), then
  // pick the seeded show explicitly so the test does not depend on
  // other shows present in the dev database.
  await expect(page.getByTestId('show-select')).not.toHaveValue('')
  await page.getByTestId('show-select').selectOption('e2e-demo')
  await expect(page.getByTestId('show-select')).toHaveValue('e2e-demo')
}

test('grounded ask shows the fake answer, cutoff, and citation', async ({
  page,
}) => {
  await openReady(page)

  await expect(page.getByTestId('show-select')).toContainText('E2E Demo Show')
  await expect(page.getByTestId('season-select')).toHaveValue('1')
  await expect(page.getByTestId('episode-select')).toHaveValue('1')
  await expect(page.getByTestId('model-select')).toHaveValue('fake')

  await page.getByTestId('timestamp-input').fill('10:00')
  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()

  const panel = page.getByTestId('answer-panel')
  await expect(panel).toBeVisible()
  await expect(page.getByTestId('answer-text')).toContainText('Fake answer')
  await expect(page.getByTestId('answer-model')).toContainText('Fake (dev)')
  await expect(page.getByTestId('cutoff-line')).toContainText('E2E Demo Show')
  await expect(page.getByTestId('cutoff-line')).toContainText('S1E1')
  await expect(page.getByTestId('cutoff-line')).toContainText('10:00')
  await expect(page.getByTestId('citations')).toContainText('S1E1')
  await expect(page.getByTestId('citations')).toContainText('09:00–10:00')
})

test('ask before the chunk ends is not available yet, without citations', async ({
  page,
}) => {
  await openReady(page)

  await page.getByTestId('timestamp-input').fill('05:00')
  await page.getByTestId('question-input').fill(QUESTION)
  await page.getByTestId('ask-submit').click()

  await expect(page.getByTestId('answer-panel')).toBeVisible()
  await expect(page.getByTestId('answer-text')).toContainText(
    "don't have enough information up to this point",
  )
  await expect(page.getByTestId('cutoff-line')).toContainText('05:00')
  await expect(page.getByTestId('citations')).toHaveCount(0)
})

test('invalid timestamp shows an inline error and disables submit', async ({
  page,
}) => {
  await openReady(page)

  await page.getByTestId('timestamp-input').fill('10:75')
  await page.getByTestId('question-input').fill(QUESTION)

  await expect(page.getByTestId('timestamp-error')).toBeVisible()
  await expect(page.getByTestId('ask-submit')).toBeDisabled()
})
