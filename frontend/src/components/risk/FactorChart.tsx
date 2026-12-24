import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Pill } from '@/components/badges'
import { factorValue } from '@/lib/format'
import type { Contribution, ExplanationBody } from '@/lib/types'
import { cn } from '@/lib/utils'

const TOP = 12

/**
 * Diverging bars: factors that lower the estimate extend left, factors that raise it extend right.
 * Factors that are barred from reason codes stay in the chart, in grey, and say so in words.
 */
export function FactorChart({ explanation }: { explanation: ExplanationBody }) {
  const [all, setAll] = useState(false)
  const ranked = explanation.contributions
    .filter((c) => c.amount !== 0)
    .slice()
    .sort((a, b) => Math.abs(b.amount) - Math.abs(a.amount))
  const rows = all ? ranked : ranked.slice(0, TOP)
  const max = Math.max(...ranked.map((c) => Math.abs(c.amount)), 1e-9)
  const unit = explanation.unit === 'points' ? 'points' : 'log-odds'
  const barred = ranked.filter((c) => !c.reason_eligible).length
  const fmt = (c: Contribution) => {
    const v = Math.abs(c.amount)
    return explanation.unit === 'points' ? v.toFixed(0) : v.toFixed(3)
  }

  return (
    <div>
      <div className="mb-2 flex items-center justify-between text-xs text-muted-foreground">
        <span className="font-medium text-factor-lowers">← Lowers the estimated risk</span>
        <span className="font-medium text-factor-raises">Raises the estimated risk →</span>
      </div>
      <ul className="divide-y rounded-lg border" data-testid="factor-chart">
        {rows.map((c) => {
          const raises = c.direction === 'raises_risk'
          const width = `${(Math.abs(c.amount) / max) * 38}%`
          const colour = !c.reason_eligible ? 'var(--factor-barred)' : raises ? 'var(--factor-raises)' : 'var(--factor-lowers)'
          return (
            <li key={c.feature} className="grid grid-cols-1 items-center gap-1 px-3 py-2 text-sm sm:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] sm:gap-3" data-barred={!c.reason_eligible}>
              <div className="min-w-0">
                <p className="font-medium sm:truncate" title={c.label}>
                  {c.label}
                </p>
                <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                  <span>{factorValue(c.value, c.value_kind)}</span>
                  {!c.reason_eligible && (
                    <Pill tone="neutral" title="This factor is shown for transparency. It is never offered as a reason for an adverse outcome.">
                      Not used as a reason
                    </Pill>
                  )}
                </p>
              </div>
              <div className="relative h-5" role="img" aria-label={`${c.label}: ${raises ? 'raises' : 'lowers'} the estimate by ${fmt(c)} ${unit}`}>
                <div className="absolute inset-y-0 left-1/2 w-px bg-border" />
                <div
                  className={cn('absolute inset-y-0.5 rounded-sm', !c.reason_eligible && 'opacity-80')}
                  style={{
                    width,
                    backgroundColor: colour,
                    ...(raises ? { left: '50%' } : { right: '50%' }),
                    ...(!c.reason_eligible ? { backgroundImage: 'repeating-linear-gradient(135deg, transparent 0 4px, rgb(255 255 255 / 0.55) 4px 6px)' } : {}),
                  }}
                />
                <span className={cn('tabular absolute top-0.5 text-xs text-muted-foreground', raises ? 'left-[calc(50%+4px)]' : 'right-[calc(50%+4px)]')} style={{ marginLeft: raises ? width : undefined, marginRight: raises ? undefined : width }}>
                  {raises ? '+' : '−'}
                  {fmt(c)}
                </span>
              </div>
            </li>
          )
        })}
      </ul>
      <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
        <span>
          {barred > 0 && `${barred} of ${ranked.length} factors are barred from reasons (grey). `}
          {explanation.unit === 'points'
            ? 'Scorecard points compared with a typical applicant. They are not percentages.'
            : 'Contribution in log-odds of the model’s raw output. They are not percentages.'}
        </span>
        {ranked.length > TOP && (
          <Button variant="ghost" size="xs" onClick={() => setAll((v) => !v)}>
            {all ? 'Show fewer' : `Show all ${ranked.length} factors`}
          </Button>
        )}
      </div>
    </div>
  )
}
