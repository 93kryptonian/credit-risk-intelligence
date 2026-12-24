import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { pct } from '@/lib/format'
import { BAND_VAR } from '@/lib/labels'
import type { BandRow } from '@/lib/types'

const axis = { fontSize: 12, fill: 'var(--muted-foreground)' }

export function RiskDistributionChart({ rows, height = 220 }: { rows: BandRow[]; height?: number }) {
  const data = rows.map((r) => ({ ...r, name: `${r.band} · ${r.label}` }))
  return (
    <div style={{ height }} role="img" aria-label={`Applications by risk band: ${rows.map((r) => `${r.label} ${r.count}`).join(', ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="band" tick={axis} tickLine={false} axisLine={false} />
          <YAxis allowDecimals={false} tick={axis} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ fill: 'var(--muted)' }}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null
              const r = payload[0].payload as BandRow
              return (
                <div className="rounded-md border bg-popover px-3 py-2 text-xs shadow-sm">
                  <p className="font-medium">
                    {r.band} · {r.label}
                  </p>
                  <p>
                    {r.count} applications ({pct(r.share, 0)})
                  </p>
                  <p>Average estimated default probability {pct(r.mean_pd)}</p>
                </div>
              )
            }}
          />
          <Bar dataKey="count" radius={[3, 3, 0, 0]} maxBarSize={48}>
            {data.map((r) => (
              <Cell key={r.band} fill={BAND_VAR[r.band]} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

export function TrendChart({ data, x, y, label, height = 220, percent }: { data: Record<string, unknown>[]; x: string; y: string; label: string; height?: number; percent?: boolean }) {
  return (
    <div style={{ height }} role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey={x} tick={axis} tickLine={false} axisLine={false} tickFormatter={(v: string) => v.slice(5)} minTickGap={24} />
          <YAxis tick={axis} tickLine={false} axisLine={false} allowDecimals={!!percent} tickFormatter={percent ? (v: number) => pct(v, 0) : undefined} />
          <Tooltip
            formatter={(v) => (percent ? pct(Number(v)) : String(v))}
            labelFormatter={(l) => String(l)}
            contentStyle={{ fontSize: 12, borderRadius: 6, border: '1px solid var(--border)' }}
          />
          <Line type="linear" dataKey={y} stroke="var(--chart-1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} name={label} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
