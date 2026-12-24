import { BAND_VAR } from '@/lib/labels'
import { pct } from '@/lib/format'
import type { BandRow } from '@/lib/types'

/** The five risk bands as one scale with the current band marked. */
export function BandScale({ band, bands }: { band: string; bands: Pick<BandRow, 'band' | 'label' | 'pd_max'>[] }) {
  return (
    <div>
      <div className="flex gap-1" role="img" aria-label={`Risk scale. This application is in band ${band}.`}>
        {bands.map((b, i) => {
          const lower = i === 0 ? 0 : bands[i - 1].pd_max
          const current = b.band === band
          return (
            <div key={b.band} className="flex-1">
              <div
                className="flex h-8 items-center justify-center rounded text-xs font-semibold text-white transition-opacity"
                style={{ backgroundColor: BAND_VAR[b.band], opacity: current ? 1 : 0.35, outline: current ? '2px solid var(--foreground)' : undefined, outlineOffset: 1 }}
              >
                {b.band}
              </div>
              <p className="mt-1 text-center text-[11px] leading-tight text-muted-foreground">
                {b.label}
                <br />
                {b.pd_max >= 1 ? `above ${pct(lower, 0)}` : `up to ${pct(b.pd_max, 0)}`}
              </p>
            </div>
          )
        })}
      </div>
    </div>
  )
}
