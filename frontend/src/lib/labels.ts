import type { RecommendationType, Status, Suggestion } from './types'

export const STATUS_LABEL: Record<Status, string> = {
  SUBMITTED: 'Submitted',
  SCORING_FAILED: 'Assessment failed',
  AWAITING_REVIEW: 'Awaiting review',
  IN_REVIEW: 'In review',
  RECOMMENDATION_RECORDED: 'Recommended',
  INFORMATION_REQUESTED: 'Information requested',
}

export const STATUS_TONE: Record<Status, 'neutral' | 'info' | 'warn' | 'good' | 'bad'> = {
  SUBMITTED: 'neutral',
  SCORING_FAILED: 'bad',
  AWAITING_REVIEW: 'info',
  IN_REVIEW: 'warn',
  RECOMMENDATION_RECORDED: 'good',
  INFORMATION_REQUESTED: 'neutral',
}

export const SUGGESTION_LABEL: Record<Suggestion, string> = {
  APPROVE: 'Suggests approval',
  REFER: 'Suggests closer review',
  DECLINE: 'Suggests decline',
}

export const RECOMMENDATION_LABEL: Record<RecommendationType, string> = {
  APPROVE: 'Approve',
  DECLINE: 'Decline',
  REQUEST_INFORMATION: 'Request more information',
}

export const FLAG_LABEL: Record<string, string> = {
  MODELS_DIFFER: 'Models differ',
  THIN_FILE: 'No credit history',
  LOW_COMPLETENESS: 'Information missing',
}

export const FLAG_HELP: Record<string, string> = {
  MODELS_DIFFER: 'The two models place this application in noticeably different risk bands.',
  THIN_FILE: 'No credit history is available for this applicant, so the estimate rests on the application alone.',
  LOW_COMPLETENESS: 'Important information about the applicant is missing.',
}

export const EVENT_LABEL: Record<string, string> = {
  SUBMITTED: 'Application submitted',
  ASSESSED: 'Risk assessment generated',
  SCORING_FAILED: 'Assessment could not be generated',
  TAKEN: 'Taken for review',
  RELEASED: 'Released back to the queue',
  NOTE_ADDED: 'Note added',
  RECOMMENDATION_RECORDED: 'Recommendation recorded',
  DETAILS_UPDATED: 'Application details updated',
  ASSESSMENT_REACTIVATED: 'Earlier assessment restored (inputs, models and rules match it again)',
  INFORMATION_RECEIVED: 'Information received, back in the queue',
}

export const PURPOSES = [
  'Home improvement',
  'Vehicle',
  'Education',
  'Medical expenses',
  'Debt consolidation',
  'Small business',
  'Household goods',
  'Other',
]

export const BAND_VAR: Record<string, string> = {
  A: 'var(--risk-a)',
  B: 'var(--risk-b)',
  C: 'var(--risk-c)',
  D: 'var(--risk-d)',
  E: 'var(--risk-e)',
}
