import { useQuery } from '@tanstack/react-query'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Pill } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { ErrorState, LoadingBlock, Notice } from '@/components/states'
import { api } from '@/lib/api'
import { date, int, pct } from '@/lib/format'
import type { ModelOut } from '@/lib/types'

const ci = (m?: { estimate: number; ci_low: number; ci_high: number }, digits = 3) =>
  m ? `${m.estimate.toFixed(digits)} (${m.ci_low.toFixed(digits)} to ${m.ci_high.toFixed(digits)})` : '—'

function ModelCard({ m }: { m: ModelOut }) {
  const d = m.description
  const disc = m.offline_metrics.discrimination
  const q = m.offline_metrics.calibrated_probability_quality
  return (
    <Card data-testid={`model-${m.role}`}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>{m.display_name}</CardTitle>
          <Pill tone={m.role === 'champion' ? 'info' : 'neutral'}>{m.role === 'champion' ? 'Primary model' : 'Second opinion'}</Pill>
        </div>
        <CardDescription>
          {m.model_id} {m.version} · trained {date(d.trained_at)} · {int(d.input_count)} inputs · input contract {m.contract_version}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5 text-sm">
        <p>{d.purpose}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <p className="font-medium">How it works</p>
            <p className="text-muted-foreground">{d.methodology}</p>
          </div>
          <div>
            <p className="font-medium">How the factors are explained</p>
            <p className="text-muted-foreground">{d.explanation_method}</p>
          </div>
        </div>

        <div>
          <p className="font-medium">Measured offline</p>
          <p className="mb-2 text-xs text-muted-foreground">{m.offline_metrics.label}</p>
          <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-md border p-3">
              <dt className="text-muted-foreground">Ranking quality (AUC)</dt>
              <dd className="tabular font-semibold">
                {disc ? `${disc.holdout_auc.toFixed(3)}` : '—'}
                {disc && <span className="ml-1 text-xs font-normal text-muted-foreground">({disc.holdout_auc_ci[0].toFixed(3)} to {disc.holdout_auc_ci[1].toFixed(3)})</span>}
              </dd>
            </div>
            <div className="rounded-md border p-3">
              <dt className="text-muted-foreground">Calibration slope (1 is ideal)</dt>
              <dd className="tabular font-semibold">{ci(q?.cal_slope)}</dd>
            </div>
            <div className="rounded-md border p-3">
              <dt className="text-muted-foreground">Expected calibration error</dt>
              <dd className="tabular font-semibold">{ci(q?.ece, 4)}</dd>
            </div>
            <div className="rounded-md border p-3">
              <dt className="text-muted-foreground">Brier score</dt>
              <dd className="tabular font-semibold">{ci(q?.brier, 4)}</dd>
            </div>
            <div className="rounded-md border p-3">
              <dt className="text-muted-foreground">Average predicted vs observed rate</dt>
              <dd className="tabular font-semibold">
                {q ? `${pct(q.mean_pd.estimate, 2)} vs ${pct(q.observed_rate.estimate, 2)}` : '—'}
              </dd>
            </div>
          </dl>
        </div>

        {m.offline_metrics.ranking_at_review_capacity && (
          <div>
            <p className="font-medium">If analysts reviewed only the highest-risk share of applications</p>
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Review capacity</TableHead>
                    <TableHead className="text-right">Defaults caught</TableHead>
                    <TableHead className="text-right">Precision</TableHead>
                    <TableHead className="text-right">Lift over average</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {m.offline_metrics.ranking_at_review_capacity.map((r) => (
                    <TableRow key={r.review_capacity}>
                      <TableCell>{r.review_capacity}</TableCell>
                      <TableCell className="tabular text-right">{pct(r.recall, 0)}</TableCell>
                      <TableCell className="tabular text-right">{pct(r.precision, 0)}</TableCell>
                      <TableCell className="tabular text-right">{r.lift_vs_base_rate.toFixed(1)}×</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </div>
        )}

        <div>
          <p className="font-medium">Training data</p>
          <p className="text-muted-foreground">
            {d.training_data.dataset}. {int(d.training_data.training_rows)} applicants for training, {int(d.training_data.holdout_rows)} held out for evaluation (default rate {pct(d.training_data.default_rate_holdout, 1)}).
          </p>
        </div>

        <details>
          <summary className="cursor-pointer font-medium">Verification details</summary>
          <p className="mt-1 break-all text-xs text-muted-foreground">Bundle manifest SHA-256: {m.manifest_sha256}</p>
        </details>
      </CardContent>
    </Card>
  )
}

export function ModelsPage() {
  const q = useQuery({ queryKey: ['models'], queryFn: api.models })
  if (q.isLoading) return <><PageHeader title="About the models" /><LoadingBlock rows={6} /></>
  if (q.isError) return <><PageHeader title="About the models" /><ErrorState error={q.error} onRetry={() => q.refetch()} /></>
  const models = [...q.data!].filter((m) => m.active).sort((a, b) => (a.role === 'champion' ? -1 : 1) - (b.role === 'champion' ? -1 : 1))
  const common = models.length ? models[0].description.limitations.filter((l) => models.every((m) => m.description.limitations.includes(l))) : []
  const own = (m: ModelOut) => m.description.limitations.filter((l) => !common.includes(l))
  const sensitive = models[0]?.description.sensitive_features
  const barredProtected = Array.from(new Set(models.flatMap((m) => m.description.sensitive_features?.barred_protected ?? [])))
  const barredPending = Array.from(new Set(models.flatMap((m) => m.description.sensitive_features?.barred_pending ?? [])))

  return (
    <>
      <PageHeader title="About the models" description="What produces the estimates, how well it measured up on historical data, and what it cannot tell you." />
      <Notice title="Not validated for real lending" className="mb-4">
        Both models were trained on a public competition dataset. They have not been validated on any real lending portfolio, and no out-of-time validation, fairness audit or regulatory review has been carried out. Treat every estimate as
        an illustration.
      </Notice>

      <div className="space-y-4">
        {models.map((m) => (
          <ModelCard key={m.id} m={m} />
        ))}

        <Card>
          <CardHeader>
            <CardTitle>Limitations</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-4 text-sm" data-testid="limitations">
              <div>
                <p className="mb-1 font-medium">Both models</p>
                <ul className="list-disc space-y-1.5 pl-5">
                  {common.map((l) => (
                    <li key={l}>{l}</li>
                  ))}
                </ul>
              </div>
              {models.map(
                (m) =>
                  own(m).length > 0 && (
                    <div key={m.id}>
                      <p className="mb-1 font-medium">{m.role === 'champion' ? 'Primary model' : 'Second opinion'}</p>
                      <ul className="list-disc space-y-1.5 pl-5">
                        {own(m).map((l) => (
                          <li key={l}>{l}</li>
                        ))}
                      </ul>
                    </div>
                  ),
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Factors barred from reason codes</CardTitle>
            <CardDescription>{sensitive?.note}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p>
              Age and factors computed from age are never offered as reasons. Other factors that could act as proxies for sensitive characteristics are barred until they have been reviewed. Barred factors stay visible in the full explanation,
              marked “Not used as a reason”. Barring a factor from reasons does not remove its influence on the estimate.
            </p>
            {barredProtected.length > 0 && (
              <p>
                <span className="font-medium">Barred (age-related): </span>
                <span className="text-muted-foreground">{barredProtected.join(', ')}</span>
              </p>
            )}
            <details>
              <summary className="cursor-pointer font-medium">Barred pending review ({barredPending.length})</summary>
              <p className="mt-1 text-muted-foreground">{barredPending.join(', ')}</p>
            </details>
          </CardContent>
        </Card>
      </div>
    </>
  )
}
