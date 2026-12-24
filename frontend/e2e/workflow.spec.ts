import { expect, test } from '@playwright/test'
import { createApplication, HIGH_RISK, LOW_RISK, login } from './helpers'

test('an analyst submits an application and gets a model assessment', async ({ page }) => {
  await login(page, 'analyst')
  await page.getByRole('link', { name: 'New application' }).click()

  // Validation messages appear before anything is sent.
  await page.getByRole('button', { name: 'Submit for assessment' }).click()
  await expect(page.getByRole('alert').first()).toContainText('correct the highlighted fields')
  await expect(page.locator('#credit_amount-error')).toBeVisible()

  await page.getByRole('button', { name: 'Fill with example' }).click()
  await page.getByLabel('Age (years)').fill('15')
  await page.getByRole('button', { name: 'Submit for assessment' }).click()
  await expect(page.locator('#age_years-error')).toContainText('at least 18')
  await page.getByLabel('Age (years)').fill('41')

  await page.getByRole('radio', { name: /Recent late payments/ }).check({ force: true })
  await page.getByRole('button', { name: 'Submit for assessment' }).click()

  // The application is scored by the real model and waits for an analyst; nothing is decided automatically.
  await expect(page.getByTestId('app-reference')).toHaveText(/APP-\d+/)
  await expect(page.getByText('Awaiting review').first()).toBeVisible()
  await expect(page.getByText('Synthetic demonstration record', { exact: true })).toBeVisible()
  await expect(page.getByTestId('estimated-pd')).toHaveText(/\d+(\.\d+)?%/)
  await expect(page.getByTestId('credit-score')).toHaveText(/\d{3}/)
  await expect(page.getByTestId('factor-chart')).toBeVisible()
  await expect(page.getByText('A suggestion only. An analyst reviews every application.')).toBeVisible()
  await expect(page.getByText('not validated for real lending decisions').first()).toBeVisible()
})

test('risk explanation shows reasons, keeps barred factors visible, and offers a second opinion', async ({ page, request }) => {
  const app = await createApplication(request, HIGH_RISK, 'recent_late_payments')
  await login(page, 'analyst')
  await page.goto(`/applications/${app.id}`)

  await expect(page.getByTestId('reason-codes').locator('li').first()).toBeVisible()
  expect(await page.getByTestId('reason-codes').locator('li').count()).toBeLessThanOrEqual(4)
  // Age is never offered as a reason.
  await expect(page.getByTestId('reason-codes')).not.toContainText(/\bage\b/i)

  await page.getByRole('button', { name: /Show all \d+ factors/ }).click()
  await expect(page.getByTestId('factor-chart').locator('li[data-barred="true"]').first()).toBeVisible()
  await expect(page.getByTestId('factor-chart').getByText('Not used as a reason').first()).toBeVisible()

  await page.getByRole('tab', { name: 'Second opinion' }).click()
  await expect(page.getByText(/Contribution in log-odds/)).toBeVisible()
  await expect(page.getByText(/\bSHAP\b|shapley/i)).toHaveCount(0) // no technical jargon in the analyst workflow
})

