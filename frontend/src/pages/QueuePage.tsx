import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Card, CardContent } from '@/components/ui/card'
import { BandBadge, FlagChips, SuggestionBadge } from '@/components/badges'
import { NativeSelect } from '@/components/form'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/states'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { date, money, pct, relativeDays } from '@/lib/format'

export function QueuePage() {
  const [params, setParams] = useSearchParams()
  const band = params.get('band') ?? ''
  const flagged = params.get('flagged') === '1'
  const q = useQuery({
    queryKey: ['queue', band, flagged],
    queryFn: () => api.reviewQueue({ risk_band: band ? [band] : undefined, flagged: flagged || undefined, limit: 50 }),
    placeholderData: keepPreviousData,
  })
  const set = (k: string, v: string | null) => {
    const n = new URLSearchParams(params)
    if (v) n.set(k, v)
    else n.delete(k)
    setParams(n, { replace: true })
  }

  return (
    <>
      <PageHeader
        title="Review queue"
        description="Applications waiting for an analyst, in the order the review rules suggest: flagged cases first, then higher estimated risk, then longest waiting."
      />
      <Card>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <NativeSelect aria-label="Risk band" className="w-44" value={band} onChange={(e) => set('band', e.target.value || null)}>
              <option value="">All risk bands</option>
              {['A', 'B', 'C', 'D', 'E'].map((b) => (
                <option key={b} value={b}>
                  Band {b}
                </option>
              ))}
            </NativeSelect>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 rounded border-input" checked={flagged} onChange={(e) => set('flagged', e.target.checked ? '1' : null)} />
              Flagged only
            </label>
            {q.data && (
              <span className="ml-auto text-sm text-muted-foreground" data-testid="queue-count">
                {q.data.total} waiting
              </span>
            )}
          </div>
          {q.isLoading ? (
            <LoadingBlock rows={6} />
          ) : q.isError ? (
            <ErrorState error={q.error} onRetry={() => q.refetch()} />
          ) : q.data!.items.length === 0 ? (
            <EmptyState title="The queue is clear" hint={band || flagged ? 'No waiting applications match these filters.' : 'There are no applications waiting for review.'} />
          ) : (
            <div className="overflow-x-auto">
              <Table data-testid="queue-table">
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-10">#</TableHead>
                    <TableHead>Application</TableHead>
                    <TableHead>Risk</TableHead>
                    <TableHead className="text-right">Default probability</TableHead>
                    <TableHead>Attention</TableHead>
                    <TableHead>System suggestion</TableHead>
                    <TableHead className="text-right">Loan amount</TableHead>
                    <TableHead>Waiting</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {q.data!.items.map((a, i) => (
                    <TableRow key={a.id} data-testid="queue-row">
                      <TableCell className="tabular text-muted-foreground">{q.data!.offset + i + 1}</TableCell>
                      <TableCell>
                        <Link to={`/applications/${a.id}`} className="font-medium text-primary hover:underline">
                          {a.reference}
                        </Link>
                        <div className="text-xs text-muted-foreground">{a.purpose}</div>
                      </TableCell>
                      <TableCell>
                        <BandBadge band={a.risk_band} />
                      </TableCell>
                      <TableCell className="tabular text-right">{pct(a.estimated_pd)}</TableCell>
                      <TableCell>
                        <FlagChips flags={a.review_flags} />
                      </TableCell>
                      <TableCell>
                        <SuggestionBadge value={a.system_suggestion} />
                      </TableCell>
                      <TableCell className="tabular text-right">{money(a.credit_amount)}</TableCell>
                      <TableCell title={date(a.submitted_at)}>{relativeDays(a.submitted_at)}</TableCell>
                      <TableCell className="text-right">
                        <Button size="sm" variant="outline" render={<Link to={`/applications/${a.id}`} />}>
                          Review
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </>
  )
}
