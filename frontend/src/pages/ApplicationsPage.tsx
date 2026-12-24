import { useEffect, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { FilePlus2, Search } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { ApplicationsTable } from '@/components/ApplicationsTable'
import { NativeSelect } from '@/components/form'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorState, LoadingBlock } from '@/components/states'
import { useAuth } from '@/auth/AuthContext'
import { api } from '@/lib/api'
import { STATUS_LABEL } from '@/lib/labels'

const PAGE = 20
const BANDS = ['A', 'B', 'C', 'D', 'E']

export function ApplicationsPage() {
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const get = (k: string, d = '') => params.get(k) ?? d
  const [search, setSearch] = useState(get('q'))

  const status = get('status')
  const band = get('band')
  const flagged = get('flagged')
  const mine = get('mine') === '1'
  const sort = get('sort', 'submitted_at')
  const direction = get('dir', 'desc') as 'asc' | 'desc'
  const offset = Number(get('offset', '0'))
  const qtext = get('q')

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in patch)) next.delete('offset')
    setParams(next, { replace: true })
  }

  // Debounce the search box into the URL.
  useEffect(() => {
    const id = setTimeout(() => {
      if (search !== qtext) update({ q: search.trim() || null })
    }, 300)
    return () => clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const query = useQuery({
    queryKey: ['applications', { qtext, status, band, flagged, mine, sort, direction, offset }],
    queryFn: () =>
      api.listApplications({
        q: qtext || undefined,
        status: status ? [status] : undefined,
        risk_band: band ? [band] : undefined,
        flagged: flagged === '1' ? true : undefined,
        assigned_to_me: mine || undefined,
        sort,
        direction,
        limit: PAGE,
        offset,
      }),
    placeholderData: keepPreviousData,
  })

  const onSort = (id: string) => update({ sort: id, dir: sort === id && direction === 'desc' ? 'asc' : 'desc' })
  const filtersActive = !!(qtext || status || band || flagged || mine)
  const data = query.data

  return (
    <>
      <PageHeader
        title="Applications"
        description="Every application with its current assessment. Open one to see the applicant, the risk assessment and the review history."
        actions={
          user?.role === 'analyst' && (
            <Button render={<Link to="/applications/new" />}>
              <FilePlus2 /> New application
            </Button>
          )
        }
      />
      <Card>
        <CardContent className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_auto]">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-muted-foreground" />
              <Input
                aria-label="Search by application or applicant reference"
                placeholder="Search APP-… or APL-…"
                className="pl-8"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <NativeSelect aria-label="Status" value={status} onChange={(e) => update({ status: e.target.value })}>
              <option value="">All statuses</option>
              {Object.entries(STATUS_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect aria-label="Risk band" value={band} onChange={(e) => update({ band: e.target.value })}>
              <option value="">All risk bands</option>
              {BANDS.map((b) => (
                <option key={b} value={b}>
                  Band {b}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect aria-label="Attention" value={flagged} onChange={(e) => update({ flagged: e.target.value })}>
              <option value="">Flagged or not</option>
              <option value="1">Flagged only</option>
            </NativeSelect>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={mine} onChange={(e) => update({ mine: e.target.checked ? '1' : null })} className="size-4 rounded border-input" />
              Assigned to me
            </label>
          </div>

          {query.isLoading ? (
            <LoadingBlock rows={8} />
          ) : query.isError ? (
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          ) : data && data.items.length === 0 ? (
            <EmptyState
              title={filtersActive ? 'No applications match these filters' : 'No applications yet'}
              hint={filtersActive ? 'Try removing a filter or searching for a different reference.' : 'Submit an application to generate the first assessment.'}
              action={
                filtersActive ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setSearch('')
                      setParams({}, { replace: true })
                    }}
                  >
                    Clear filters
                  </Button>
                ) : undefined
              }
            />
          ) : (
            data && (
              <>
                <ApplicationsTable items={data.items} sort={{ sort, direction }} onSort={onSort} />
                <div className="flex items-center justify-between text-sm text-muted-foreground">
                  <span data-testid="range">
                    {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}
                  </span>
                  <div className="flex gap-2">
                    <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => update({ offset: String(Math.max(0, offset - PAGE)) })}>
                      Previous
                    </Button>
                    <Button variant="outline" size="sm" disabled={offset + PAGE >= data.total} onClick={() => update({ offset: String(offset + PAGE) })}>
                      Next
                    </Button>
                  </div>
                </div>
              </>
            )
          )}
        </CardContent>
      </Card>
    </>
  )
}
