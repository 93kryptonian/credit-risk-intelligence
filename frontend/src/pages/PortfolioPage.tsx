import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { RiskDistributionChart, TrendChart } from '@/components/charts'
import { NativeSelect } from '@/components/form'
import { PageHeader, Stat } from '@/components/PageHeader'
import { EmptyState, ErrorState, LoadingBlock, Notice } from '@/components/states'
import { api } from '@/lib/api'
import { int, pct } from '@/lib/format'
import { RECOMMENDATION_LABEL } from '@/lib/labels'

function Segments() {
  const [dimension, setDimension] = useState('history')
  const q = useQuery({ queryKey: ['segments', dimension], queryFn: () => api.segments(dimension) })
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>Estimated risk by segment</CardTitle>
            <CardDescription>Average estimated default probability for the assessed applications in each group. Groups with few applications are noisy.</CardDescription>
          </div>
          <NativeSelect aria-label="Segment dimension" className="w-48" value={dimension} onChange={(e) => setDimension(e.target.value)}>
            {(q.data?.available_dimensions ?? [{ key: 'history', label: 'Credit history' }]).map((d) => (
              <option key={d.key} value={d.key}>
                {d.label}
              </option>
            ))}
          </NativeSelect>
        </div>
      </CardHeader>
      <CardContent>
        {q.isLoading ? (
          <LoadingBlock rows={4} />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            <div style={{ height: 240 }} role="img" aria-label="Mean estimated default probability by segment">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={q.data!.segments} layout="vertical" margin={{ left: 16, right: 16 }}>
                  <CartesianGrid horizontal={false} stroke="var(--border)" />
                  <XAxis type="number" tickFormatter={(v: number) => pct(v, 0)} tick={{ fontSize: 12, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="segment" width={90} tick={{ fontSize: 12, fill: 'var(--muted-foreground)' }} axisLine={false} tickLine={false} />
                  <Tooltip formatter={(v) => pct(Number(v))} cursor={{ fill: 'var(--muted)' }} contentStyle={{ fontSize: 12, borderRadius: 6 }} />
                  <Bar dataKey="mean_pd" name="Mean estimated default probability" fill="var(--chart-1)" radius={[0, 3, 3, 0]} maxBarSize={22} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Segment</TableHead>
                  <TableHead className="text-right">Applications</TableHead>
                  <TableHead className="text-right">Mean probability</TableHead>
                  <TableHead className="text-right">Elevated or high</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {q.data!.segments.map((s) => (
                  <TableRow key={s.segment}>
                    <TableCell className="font-medium">{s.segment}</TableCell>
                    <TableCell className="tabular text-right">{int(s.applications)}</TableCell>
                    <TableCell className="tabular text-right">{pct(s.mean_pd)}</TableCell>
                    <TableCell className="tabular text-right">{pct(s.elevated_or_high_share, 0)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export function PortfolioPage() {
  const q = useQuery({ queryKey: ['portfolio'], queryFn: api.portfolio })
  if (q.isLoading) return <><PageHeader title="Portfolio" /><LoadingBlock rows={6} /></>
  if (q.isError) return <><PageHeader title="Portfolio" /><ErrorState error={q.error} onRetry={() => q.refetch()} /></>
  const p = q.data!
  const i = p.indicators
  const o = p.outcomes

  return (
    <>
      <PageHeader title="Portfolio" description="How the assessed applications are distributed, how they change over time and how analysts have responded to the system's suggestions." />
      <Notice tone="info" className="mb-4">
        These figures describe synthetic demonstration applications scored by models trained on a public dataset. They are not business results and not a view of any real portfolio.
      </Notice>
      {i.assessed_applications === 0 ? (
        <EmptyState title="Nothing to analyse yet" hint="Portfolio figures appear once applications have been assessed." />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Assessed applications" value={int(i.assessed_applications)} />
            <Stat label="Average estimated default probability" value={pct(i.mean_estimated_pd)} />
            <Stat label="Elevated or high risk" value={pct(i.elevated_or_high_share, 0)} hint="Bands D and E" />
            <Stat label="Flagged for a closer look" value={pct(i.flagged_share, 0)} />
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Risk distribution</CardTitle>
              </CardHeader>
              <CardContent>
                <RiskDistributionChart rows={p.risk_distribution} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Average estimated default probability by week</CardTitle>
              </CardHeader>
              <CardContent>
                <TrendChart data={p.trends as unknown as Record<string, unknown>[]} x="week_start" y="mean_pd" label="Mean estimated default probability" percent />
              </CardContent>
            </Card>
          </div>

          <div className="mt-4 space-y-4">
            <Segments />
            <Card>
              <CardHeader>
                <CardTitle>Analyst recommendations</CardTitle>
                <CardDescription>How recommendations compare with the system's suggestions. A departure needs a reason and a written justification.</CardDescription>
              </CardHeader>
              <CardContent>
                {o.total_recommendations === 0 ? (
                  <p className="text-sm text-muted-foreground">No recommendations have been recorded yet.</p>
                ) : (
                  <div className="grid gap-6 lg:grid-cols-2">
                    <div>
                      <dl className="grid grid-cols-2 gap-3 text-sm">
                        {o.recommendations.map((r) => (
                          <div key={r.recommendation} className="rounded-md border p-3">
                            <dt className="text-muted-foreground">{RECOMMENDATION_LABEL[r.recommendation]}</dt>
                            <dd className="tabular text-xl font-semibold">{r.count}</dd>
                          </div>
                        ))}
                        <div className="rounded-md border p-3">
                          <dt className="text-muted-foreground">Departures from the suggestion</dt>
                          <dd className="tabular text-xl font-semibold" data-testid="override-count">
                            {o.overrides} <span className="text-sm font-normal text-muted-foreground">({pct(o.override_rate, 0)})</span>
                          </dd>
                        </div>
                      </dl>
                    </div>
                    <div>
                      <p className="mb-2 text-sm font-medium">Reasons given for departures</p>
                      {o.override_reasons.length === 0 ? (
                        <p className="text-sm text-muted-foreground">No departures so far.</p>
                      ) : (
                        <Table>
                          <TableBody>
                            {o.override_reasons.map((r) => (
                              <TableRow key={r.code}>
                                <TableCell>{r.label}</TableCell>
                                <TableCell className="tabular text-right">{r.count}</TableCell>
                              </TableRow>
                            ))}
                          </TableBody>
                        </Table>
                      )}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </>
  )
}