test('recommendation: departing from the suggestion needs a reason and a justification, and is kept in the history', async ({ page, request }) => {
  const app = await createApplication(request, HIGH_RISK, 'recent_late_payments')
  test.skip(app.suggestion === 'REFER', 'The system gave a refer suggestion here, so nothing can depart from it.')
  const opposite = app.suggestion === 'DECLINE' ? 'Approve' : 'Decline'

  await login(page, 'analyst')
  await page.goto(`/applications/${app.id}?tab=review`)

  await page.getByRole('button', { name: 'Take for review' }).click()
  await expect(page.getByText('Your recommendation')).toBeVisible()

  await page.getByLabel('Note', { exact: true }).fill('Checked the income evidence against the declared figure.')
  await page.getByRole('button', { name: 'Add note' }).click()
  await expect(page.getByText('Note added to the history.')).toBeVisible()

  // Nothing chosen yet.
  await page.getByRole('button', { name: 'Record recommendation' }).click()
  await expect(page.getByText('Choose a recommendation.')).toBeVisible()

  await page.getByRole('radio', { name: new RegExp(`^${opposite}`) }).check({ force: true })
  await expect(page.getByTestId('override-section')).toBeVisible()
  await page.getByRole('button', { name: 'Record recommendation' }).click()
  await expect(page.locator('#override_reason_code-error')).toBeVisible()
  await expect(page.locator('#justification-error')).toContainText('at least 10 characters')

  await page.getByLabel('Reason').selectOption({ label: 'Additional information received' })
  await page.getByLabel('Written justification').fill('Payslips received after assessment support the stated income.')
  await page.getByRole('button', { name: 'Record recommendation' }).click()

  // An important action is confirmed first.
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Record this recommendation?')
  await expect(dialog).toContainText('Departs from suggestion')
  await dialog.getByRole('button', { name: 'Record recommendation' }).click()

  const recorded = page.getByTestId('recorded-recommendation')
  await expect(recorded).toContainText(opposite)
  await expect(recorded).toContainText('Departs from the suggestion')
  await expect(recorded).toContainText('Additional information received')

  await page.getByRole('tab', { name: 'History' }).click()
  const events = page.getByTestId('history-list')
  for (const text of ['Application submitted', 'Risk assessment generated', 'Taken for review', 'Note added', 'Recommendation recorded'])
    await expect(events).toContainText(text)
  await expect(events).toContainText('Checked the income evidence')
  await expect(events).toContainText('Departs from the suggestion')

  // The case is closed.
  await page.getByRole('tab', { name: 'Review' }).click()
  await expect(page.getByText('A recommendation has been recorded and the review is closed.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Edit details' })).toHaveCount(0)
})

test('recommendation consistent with the suggestion needs no justification; another analyst cannot take over', async ({ page, request, browser }) => {
  const app = await createApplication(request, LOW_RISK, 'established_clean')
  await login(page, 'analyst')
  await page.goto(`/applications/${app.id}?tab=review`)
  await page.getByRole('button', { name: 'Take for review' }).click()
  await expect(page.getByText('Your recommendation')).toBeVisible()

  // A second analyst sees it as taken and read-only.
  const other = await browser.newContext()
  const second = await other.newPage()
  await login(second, 'analyst3')
  await second.goto(`/applications/${app.id}?tab=review`)
  await expect(second.getByText('Riley Analyst is reviewing this application.')).toBeVisible()
  await expect(second.getByRole('button', { name: 'Take for review' })).toHaveCount(0)
  await expect(second.getByRole('button', { name: 'Record recommendation' })).toHaveCount(0)
  await other.close()

  // Requesting information needs a description of what is needed and is never an override.
  await page.getByRole('radio', { name: /^Request more information/ }).check({ force: true })
  await expect(page.getByTestId('override-section')).toHaveCount(0)
  await page.getByRole('button', { name: 'Record recommendation' }).click()
  await expect(page.locator('#notes-error, [id="rec-notes-error"]').first()).toContainText('Describe the information')
  await page.getByLabel('Information needed').fill('Please send the last three payslips.')
  await page.getByRole('button', { name: 'Record recommendation' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Record recommendation' }).click()
  await expect(page.getByTestId('recorded-recommendation')).toContainText('Request more information')
  await expect(page.getByText('Information requested').first()).toBeVisible()

  // Updating the details brings it back to the queue with a fresh assessment; the first one stays in the history.
  await page.getByRole('link', { name: 'Edit details' }).click()
  await page.getByLabel('Annual income').fill('410000')
  await page.getByRole('button', { name: 'Save changes and reassess' }).click()
  await expect(page.locator('#reason-error')).toBeVisible()
  await page.getByLabel('Reason', { exact: true }).fill('Payslips received; income corrected.')
  await page.getByRole('button', { name: 'Save changes and reassess' }).click()
  await expect(page.getByText('Awaiting review').first()).toBeVisible()
  await page.getByRole('tab', { name: 'History' }).click()
  await expect(page.getByText('Application details updated')).toBeVisible()
  await expect(page.getByText('Information received, back in the queue')).toBeVisible()
  await expect(page.getByText('Superseded')).toBeVisible()
  await expect(page.getByText('Current', { exact: true })).toBeVisible()
})
