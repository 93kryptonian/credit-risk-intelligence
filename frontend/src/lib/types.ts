// Types mirror the backend's OpenAPI schemas (/api/v1/openapi.json). Where an endpoint returns a free-form
// object, the fields the UI relies on are typed here.

export type Role = 'analyst' | 'administrator'
export type Suggestion = 'APPROVE' | 'REFER' | 'DECLINE'
export type RecommendationType = 'APPROVE' | 'DECLINE' | 'REQUEST_INFORMATION'
export type Status =
  | 'SUBMITTED'
  | 'SCORING_FAILED'
  | 'AWAITING_REVIEW'
  | 'IN_REVIEW'
  | 'RECOMMENDATION_RECORDED'
  | 'INFORMATION_REQUESTED'

export interface User {
  id: string
  username: string
  display_name: string
  role: Role
  active: boolean
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export interface ApplicationListItem {
  id: string
  reference: string
  applicant_ref: string
  purpose: string | null
  credit_amount: number
  annual_income: number
  submitted_at: string
  status: Status
  assigned_to: string | null
  risk_band: string | null
  estimated_pd: number | null
  credit_score: number | null
  review_flags: string[]
  system_suggestion: Suggestion | null
  latest_recommendation: RecommendationType | null
}

export interface Page {
  items: ApplicationListItem[]
  total: number
  limit: number
  offset: number
}

export interface ApplicationForm {
  purpose: string
  credit_amount: number
  annuity: number
  goods_price: number | null
  annual_income: number
  age_years: number
  employment: 'employed' | 'not_employed'
  years_employed: number | null
  children: number
  household_size: number
  region_rating: 1 | 2 | 3
  years_at_address: number
  years_since_id_issued: number
  years_since_phone_change: number | null
  own_car_age: number | null
  external_score_1: number | null
  external_score_2: number | null
  external_score_3: number | null
}

export interface AssessmentSummary {
  id: string
  created_at: string
  estimated_pd: number
  credit_score: number
  risk_band: string
  risk_band_label: string
  review_flags: string[]
  system_suggestion: Suggestion
  second_opinion_pd: number | null
  second_opinion_band: string | null
  completeness: number
  is_current: boolean
  rule_set_version: number
  champion_model: string
  challenger_model: string | null
}

export interface RecommendationOut {
  id: string
  assessment_id: string
  analyst: string
  recommendation: RecommendationType
  system_suggestion: string
  is_override: boolean
  override_reason_code: string | null
  override_reason: string | null
  justification: string | null
  notes: string | null
  recorded_at: string
}

export interface HistoryItem {
  label: string
  value: number
  value_kind: string
}

export interface ApplicationDetail {
  id: string
  reference: string
  status: Status
  submitted_at: string
  assigned_to: string | null
  assigned_to_id: string | null
  applicant: { id: string; external_ref: string; source: string; created_at: string }
  product: string
  purpose: string | null
  form: Partial<ApplicationForm>
  history_source: string | null
  history_as_of: string | null
  history_summary: { available: boolean; items: HistoryItem[] }
  information_provided: number
  missing_information: string[]
  current_assessment: AssessmentSummary | null
  latest_recommendation: RecommendationOut | null
  synthetic: boolean
}

export interface SubmitResult {
  application: ApplicationDetail
  scoring: 'completed' | 'failed'
  scoring_message: string | null
}

export interface AssessResult {
  assessment: AssessmentSummary
  created: boolean
  application_status: string
}

export interface ReviewEvent {
  id: number
  event_type: string
  actor: string | null
  assessment_id: string | null
  from_status: string | null
  to_status: string | null
  note: string | null
  details: Record<string, unknown>
  occurred_at: string
}

export interface OverrideReason {
  code: string
  description: string
}

export interface HistoryProfile {
  profile_key: string
  label: string
  description: string
}

// ---- explanation ----------------------------------------------------------------------------

export type Direction = 'raises_risk' | 'lowers_risk' | 'neutral'

export interface Contribution {
  feature: string
  label: string
  value: number | string | null
  value_kind: string
  amount: number
  direction: Direction
  eligibility: 'eligible' | 'barred_protected' | 'barred_pending'
  reason_eligible: boolean
  detail?: { band?: string; points?: number }
}

export interface ExplanationBody {
  unit: 'points' | 'log-odds'
  method: string
  baseline: number
  model_family: string
  output_space: string
  explained_output: number
  reconstruction_error: number
  contributions: Contribution[]
  eligibility_version: string
}

export interface ReasonCode {
  code: string
  text: string
  amount: number
  sources: { label: string; value: number | string | null; amount: number; feature: string; value_kind: string }[]
}

export interface ModelExplanation {
  model: string
  estimated_pd: number
  explanation: ExplanationBody
  reason_codes: { codes: ReasonCode[]; source_model: string; catalog_version: string } | null
}

export interface ExplanationResponse {
  assessment_id: string
  application_id: string
  models: Record<'champion' | 'challenger', ModelExplanation | undefined>
}

export interface AssessmentFull extends AssessmentSummary {
  application_id: string
  feature_contract_version: string
  segments: Record<string, string>
  rule_trace: Record<string, unknown>
  model_results: {
    role: 'champion' | 'challenger'
    model_id: string
    model_version: string
    manifest_sha256: string
    pd: number
    raw_score: number
    input_completeness: number
    out_of_range_features: string[]
    scored_at: string
  }[]
}

// ---- analytics ------------------------------------------------------------------------------

export interface BandRow {
  band: string
  label: string
  pd_max: number
  count: number
  share: number
  mean_pd: number | null
}

export interface DashboardSummary {
  totals: {
    applications: number
    pending_review: number
    in_review: number
    information_requested: number
    completed_reviews: number
    completed_assessments: number
    scoring_failed: number
  }
  oldest_waiting_since: string | null
  risk_distribution: BandRow[]
  trend: { date: string; applications: number }[]
  recent_applications: ApplicationListItem[]
  attention: { id: string; reference: string; kind: string; message: string; since: string }[]
}

export interface PortfolioSummary {
  indicators: {
    assessed_applications: number
    mean_estimated_pd: number | null
    mean_information_provided: number | null
    flagged_share: number | null
    elevated_or_high_share: number | null
  }
  risk_distribution: BandRow[]
  trends: { week_start: string; applications: number; mean_pd: number | null; information_provided: number | null }[]
  outcomes: Outcomes
}

export interface Outcomes {
  recommendations: { recommendation: RecommendationType; count: number }[]
  total_recommendations: number
  overrides: number
  override_rate: number | null
  agreed_with_suggestion: number
  decided: number
  override_reasons: { code: string; label: string; count: number }[]
}

export interface SegmentsResponse {
  dimension: string
  label: string
  available_dimensions: { key: string; label: string }[]
  segments: { segment: string; applications: number; mean_pd: number | null; elevated_or_high_share: number | null }[]
}

// ---- models and administration -----------------------------------------------------------------

export interface ModelOut {
  id: string
  model_id: string
  version: string
  role: 'champion' | 'challenger'
  display_name: string
  family: string
  active: boolean
  manifest_sha256: string
  contract_version: string
  offline_metrics: {
    label?: string
    discrimination?: {
      holdout_auc: number
      holdout_auc_ci: [number, number]
      holdout_pr_auc?: number
      cv_auc_mean?: number
    }
    calibrated_probability_quality?: Record<string, { estimate: number; ci_low: number; ci_high: number }>
    ranking_at_review_capacity?: {
      review_capacity: string
      recall: number
      precision: number
      lift_vs_base_rate: number
      implied_threshold: number
    }[]
    calibration_flags?: string[]
    evaluation_set?: string
  }
  description: {
    purpose: string
    trained_at: string
    input_count: number
    limitations: string[]
    methodology: string
    explanation_method: string
    training_data: { dataset: string; applicants: number; holdout_rows: number; training_rows: number; default_rate_holdout: number }
    sensitive_features?: { note: string; barred_protected?: string[]; barred_pending?: string[] }
  }
  created_at: string
}

export interface RuleSet {
  id: string
  rule_set_key: string
  version: number
  active: boolean
  document: {
    description?: string
    risk_bands: { band: string; label: string; pd_max: number }[]
    suggestion: { approve_pd_max: number; decline_pd_min: number }
    flags: { models_differ_bands: number; low_completeness_below: number; thin_file_history_sources_at_most: number }
  }
  document_sha256: string
  created_at: string
}

export interface ProblemBody {
  status: number
  code: string
  detail: string
  request_id?: string
  errors?: { field: string; message: string }[]
}
