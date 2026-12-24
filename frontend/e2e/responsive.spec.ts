import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.use({ viewport: { width: 390, height: 844 } })

test('on a phone, pages fit the screen and navigation opens from the menu', async ({ page }) => {
  await login(page, 'analyst')
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)

  await expect(page.getByTestId('stat-total')).toBeVisible()
  expect(await overflow()).toBeLessThanOrEqual(0)

  await page.getByRole('button', { name: 'Open menu' }).click()
  await page.getByRole('link', { name: 'Review queue', exact: true }).click()
  const first = page.getByTestId('queue-row').first()
  await expect(first).toBeVisible()
  await first.getByRole('link').first().click()
  await expect(page.getByTestId('factor-chart')).toBeVisible()
  expect(await overflow()).toBeLessThanOrEqual(0)
})
