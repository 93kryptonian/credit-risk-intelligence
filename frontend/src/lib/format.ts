const nf0 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const nf1 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })
const dtf = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
const dttf = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

export const money = (v: number | null | undefined) => (v == null ? '—' : nf0.format(v))
export const int = (v: number | null | undefined) => (v == null ? '—' : nf0.format(v))
export const date = (v: string | null | undefined) => (v ? dtf.format(new Date(v)) : '—')
export const dateTime = (v: string | null | undefined) => (v ? dttf.format(new Date(v)) : '—')

/** Probability as a percentage; small values keep one or two decimals so they never read as zero. */
export function pct(v: number | null | undefined, digits?: number): string {
  if (v == null) return '—'
  const p = v * 100
  if (digits !== undefined) return `${p.toFixed(digits)}%`
  if (p > 0 && p < 1) return `${p.toFixed(2)}%`
  return `${nf1.format(p)}%`
}

export function relativeDays(v: string | null | undefined): string {
  if (!v) return '—'
  const days = Math.floor((Date.now() - new Date(v).getTime()) / 86_400_000)
  if (days <= 0) return 'today'
  if (days === 1) return '1 day ago'
  return `${days} days ago`
}

/** Render a factor's input value in plain words, using the kind the backend supplies. */
export function factorValue(value: number | string | null | undefined, kind: string): string {
  if (value == null) return 'Not provided'
  if (typeof value === 'string') return value
  switch (kind) {
    case 'share':
      return `${nf1.format(value * 100)}%`
    case 'amount':
      return nf0.format(value)
    case 'days_ago': {
      const days = Math.abs(value)
      if (days >= 365) return `${nf1.format(days / 365.25)} years ago`
      if (days >= 30) return `${nf0.format(days / 30.4)} months ago`
      return `${nf0.format(days)} days ago`
    }
    case 'years':
      return `${nf1.format(value)} years`
    case 'score':
      return value.toFixed(2)
    case 'flag':
      return value ? 'Yes' : 'No'
    default:
      return Number.isInteger(value) ? nf0.format(value) : nf1.format(value)
  }
}
