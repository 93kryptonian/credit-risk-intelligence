import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { BandBadge, FlagChips, StatusBadge } from '@/components/badges'
import { RECOMMENDATION_LABEL } from '@/lib/labels'
import { date, money, pct } from '@/lib/format'
import type { ApplicationListItem } from '@/lib/types'

export interface SortState {
  sort: string
  direction: 'asc' | 'desc'
}

function SortHead({ id, label, sort, onSort, className }: { id: string; label: string; sort?: SortState; onSort?: (s: string) => void; className?: string }) {
  if (!onSort) return <TableHead className={className}>{label}</TableHead>
  const active = sort?.sort === id
  const Icon = !active ? ChevronsUpDown : sort?.direction === 'asc' ? ArrowUp : ArrowDown
  return (
    <TableHead className={className} aria-sort={active ? (sort?.direction === 'asc' ? 'ascending' : 'descending') : 'none'}>
      <button type="button" onClick={() => onSort(id)} className="inline-flex items-center gap-1 font-medium hover:text-foreground">
        {label}
        <Icon className={`size-3.5 ${active ? '' : 'text-muted-foreground/60'}`} />
      </button>
    </TableHead>
  )
}

export function ApplicationsTable({
  items,
  sort,
  onSort,
  compact,
  showAssignee = true,
}: {
  items: ApplicationListItem[]
  sort?: SortState
  onSort?: (s: string) => void
  compact?: boolean
  showAssignee?: boolean
}) {
  return (
    <div className="overflow-x-auto">
      <Table data-testid="applications-table">
        <TableHeader>
          <TableRow>
            <SortHead id="reference" label="Application" sort={sort} onSort={onSort} />
            <TableHead>Purpose</TableHead>
            <SortHead id="credit_amount" label="Loan amount" sort={sort} onSort={onSort} className="text-right" />
            <SortHead id="risk_band" label="Risk" sort={sort} onSort={onSort} />
            <SortHead id="estimated_pd" label="Default probability" sort={sort} onSort={onSort} className="text-right" />
            {!compact && <TableHead>Attention</TableHead>}
            <SortHead id="status" label="Status" sort={sort} onSort={onSort} />
            <SortHead id="submitted_at" label="Submitted" sort={sort} onSort={onSort} />
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((a) => (
            <TableRow key={a.id} data-testid="application-row">
              <TableCell>
                <Link to={`/applications/${a.id}`} className="font-medium text-primary underline-offset-2 hover:underline">
                  {a.reference}
                </Link>
                <div className="text-xs text-muted-foreground">{a.applicant_ref}</div>
              </TableCell>
              <TableCell className="max-w-40 truncate">{a.purpose ?? '—'}</TableCell>
              <TableCell className="tabular text-right">{money(a.credit_amount)}</TableCell>
              <TableCell>
                <BandBadge band={a.risk_band} />
              </TableCell>
              <TableCell className="tabular text-right">{pct(a.estimated_pd)}</TableCell>
              {!compact && (
                <TableCell>
                  <FlagChips flags={a.review_flags} />
                </TableCell>
              )}
              <TableCell>
                <StatusBadge status={a.status} />
                {showAssignee && a.latest_recommendation && (a.status === 'RECOMMENDATION_RECORDED' || a.status === 'INFORMATION_REQUESTED') && (
                  <div className="mt-0.5 text-xs text-muted-foreground">{RECOMMENDATION_LABEL[a.latest_recommendation]}</div>
                )}
                {showAssignee && a.status === 'IN_REVIEW' && a.assigned_to && <div className="mt-0.5 text-xs text-muted-foreground">{a.assigned_to}</div>}
              </TableCell>
              <TableCell className="whitespace-nowrap">{date(a.submitted_at)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
