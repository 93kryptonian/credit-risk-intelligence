import { expect, test } from '@playwright/test'
import { login, PASSWORD } from './helpers'

test('signing in is required and bad credentials are rejected', async ({ page }) => {
  await page.goto('/applications')
  await expect(page).toHaveURL(/\/login/)

  await page.getByLabel('Username').fill('analyst')
  await page.getByLabel('Password').fill('not-the-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText(/incorrect|invalid|could not/i)
  await expect(page).toHaveURL(/\/login/)

  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  // Returns to the page that was asked for.
  await expect(page).toHaveURL(/\/applications$/)
  await expect(page.getByTestId('current-user')).toHaveText('Riley Analyst')
})

test('signing out ends the session', async ({ page }) => {
  await login(page, 'analyst')
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/login/)
  await page.goto('/')
  await expect(page).toHaveURL(/\/login/)
})

test('roles: analysts work cases, administrators administer and cannot work cases', async ({ page }) => {
  await login(page, 'analyst')
  await expect(page.getByRole('link', { name: 'New application' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Administration' })).toHaveCount(0)
  await page.goto('/admin')
  await expect(page).toHaveURL(/\/$/) // sent away from an administrator-only page
  await page.getByRole('button', { name: 'Sign out' }).click()

  await login(page, 'admin')
  await expect(page.getByRole('link', { name: 'Administration' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'New application' })).toHaveCount(0)
  await page.goto('/applications/new')
  await expect(page).toHaveURL(/\/$/)

  // An administrator can read a case but cannot take it.
  await page.goto('/queue')
  await page.getByTestId('queue-row').first().getByRole('link').first().click()
  await page.getByRole('tab', { name: 'Review' }).click()
  await expect(page.getByText('cannot take cases or record recommendations')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Take for review' })).toHaveCount(0)

  await page.goto('/admin')
  await expect(page.getByRole('heading', { name: 'Administration' })).toBeVisible()
  await expect(page.getByTestId('rule-set-row').first()).toBeVisible()
})
