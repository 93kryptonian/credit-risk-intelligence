import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Pencil } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BandBadge, Pill, StatusBadge } from '@/components/badges'
import { OverviewTab } from '@/components/OverviewTab'
import { ErrorState, LoadingBlock } from '@/components/states'
import { HistoryTab } from '@/components/review/HistoryTab'
import { ReviewTab } from '@/components/review/ReviewTab'
import { RiskTab } from '@/components/risk/RiskTab'
import { useAuth } from '@/auth/AuthContext'
import { ApiError, api } from '@/lib/api'
import { date, dateTime, money, pct } from '@/lib/format'

const TABS = ['overview', 'risk', 'review', 'history'] as const
type Tab = (typeof TABS)[number]

export function ApplicationDetailPage() {
  const { id = '' } = useParams()
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const q = useQuery({ queryKey: ['application', id], queryFn: () => api.application(id) })
  const requested = params.get('tab') as Tab | null
  const tab: Tab = requested && TABS.includes(requested) ? requested : 'risk'

  if (q.isLoading) return <LoadingBlock rows={8} />
  if (q.isError) {
    const notFound = q.error instanceof ApiError && q.error.status === 404
    return (
      <>
        <Button variant="ghost" size="sm" render={<Link to="/applications" />}>
          <ArrowLeft /> Applications
        </Button>
        <ErrorState className="mt-4" error={notFound ? new ApiError({ status: 404, code: 'NOT_FOUND', detail: 'This application does not exist.' }) : q.error} onRetry={notFound ? undefined : () => q.refetch()} />
      </>
    )
  }
  const app = q.data!
  const a = app.current_assessment
  const isAnalyst = user?.role === 'analyst'
  const editable = isAnalyst && app.status !== 'RECOMMENDATION_RECORDED' && (app.status !== 'IN_REVIEW' || app.assigned_to_id === user?.id)

  return (
    <>
      <Button variant="ghost" size="sm" className="-ml-2 mb-2" render={<Link to="/applications" />}>
        <ArrowLeft /> Applications
      </Button>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight" data-testid="app-reference">
              {app.reference}
            </h1>
            <StatusBadge status={app.status} />
            {app.synthetic && <Pill tone="neutral">Synthetic demonstration record</Pill>}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {app.applicant.external_ref} · {app.purpose ?? 'No purpose'} · {money(app.form.credit_amount)} requested · submitted {date(app.submitted_at)}
            {app.assigned_to && <> · reviewed by {app.assigned_to}</>}
          </p>
        </div>
        <div className="flex items-center gap-4">
          {a && (
            <div className="text-right text-sm">
              <BandBadge band={a.risk_band} label={a.risk_band_label} />
              <p className="tabular text-muted-foreground">{pct(a.estimated_pd)} · assessed {dateTime(a.created_at)}</p>
            </div>
          )}
          {editable && (
            <Button variant="outline" render={<Link to={`/applications/${app.id}/edit`} />}>
              <Pencil /> Edit details
            </Button>
          )}
        </div>
      </div>

      <Tabs value={tab} onValueChange={(v) => setParams({ tab: String(v) }, { replace: true })}>
        <TabsList className="max-w-full justify-start overflow-x-auto">
          <TabsTrigger value="risk">Risk assessment</TabsTrigger>
          <TabsTrigger value="overview">Applicant and loan</TabsTrigger>
          <TabsTrigger value="review">Review</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
        <TabsContent value="risk" className="pt-3">
          <RiskTab application={app} canReassess={isAnalyst && app.status !== 'RECOMMENDATION_RECORDED'} />
        </TabsContent>
        <TabsContent value="overview" className="pt-3">
          <OverviewTab application={app} />
        </TabsContent>
        <TabsContent value="review" className="pt-3">
          <ReviewTab application={app} />
        </TabsContent>
        <TabsContent value="history" className="pt-3">
          <HistoryTab applicationId={app.id} />
        </TabsContent>
      </Tabs>
    </>
  )
}
