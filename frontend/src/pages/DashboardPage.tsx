import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ApplicationsTable } from '@/components/ApplicationsTable'
import { RiskDistributionChart, TrendChart } from '@/components/charts'
import { PageHeader, Stat } from '@/components/PageHeader'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/states'
import { useAuth } from '@/auth/AuthContext'
import { api } from '@/lib/api'
import { date, int, relativeDays } from '@/lib/format'

export function DashboardPage() {
  const { user } = useAuth()
  const q = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard })

  if (q.isLoading) return <><PageHeader title="Dashboard" /><LoadingBlock rows={6} /></>
  if (q.isError) return <><PageHeader title="Dashboard" /><ErrorState error={q.error} onRetry={() => q.refetch()} /></>
  const d = q.data!
  const t = d.totals

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={`Welcome back, ${user?.display_name.split(' ')[0]}. Here is where the review work stands.`}
        actions={
          <Button render={<Link to="/queue" />}>
            Open review queue <ArrowRight />
          </Button>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Total applications" value={int(t.applications)} testId="stat-total" />
        <Stat
          label="Pending review"
          value={int(t.pending_review)}
          hint={d.oldest_waiting_since ? `Oldest waiting ${relativeDays(d.oldest_waiting_since)}` : 'Nothing waiting'}
          testId="stat-pending"
        />
        <Stat label="In review" value={int(t.in_review)} hint={`${int(t.information_requested)} awaiting information`} testId="stat-in-review" />
        <Stat label="Assessments completed" value={int(t.completed_assessments)} hint={`${int(t.completed_reviews)} with a recommendation`} testId="stat-assessed" />
      </div>

      {t.applications === 0 ? (
        <EmptyState className="mt-6" title="No applications yet" hint="Submit an application to generate the first risk assessment." />
      ) : (
        <>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Risk distribution</CardTitle>
              </CardHeader>
              <CardContent>
                <RiskDistributionChart rows={d.risk_distribution} />
                <p className="mt-2 text-xs text-muted-foreground">Applications by risk band, from the current assessment of each. Band limits are illustrative.</p>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Applications received, last 30 days</CardTitle>
              </CardHeader>
              <CardContent>
                <TrendChart data={d.trend as unknown as Record<string, unknown>[]} x="date" y="applications" label="Applications per day" />
              </CardContent>
            </Card>
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-[2fr_1fr]">
            <Card>
              <CardHeader>
                <CardTitle>Recent applications</CardTitle>
              </CardHeader>
              <CardContent>
                <ApplicationsTable items={d.recent_applications} compact />
                <div className="mt-3 text-right">
                  <Button variant="link" render={<Link to="/applications" />}>
                    View all applications
                  </Button>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <AlertTriangle className="size-4 text-warning-foreground" /> Needs attention
                </CardTitle>
              </CardHeader>
              <CardContent>
                {d.attention.length === 0 ? (
                  <p className="text-sm text-muted-foreground">Nothing is flagged right now.</p>
                ) : (
                  <ul className="divide-y" data-testid="attention-list">
                    {d.attention.map((a) => (
                      <li key={a.id} className="py-2.5 first:pt-0 last:pb-0">
                        <Link to={`/applications/${a.id}`} className="font-medium text-primary hover:underline">
                          {a.reference}
                        </Link>
                        <p className="text-sm text-muted-foreground">{a.message}</p>
                        <p className="text-xs text-muted-foreground">Submitted {date(a.since)}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </>
  )
}
