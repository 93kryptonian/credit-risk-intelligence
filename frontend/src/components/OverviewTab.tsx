import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Notice } from '@/components/states'
import { factorValue, money, pct } from '@/lib/format'
import type { ApplicationDetail } from '@/lib/types'

function Rows({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="tabular text-right font-medium sm:text-left">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}

const years = (v: number | null | undefined) => (v == null ? 'Not provided' : `${v} years`)
const score = (v: number | null | undefined) => (v == null ? 'Not provided' : v.toFixed(2))

export function OverviewTab({ application }: { application: ApplicationDetail }) {
  const f = application.form
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Applicant</CardTitle>
          <CardDescription>
            {application.applicant.external_ref} · {application.synthetic ? 'synthetic demonstration record' : 'record'}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Rows
            rows={[
              ['Age', f.age_years != null ? `${f.age_years} years` : '—'],
              ['Employment', f.employment === 'employed' ? 'Employed' : f.employment ? 'Not currently employed' : '—'],
              ['Time in current employment', f.employment === 'employed' ? years(f.years_employed) : 'Not applicable'],
              ['Children', f.children],
              ['People in household', f.household_size],
              ['Area rating', f.region_rating ? `${f.region_rating} of 3 (1 is best)` : '—'],
              ['Time at current address', years(f.years_at_address)],
              ['Time since ID was issued', years(f.years_since_id_issued)],
              ['Time since phone number changed', years(f.years_since_phone_change)],
              ['Owns a car', f.own_car_age == null ? 'Not provided' : `Yes, ${f.own_car_age} years old`],
            ]}
          />
        </CardContent>
      </Card>

      <div className="space-y-4">
        <Card>
          <CardHeader>
            <CardTitle>Income and loan</CardTitle>
          </CardHeader>
          <CardContent>
            <Rows
              rows={[
                ['Annual income', money(f.annual_income)],
                ['Loan amount requested', money(f.credit_amount)],
                ['Instalment per period', money(f.annuity)],
                ['Price of goods financed', f.goods_price == null ? 'Not provided' : money(f.goods_price)],
                ['Purpose', application.purpose],
                ['Product', application.product === 'CASH_LOAN' ? 'Cash loan' : application.product],
              ]}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>External credit scores</CardTitle>
          </CardHeader>
          <CardContent>
            <Rows rows={[['Score 1', score(f.external_score_1)], ['Score 2', score(f.external_score_2)], ['Score 3', score(f.external_score_3)]]} />
          </CardContent>
        </Card>
      </div>

      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle>Credit history</CardTitle>
          <CardDescription>
            {application.history_source?.startsWith('demo_profile:') ? 'Synthetic demonstration history. ' : ''}
            {application.history_as_of ? `As of ${new Date(application.history_as_of).toLocaleDateString('en-GB')}.` : ''}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {application.history_summary.available ? (
            <dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3" data-testid="history-summary">
              {application.history_summary.items.map((i) => (
                <div key={i.label} className="flex justify-between gap-3 border-b py-1.5">
                  <dt className="text-muted-foreground">{i.label}</dt>
                  <dd className="tabular font-medium">{factorValue(i.value, i.value_kind)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">No credit history is available for this applicant.</p>
          )}
        </CardContent>
      </Card>

      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle>Information provided</CardTitle>
          <CardDescription>{pct(application.information_provided, 0)} of the optional information was supplied.</CardDescription>
        </CardHeader>
        <CardContent>
          {application.missing_information.length === 0 ? (
            <p className="text-sm text-muted-foreground">Nothing is missing.</p>
          ) : (
            <Notice tone="info" title="Missing">
              <ul className="list-disc pl-5">
                {application.missing_information.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </Notice>
          )}
          <p className="mt-3 text-xs text-muted-foreground">
            Details this form does not collect take neutral demonstration defaults, such as a mobile phone being provided and no address mismatches.
          </p>
        </CardContent>
      </Card>
    </div>
  )
}
