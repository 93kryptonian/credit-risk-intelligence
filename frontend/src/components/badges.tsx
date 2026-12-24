import { cn } from '@/lib/utils'
import { BAND_VAR, FLAG_LABEL, FLAG_HELP, RECOMMENDATION_LABEL, STATUS_LABEL, STATUS_TONE, SUGGESTION_LABEL } from '@/lib/labels'
import type { RecommendationType, Status, Suggestion } from '@/lib/types'

const TONES = {
  neutral: 'bg-muted text-muted-foreground ring-border',
  info: 'bg-accent text-accent-foreground ring-primary/20',
  warn: 'bg-warning-surface text-warning-foreground ring-warning-border',
  good: 'bg-emerald-50 text-emerald-900 ring-emerald-200',
  bad: 'bg-destructive/10 text-destructive ring-destructive/25',
}

export function Pill({ tone = 'neutral', className, children, title }: { tone?: keyof typeof TONES; className?: string; children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset', TONES[tone], className)}
    >
      {children}
    </span>
  )
}

export function StatusBadge({ status }: { status: Status }) {
  return <Pill tone={STATUS_TONE[status]}>{STATUS_LABEL[status] ?? status}</Pill>
}

export function BandBadge({ band, label }: { band: string | null; label?: string }) {
  if (!band) return <span className="text-muted-foreground">—</span>
  return (
    <span className="inline-flex items-center gap-1.5 text-sm font-medium" data-testid="band-badge">
      <span
        className="inline-flex size-5 items-center justify-center rounded text-xs font-semibold text-white"
        style={{ backgroundColor: BAND_VAR[band] }}
        aria-hidden
      >
        {band}
      </span>
      <span>{label ?? `Band ${band}`}</span>
    </span>
  )
}

export function SuggestionBadge({ value }: { value: Suggestion | null }) {
  if (!value) return <span className="text-muted-foreground">—</span>
  const tone = value === 'REFER' ? 'warn' : 'neutral'
  return <Pill tone={tone}>{SUGGESTION_LABEL[value]}</Pill>
}

export function RecommendationBadge({ value }: { value: RecommendationType | null }) {
  if (!value) return <span className="text-muted-foreground">—</span>
  return <Pill tone={value === 'REQUEST_INFORMATION' ? 'neutral' : 'info'}>{RECOMMENDATION_LABEL[value]}</Pill>
}

export function FlagChips({ flags }: { flags: string[] }) {
  if (!flags.length) return null
  return (
    <span className="inline-flex flex-wrap gap-1">
      {flags.map((f) => (
        <Pill key={f} tone="warn" title={FLAG_HELP[f]}>
          {FLAG_LABEL[f] ?? f}
        </Pill>
      ))}
    </span>
  )
}
