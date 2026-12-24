import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.beforeEach(async ({ page }) => {
  await login(page, 'analyst')
})

test('dashboard shows the work, the risk mix and what needs attention', async ({ page }) => {
  await page.goto('/')
  for (const id of ['stat-total', 'stat-pending', 'stat-in-review', 'stat-assessed']) await expect(page.getByTestId(id)).toBeVisible()
  await expect(page.getByTestId('stat-total')).not.toContainText('—')
  await expect(page.getByRole('img', { name: /Applications by risk band/ })).toBeVisible()
  await expect(page.getByTestId('applications-table').getByTestId('application-row').first()).toBeVisible()
  await expect(page.getByTestId('attention-list')).toBeVisible()
})

test('applications can be searched, filtered, sorted and opened', async ({ page }) => {
  await page.goto('/applications')
  const rows = page.getByTestId('application-row')
  await expect(rows.first()).toBeVisible()
  const total = await page.getByTestId('range').innerText()

  await page.getByLabel('Risk band').selectOption('E')
  await expect(page).toHaveURL(/band=E/)
  await expect(page.getByTestId('range')).not.toHaveText(total)
  for (const text of await page.getByTestId('band-badge').allInnerTexts()) expect(text).toContain('E')

  await page.getByLabel('Risk band').selectOption('')
  await page.getByLabel('Status').selectOption('IN_REVIEW')
  await expect(rows.first()).toContainText('In review')

  await page.getByLabel('Status').selectOption('')
  await page.getByRole('button', { name: /Default probability/ }).click()
  await expect(page).toHaveURL(/sort=estimated_pd/)
  await expect(page.locator('th[aria-sort]').filter({ hasText: 'Default probability' })).toHaveAttribute('aria-sort', /ascending|descending/)

  await page.getByLabel(/Search by application/).fill('APP-000010')
  await expect(rows).toHaveCount(1)
  await rows.first().getByRole('link').first().click()
  await expect(page.getByTestId('app-reference')).toHaveText('APP-000010')

  await page.goto('/applications?q=zzzz-nothing')
  await expect(page.getByText('No applications match these filters')).toBeVisible()
})

test('an unknown application shows a clear message', async ({ page }) => {
  await page.goto('/applications/00000000-0000-0000-0000-000000000000')
  await expect(page.getByRole('alert')).toContainText('does not exist')
})

test('the review queue is prioritised and portfolio and model pages explain themselves', async ({ page }) => {
  await page.goto('/queue')
  await expect(page.getByTestId('queue-row').first()).toBeVisible()
  await expect(page.getByTestId('queue-count')).toContainText('waiting')

  await page.goto('/portfolio')
  await expect(page.getByText('not business results')).toBeVisible()
  await expect(page.getByText('Estimated risk by segment')).toBeVisible()

  await page.goto('/models')
  await expect(page.getByText('Not validated for real lending').first()).toBeVisible()
  await expect(page.getByTestId('model-champion')).toContainText('Ranking quality (AUC)')
  await expect(page.getByTestId('model-challenger')).toContainText('Measured offline')
  await expect(page.getByTestId('limitations')).toContainText('does not remove that influence')
  await expect(page.getByText('Factors barred from reason codes')).toBeVisible()
})
