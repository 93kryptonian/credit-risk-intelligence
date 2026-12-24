import { useQuery } from '@tanstack/react-query'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { BandBadge, Pill } from '@/components/badges'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/states'
import { api } from '@/lib/api'
import { dateTime, pct } from '@/lib/format'
import { EVENT_LABEL, RECOMMENDATION_LABEL } from '@/lib/labels'
import type { RecommendationType, ReviewEvent } from '@/lib/types'
import { cn } from '@/lib/utils'

function Detail({ e }: { e: ReviewEvent }) {
  const d = e.details as Record<string, unknown>
  if (e.event_type === 'ASSESSED') {
    return (
      <p className="text-sm text-muted-foreground">
        Band {String(d.risk_band)}, suggestion {String(d.suggestion ?? '').toLowerCase()}
        {Array.isArray(d.flags) && d.flags.length > 0 && `, flags: ${(d.flags as string[]).join(', ').toLowerCase().replaceAll('_', ' ')}`}
      </p>
    )
  }
  if (e.event_type === 'RECOMMENDATION_RECORDED') {
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{RECOMMENDATION_LABEL[d.recommendation as RecommendationType] ?? String(d.recommendation)}</span>
        {d.is_override === true && <Pill tone="warn">Departs from the suggestion</Pill>}
      </div>
    )
  }
  if (e.event_type === 'DETAILS_UPDATED' && Array.isArray(d.changed_fields)) {
    return <p className="text-sm text-muted-foreground">Changed: {(d.changed_fields as string[]).map((f) => f.replaceAll('_', ' ')).join(', ')}</p>
  }
  if (e.event_type === 'SCORING_FAILED' && typeof d.message === 'string') {
    return <p className="text-sm text-muted-foreground">{d.message}</p>
  }
  return null
}

export function HistoryTab({ applicationId }: { applicationId: string }) {
  const events = useQuery({ queryKey: ['history', applicationId], queryFn: () => api.history(applicationId) })
  const assessments = useQuery({
    queryKey: ['assessments', applicationId],
    queryFn: () => api.assessments(applicationId),
  })

  return (
    <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
      <Card>
        <CardHeader>
          <CardTitle>Review history</CardTitle>
        </CardHeader>
        <CardContent>
          {events.isLoading ? (
            <LoadingBlock rows={5} />
          ) : events.isError ? (
            <ErrorState error={events.error} onRetry={() => events.refetch()} />
          ) : events.data!.length === 0 ? (
            <EmptyState title="No history yet" />
          ) : (
            <ol className="relative space-y-5 border-l pl-5" data-testid="history-list">
              {events.data!.map((e, i) => (
                <li key={e.id} className="relative" data-testid="history-event">
                  <span className={cn('absolute -left-[26px] top-1.5 size-2.5 rounded-full border-2 border-card', i === 0 ? 'bg-primary' : 'bg-muted-foreground/40')} />
                  <p className="text-sm font-medium">{EVENT_LABEL[e.event_type] ?? e.event_type}</p>
                  <p className="text-xs text-muted-foreground">
                    {e.actor ?? 'System'} · {dateTime(e.occurred_at)}
                  </p>
                  <Detail e={e} />
                  {e.note && <p className="mt-1 whitespace-pre-wrap rounded-md bg-muted px-3 py-2 text-sm">{e.note}</p>}
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Assessments</CardTitle>
        </CardHeader>
        <CardContent>
          {assessments.isLoading ? (
            <LoadingBlock rows={2} />
          ) : assessments.isError ? (
            <ErrorState error={assessments.error} onRetry={() => assessments.refetch()} />
          ) : (
            <ul className="space-y-3">
              {assessments.data!.map((x) => (
                <li key={x.id} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <BandBadge band={x.risk_band} label={x.risk_band_label} />
                    {x.is_current ? <Pill tone="info">Current</Pill> : <Pill>Superseded</Pill>}
                  </div>
                  <p className="tabular mt-1">Default probability {pct(x.estimated_pd)}</p>
                  <p className="text-xs text-muted-foreground">
                    {dateTime(x.created_at)} · {x.champion_model} · rules v{x.rule_set_version}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-muted-foreground">Assessments are never overwritten. A new one is generated only when the details, a model or the review rules change.</p>
        </CardContent>
      </Card>
    </div>
  )
}
