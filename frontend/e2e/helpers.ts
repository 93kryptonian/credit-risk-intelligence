import { expect, type APIRequestContext, type Page } from '@playwright/test'

/** Demonstration accounts are created by `creditrisk-admin bootstrap`; the password comes from CRI_SEED_PASSWORD. */
export const PASSWORD = process.env.E2E_PASSWORD ?? ''
if (!PASSWORD) throw new Error('Set E2E_PASSWORD to the demonstration password (CRI_SEED_PASSWORD).')

export async function login(page: Page, username: string) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByTestId('current-user')).toBeVisible()
}

const FORM = {
  purpose: 'Home improvement',
  credit_amount: 300000,
  annuity: 15000,
  goods_price: 280000,
  annual_income: 180000,
  age_years: 38,
  employment: 'employed',
  years_employed: 6,
  children: 1,
  household_size: 3,
  region_rating: 2,
  years_at_address: 7,
  years_since_id_issued: 4,
  years_since_phone_change: 2.5,
  own_car_age: null,
  external_score_1: 0.62,
  external_score_2: 0.58,
  external_score_3: 0.55,
}

/** Create an application through the API (as an analyst) and return its id and the system's suggestion. */
export async function createApplication(
  request: APIRequestContext,
  overrides: Record<string, unknown>,
  profile: string,
): Promise<{ id: string; reference: string; suggestion: string }> {
  const token = await request.post('/api/v1/auth/token', { data: { username: 'analyst2', password: PASSWORD } })
  expect(token.ok()).toBeTruthy()
  const { access_token } = await token.json()
  const res = await request.post('/api/v1/applications', {
    headers: { Authorization: `Bearer ${access_token}` },
    data: { form: { ...FORM, ...overrides }, history_profile_key: profile },
  })
  expect(res.status()).toBe(201)
  const body = await res.json()
  expect(body.scoring).toBe('completed')
  return {
    id: body.application.id,
    reference: body.application.reference,
    suggestion: body.application.current_assessment.system_suggestion,
  }
}

/** Inputs that reliably give a clear-cut suggestion with the demonstration models. */
export const LOW_RISK = { external_score_1: 0.9, external_score_2: 0.88, external_score_3: 0.9, annual_income: 400000, credit_amount: 150000, annuity: 8000, goods_price: 140000, years_employed: 12 }
export const HIGH_RISK = { external_score_1: 0.1, external_score_2: 0.12, external_score_3: 0.08, annual_income: 90000, credit_amount: 450000, annuity: 30000, goods_price: 420000, years_employed: 0.5 }
