import type {
  ApplicationDetail,
  ApplicationForm,
  AssessmentFull,
  AssessmentSummary,
  AssessResult,
  DashboardSummary,
  ExplanationResponse,
  HistoryProfile,
  ModelOut,
  OverrideReason,
  Outcomes,
  Page,
  PortfolioSummary,
  ProblemBody,
  RecommendationOut,
  RecommendationType,
  ReviewEvent,
  RuleSet,
  SegmentsResponse,
  SubmitResult,
  TokenResponse,
  User,
} from './types'

const BASE = '/api/v1'
const TOKEN_KEY = 'cri.token'

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
}

export class ApiError extends Error {
  status: number
  code: string
  fieldErrors: { field: string; message: string }[]
  requestId?: string
  constructor(problem: ProblemBody) {
    super(problem.detail)
    this.status = problem.status
    this.code = problem.code
    this.fieldErrors = problem.errors ?? []
    this.requestId = problem.request_id
  }
}

let onUnauthorised: (() => void) | null = null
export const setUnauthorisedHandler = (fn: (() => void) | null) => {
  onUnauthorised = fn
}

type Query = Record<string, string | number | boolean | string[] | null | undefined>

function qs(query?: Query): string {
  if (!query) return ''
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x))
    else p.set(k, String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(`${BASE}${path}${qs(query)}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError({
      status: 0,
      code: 'NETWORK',
      detail: 'The service could not be reached. Check your connection and try again.',
    })
  }
  if (res.status === 401 && path !== '/auth/token') {
    tokenStore.clear()
    onUnauthorised?.()
  }
  if (!res.ok) {
    let problem: ProblemBody
    try {
      problem = await res.json()
    } catch {
      problem = { status: res.status, code: 'HTTP_ERROR', detail: 'Something went wrong. Please try again.' }
    }
    throw new ApiError(problem)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const get = <T>(path: string, query?: Query) => request<T>('GET', path, undefined, query)
const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {})

export interface ListParams {
  q?: string
  status?: string[]
  risk_band?: string[]
  flagged?: boolean
  assigned_to_me?: boolean
  sort?: string
  direction?: 'asc' | 'desc'
  limit?: number
  offset?: number
}

export interface SubmitBody {
  form: ApplicationForm
  history_profile_key: string | null
}

export interface RecommendBody {
  assessment_id: string
  recommendation: RecommendationType
  override_reason_code?: string | null
  justification?: string | null
  notes?: string | null
}

export const api = {
  login: (username: string, password: string) => post<TokenResponse>('/auth/token', { username, password }),
  me: () => get<User>('/me'),
  historyProfiles: () => get<HistoryProfile[]>('/demo/history-profiles'),
  overrideReasons: () => get<OverrideReason[]>('/override-reasons'),

  listApplications: (p: ListParams) => get<Page>('/applications', p as Query),
  reviewQueue: (p: { risk_band?: string[]; flagged?: boolean; limit?: number; offset?: number }) =>
    get<Page>('/review-queue', p as Query),
  application: (id: string) => get<ApplicationDetail>(`/applications/${id}`),
  submit: (body: SubmitBody) => post<SubmitResult>('/applications', body),
  updateDetails: (id: string, body: { form?: ApplicationForm; history_profile_key?: string | null; reason: string }) =>
    request<SubmitResult>('PUT', `/applications/${id}/details`, body),
  assessments: (id: string) => get<AssessmentSummary[]>(`/applications/${id}/assessments`),
  assess: (id: string) => post<AssessResult>(`/applications/${id}/assessments`),
  assessment: (id: string) => get<AssessmentFull>(`/assessments/${id}`),
  explanation: (id: string) => get<ExplanationResponse>(`/assessments/${id}/explanation`),
  take: (id: string) => post<ApplicationDetail>(`/applications/${id}/take`),
  release: (id: string) => post<ApplicationDetail>(`/applications/${id}/release`),
  addNote: (id: string, text: string) => post<ReviewEvent>(`/applications/${id}/notes`, { text }),
  recommend: (id: string, body: RecommendBody) => post<RecommendationOut>(`/applications/${id}/recommendations`, body),
  history: (id: string) => get<ReviewEvent[]>(`/applications/${id}/history`),

  dashboard: () => get<DashboardSummary>('/dashboard/summary'),
  portfolio: () => get<PortfolioSummary>('/portfolio/summary'),
  segments: (dimension: string) => get<SegmentsResponse>('/portfolio/segments', { dimension }),
  overrides: () => get<Outcomes>('/portfolio/overrides'),

  models: () => get<ModelOut[]>('/models'),
  ruleSets: () => get<RuleSet[]>('/rule-sets'),
  createRuleSet: (document: Record<string, unknown>) => post<RuleSet>('/rule-sets', { document }),
  activateRuleSet: (id: string) => post<RuleSet>(`/rule-sets/${id}/activate`),
  users: () => get<User[]>('/users'),
  createUser: (body: { username: string; display_name: string; password: string; role: string }) =>
    post<User>('/users', body),
}
