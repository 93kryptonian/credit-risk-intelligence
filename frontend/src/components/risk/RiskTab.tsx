import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { BandBadge, FlagChips, Pill, SuggestionBadge } from '@/components/badges'
import { EmptyState, ErrorState, LoadingBlock, Notice } from '@/components/states'
import { api } from '@/lib/api'
import { dateTime, factorValue, pct } from '@/lib/format'
import { FLAG_HELP, SUGGESTION_LABEL } from '@/lib/labels'
import type { ApplicationDetail, ModelExplanation } from '@/lib/types'
import { cn } from '@/lib/utils'
import { BandScale } from './BandScale'
import { FactorChart } from './FactorChart'

function inN(p: number): string {
  const n = p * 100
  return n < 1 ? `fewer than 1 in 100` : `about ${Math.round(n)} in 100`
}

export function RiskTab({ application, canReassess }: { application: ApplicationDetail; canReassess: boolean }) {
  const a = application.current_assessment
  const queryClient = useQueryClient()
  const [which, setWhich] = useState<'champion' | 'challenger'>('champion')

  const explanation = useQuery({ queryKey: ['explanation', a?.id], queryFn: () => api.explanation(a!.id), enabled: !!a })
  const detail = useQuery({ queryKey: ['assessment', a?.id], queryFn: () => api.assessment(a!.id), enabled: !!a })
  // The band scale comes from the active rule set, which the dashboard summary already carries.
  const dashboard = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard })

  const reassess = useMutation({
    mutationFn: () => api.assess(application.id),
    onSuccess: (r) => {
      queryClient.invalidateQueries()
      toast[r.created ? 'success' : 'info'](r.created ? 'A new assessment was generated.' : 'The assessment is already up to date.')
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'The assessment could not be refreshed.'),
  })

  if (!a) {
    return (
      <EmptyState
        title={application.status === 'SCORING_FAILED' ? 'The risk assessment could not be generated' : 'No risk assessment yet'}
        hint="The history tab shows why. Once the details are corrected, the assessment can be generated again."
        action={
          canReassess ? (
            <Button onClick={() => reassess.mutate()} disabled={reassess.isPending}>
              <RefreshCw /> Generate assessment
            </Button>
          ) : undefined
        }
      />
    )
  }

  const champion = explanation.data?.models.champion
  const challenger = explanation.data?.models.challenger
  const shown: ModelExplanation | undefined = which === 'champion' ? champion : challenger
  const bands = dashboard.data?.risk_distribution
  const differs = a.review_flags.includes('MODELS_DIFFER')

  return (
    <div className="space-y-4">
      {!a.is_current && <Notice title="This is not the current assessment">A newer assessment exists for this application.</Notice>}

      <Card>
        <CardContent className="grid gap-6 lg:grid-cols-[1fr_1.2fr]">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Estimated probability of default</p>
            <p className="tabular mt-1 text-5xl font-semibold tracking-tight" data-testid="estimated-pd">
              {pct(a.estimated_pd)}
            </p>
            <p className="mt-2 text-sm text-muted-foreground">
              In the historical data the model learned from, {inN(a.estimated_pd)} loans with a profile like this ended in default. It describes a pattern in that data, not what will happen to this applicant.
            </p>
            <dl className="mt-4 grid grid-cols-2 gap-4 text-sm">
              <div>
                <dt className="text-muted-foreground">Risk band</dt>
                <dd className="mt-0.5">
                  <BandBadge band={a.risk_band} label={a.risk_band_label} />
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Credit score</dt>
                <dd className="mt-0.5">
                  <span className="tabular font-medium" data-testid="credit-score">
                    {a.credit_score}
                  </span>
                  <span className="ml-1.5 text-xs text-muted-foreground">scorecard points, higher is lower risk</span>
                </dd>
              </div>
              <div className="col-span-2">
                <dt className="text-muted-foreground">System suggestion</dt>
                <dd className="mt-0.5 flex flex-wrap items-center gap-2">
                  <SuggestionBadge value={a.system_suggestion} />
                  <span className="text-xs text-muted-foreground">A suggestion only. An analyst reviews every application.</span>
                </dd>
              </div>
            </dl>
          </div>
          <div className="space-y-4">
            {bands ? <BandScale band={a.risk_band} bands={bands} /> : <LoadingBlock rows={1} />}
            {a.review_flags.length > 0 && (
              <div className="space-y-2 rounded-lg border border-warning-border bg-warning-surface p-3 text-sm text-warning-foreground">
                <p className="font-medium">Needs a closer look</p>
                <FlagChips flags={a.review_flags} />
                <ul className="list-disc space-y-0.5 pl-5">
                  {a.review_flags.map((f) => (
                    <li key={f}>{FLAG_HELP[f] ?? f}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Key risk factors</CardTitle>
          <CardDescription>
            The factors that most raised the estimate, in plain words. They come from the scorecard and never include age or factors computed from age.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {explanation.isLoading ? (
            <LoadingBlock rows={3} />
          ) : explanation.isError ? (
            <ErrorState error={explanation.error} onRetry={() => explanation.refetch()} />
          ) : !champion?.reason_codes?.codes.length ? (
            <p className="text-sm text-muted-foreground" data-testid="no-reasons">
              No eligible factor raised the estimate above a typical applicant, so there are no reasons to list.
            </p>
          ) : (
            <ol className="space-y-3" data-testid="reason-codes">
              {champion.reason_codes.codes.map((rc, i) => (
                <li key={rc.code} className="flex gap-3">
                  <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold">{i + 1}</span>
                  <div>
                    <p className="font-medium">{rc.text}</p>
                    <p className="text-xs text-muted-foreground">
                      {rc.sources.slice(0, 3).map((s) => `${s.label}: ${factorValue(s.value, s.value_kind)}`).join(' · ')}
                      {rc.sources.length > 3 && ` · and ${rc.sources.length - 3} more`}
                    </p>
                  </div>
                  <Pill className="ml-auto h-fit" tone="neutral">
                    {rc.code}
                  </Pill>
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>What raises and lowers the estimate</CardTitle>
              <CardDescription>Every factor the model used, largest first. Grey bars are factors that are never offered as reasons; they still influence the model.</CardDescription>
            </div>
            <div className="inline-flex rounded-lg bg-muted p-0.5 text-sm" role="tablist" aria-label="Model">
              {(['champion', 'challenger'] as const).map((m) => (
                <button
                  key={m}
                  role="tab"
                  aria-selected={which === m}
                  disabled={m === 'challenger' && !challenger}
                  onClick={() => setWhich(m)}
                  className={cn('rounded-md px-3 py-1 transition-colors disabled:opacity-40', which === m ? 'bg-card font-medium shadow-sm' : 'text-muted-foreground')}
                >
                  {m === 'champion' ? 'Primary model' : 'Second opinion'}
                </button>
              ))}
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {explanation.isLoading ? <LoadingBlock rows={6} /> : explanation.isError ? <ErrorState error={explanation.error} /> : shown ? <FactorChart key={which} explanation={shown.explanation} /> : <EmptyState title="No explanation stored" />}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Second opinion</CardTitle>
            <CardDescription>An independent model that cannot change the band or the suggestion. It raises a flag when it disagrees noticeably.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {a.second_opinion_pd == null ? (
              <p className="text-muted-foreground">No second opinion was available for this assessment.</p>
            ) : (
              <>
                <p>
                  Estimated probability of default <span className="tabular font-semibold">{pct(a.second_opinion_pd)}</span>
                  {a.second_opinion_band && (
                    <>
                      {' '}
                      · <BandBadge band={a.second_opinion_band} />
                    </>
                  )}
                </p>
                <p className={cn('text-muted-foreground', differs && 'font-medium text-warning-foreground')}>
                  {differs ? 'The two models place this application in noticeably different bands.' : 'The two models broadly agree.'}
                </p>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>About this assessment</CardTitle>
          </CardHeader>
          <CardContent>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-muted-foreground">Generated</dt>
              <dd>{dateTime(a.created_at)}</dd>
              <dt className="text-muted-foreground">Primary model</dt>
              <dd>{a.champion_model}</dd>
              <dt className="text-muted-foreground">Second opinion</dt>
              <dd>{a.challenger_model ?? '—'}</dd>
              <dt className="text-muted-foreground">Review rules</dt>
              <dd>Version {a.rule_set_version} (illustrative thresholds)</dd>
              <dt className="text-muted-foreground">Information provided</dt>
              <dd>{pct(application.information_provided, 0)}</dd>
              <dt className="text-muted-foreground">Model input completeness</dt>
              <dd>{pct(detail.data?.model_results[0]?.input_completeness ?? a.completeness, 0)}</dd>
            </dl>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button variant="link" className="h-auto p-0" render={<Link to="/models" />}>
                About the models
              </Button>
              {canReassess && (
                <Button variant="outline" size="sm" className="ml-auto" onClick={() => reassess.mutate()} disabled={reassess.isPending}>
                  <RefreshCw /> {reassess.isPending ? 'Checking…' : 'Check for a newer assessment'}
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      <Notice title="Read this before relying on the estimate">
        These models were trained on a public competition dataset and are not validated for real lending decisions. Age and factors computed from age are not offered as reasons, but they still
        influence the estimate: leaving them out of the reasons does not remove their influence. {SUGGESTION_LABEL[a.system_suggestion]} is a suggestion, not a decision.
      </Notice>
    </div>
  )
}
