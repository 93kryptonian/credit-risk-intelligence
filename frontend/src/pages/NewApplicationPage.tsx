import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { z } from 'zod'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Field, NativeSelect } from '@/components/form'
import { PageHeader } from '@/components/PageHeader'
import { ErrorState, LoadingBlock, Notice } from '@/components/states'
import { ApiError, api } from '@/lib/api'
import { PURPOSES } from '@/lib/labels'
import type { ApplicationDetail, ApplicationForm } from '@/lib/types'
import { cn } from '@/lib/utils'

/** The form edits strings; the schema turns them into the typed payload and produces the messages. */
const required = (label: string, min: number, max: number, opts: { int?: boolean; gt?: boolean } = {}) =>
  z.preprocess(
    (v) => (v === '' || v == null ? undefined : Number(v)),
    z
      .number({ error: `Enter ${label}` })
      .refine((n) => !opts.int || Number.isInteger(n), 'Enter a whole number')
      .refine((n) => (opts.gt ? n > min : n >= min), opts.gt ? `Must be greater than ${min}` : `Must be at least ${min}`)
      .refine((n) => n <= max, `Must be at most ${max.toLocaleString('en-US')}`),
  )

const optional = (min: number, max: number) =>
  z.preprocess(
    (v) => (v === '' || v == null ? null : Number(v)),
    z
      .number({ error: 'Enter a number' })
      .min(min, `Must be at least ${min}`)
      .max(max, `Must be at most ${max}`)
      .nullable(),
  )

const schema = z
  .object({
    purpose: z.enum(PURPOSES as [string, ...string[]], { error: 'Choose a purpose' }),
    credit_amount: required('the loan amount', 0, 10_000_000, { gt: true }),
    annuity: required('the instalment', 0, 1_000_000, { gt: true }),
    goods_price: z.preprocess((v) => (v === '' || v == null ? null : Number(v)), z.number({ error: 'Enter a number' }).gt(0, 'Must be greater than 0').max(10_000_000).nullable()),
    annual_income: required('the annual income', 0, 500_000_000, { gt: true }),
    age_years: required('the age', 18, 80, { int: true }),
    employment: z.enum(['employed', 'not_employed']),
    years_employed: optional(0, 60),
    children: required('the number of children', 0, 12, { int: true }),
    household_size: required('the household size', 1, 15, { int: true }),
    region_rating: z.preprocess((v) => Number(v), z.union([z.literal(1), z.literal(2), z.literal(3)])),
    years_at_address: required('the time at the address', 0, 60),
    years_since_id_issued: required('the time since the ID was issued', 0, 30),
    years_since_phone_change: optional(0, 20),
    own_car_age: optional(0, 60),
    external_score_1: optional(0, 1),
    external_score_2: optional(0, 1),
    external_score_3: optional(0, 1),
  })
  .superRefine((v, ctx) => {
    if (v.employment === 'employed' && v.years_employed == null) {
      ctx.addIssue({ code: 'custom', path: ['years_employed'], message: 'Enter how long the applicant has been employed' })
    }
    if (v.household_size < v.children + 1) {
      ctx.addIssue({ code: 'custom', path: ['household_size'], message: 'Must be at least the number of children plus one adult' })
    }
    if (v.employment === 'employed' && v.years_employed != null && v.age_years - v.years_employed < 14) {
      ctx.addIssue({ code: 'custom', path: ['years_employed'], message: "Cannot be longer than the applicant's working life" })
    }
  })

type Raw = Record<keyof ApplicationForm, string>

const EMPTY: Raw = {
  purpose: '',
  credit_amount: '',
  annuity: '',
  goods_price: '',
  annual_income: '',
  age_years: '',
  employment: 'employed',
  years_employed: '',
  children: '0',
  household_size: '1',
  region_rating: '2',
  years_at_address: '5',
  years_since_id_issued: '5',
  years_since_phone_change: '',
  own_car_age: '',
  external_score_1: '',
  external_score_2: '',
  external_score_3: '',
}

const EXAMPLE: Raw = {
  purpose: 'Home improvement',
  credit_amount: '300000',
  annuity: '15000',
  goods_price: '280000',
  annual_income: '180000',
  age_years: '38',
  employment: 'employed',
  years_employed: '6',
  children: '1',
  household_size: '3',
  region_rating: '2',
  years_at_address: '7',
  years_since_id_issued: '4',
  years_since_phone_change: '2.5',
  own_car_age: '',
  external_score_1: '0.62',
  external_score_2: '0.58',
  external_score_3: '0.55',
}

export function NewApplicationPage() {
  return <ApplicationFormScreen />
}

const toRaw = (form: Partial<ApplicationForm>): Raw =>
  Object.fromEntries((Object.keys(EMPTY) as (keyof ApplicationForm)[]).map((k) => [k, form[k] == null ? '' : String(form[k])])) as Raw

/** The form for a new application, or (when ``application`` is given) for correcting an existing one. */
export function ApplicationFormScreen({ application }: { application?: ApplicationDetail }) {
  const editing = !!application
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [raw, setRaw] = useState<Raw>(application ? toRaw(application.form) : EMPTY)
  const [profile, setProfile] = useState<string>(application?.history_source?.replace('demo_profile:', '') ?? 'established_clean')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const profiles = useQuery({ queryKey: ['history-profiles'], queryFn: api.historyProfiles })

  const set = (k: keyof ApplicationForm) => (e: { target: { value: string } }) => {
    setRaw((r) => ({ ...r, [k]: e.target.value }))
    if (errors[k]) setErrors((x) => ({ ...x, [k]: '' }))
  }

  const submit = useMutation({
    mutationFn: (form: ApplicationForm) =>
      application
        ? api.updateDetails(application.id, { form, history_profile_key: profile, reason: reason.trim() })
        : api.submit({ form, history_profile_key: profile }),
    onSuccess: (res) => {
      queryClient.invalidateQueries()
      if (res.scoring === 'completed') toast.success(editing ? `Details updated and ${res.application.reference} reassessed` : `Application ${res.application.reference} submitted and assessed`)
      else toast.warning(`Application ${res.application.reference} saved, but the assessment failed`)
      navigate(`/applications/${res.application.id}`)
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 422) {
        const mapped: Record<string, string> = {}
        const loose: string[] = []
        for (const e of err.fieldErrors) {
          const field = e.field.replace(/^form\./, '')
          if (field in EMPTY || field === 'reason') mapped[field] = e.message
          else loose.push(e.message.replace(/^Value error, /, ''))
        }
        setErrors(mapped)
        setFormError(loose.join(' ') || 'Some values are missing or invalid.')
      } else setFormError(err instanceof ApiError ? err.message : 'The application could not be submitted.')
    },
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    setFormError(null)
    const parsed = schema.safeParse(raw)
    if (!parsed.success) {
      const next: Record<string, string> = {}
      for (const issue of parsed.error.issues) {
        const key = String(issue.path[0] ?? '')
        if (key && !next[key]) next[key] = issue.message
      }
      setErrors(next)
      setFormError('Please correct the highlighted fields.')
      const first = Object.keys(next)[0]
      if (first) document.getElementById(first)?.focus()
      return
    }
    if (editing && reason.trim().length < 3) {
      setErrors({ reason: 'Say why the details are being changed (at least 3 characters).' })
      setFormError('Please correct the highlighted fields.')
      document.getElementById('reason')?.focus()
      return
    }
    setErrors({})
    const v = parsed.data
    submit.mutate({
      ...v,
      years_employed: v.employment === 'employed' ? v.years_employed : null,
    } as ApplicationForm)
  }

  const num = (k: keyof ApplicationForm, props: React.ComponentProps<typeof Input> = {}) => (
    <Input id={k} inputMode="decimal" value={raw[k]} onChange={set(k)} aria-invalid={!!errors[k]} aria-describedby={errors[k] ? `${k}-error` : undefined} {...props} />
  )
  const employed = raw.employment === 'employed'

  return (
    <>
      <PageHeader
        title={editing ? `Edit ${application!.reference}` : 'New application'}
        description={
          editing
            ? 'Correct the details. The risk assessment is generated again for the new details; the earlier assessment stays in the history.'
            : 'Enter what the applicant has told you. The system adds the credit history you choose below, then generates the risk assessment and places the application in the review queue.'
        }
        actions={
          !editing && (
            <Button type="button" variant="outline" onClick={() => { setRaw(EXAMPLE); setErrors({}); setFormError(null) }}>
              Fill with example
            </Button>
          )
        }
      />
      <form onSubmit={onSubmit} noValidate className="space-y-4" aria-label="New application">
        {formError && (
          <div role="alert" className="rounded-lg border border-destructive/25 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle>Loan</CardTitle>
            <CardDescription>Amounts are in the lender's currency.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Purpose" htmlFor="purpose" error={errors.purpose}>
              <NativeSelect id="purpose" value={raw.purpose} onChange={set('purpose')} aria-invalid={!!errors.purpose}>
                <option value="">Choose…</option>
                {PURPOSES.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Loan amount" htmlFor="credit_amount" error={errors.credit_amount}>
              {num('credit_amount')}
            </Field>
            <Field label="Instalment per period" htmlFor="annuity" error={errors.annuity}>
              {num('annuity')}
            </Field>
            <Field label="Price of goods financed" htmlFor="goods_price" optional error={errors.goods_price}>
              {num('goods_price')}
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Applicant</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Age (years)" htmlFor="age_years" error={errors.age_years}>
              {num('age_years')}
            </Field>
            <Field label="Annual income" htmlFor="annual_income" error={errors.annual_income}>
              {num('annual_income')}
            </Field>
            <Field label="Employment" htmlFor="employment">
              <NativeSelect id="employment" value={raw.employment} onChange={set('employment')}>
                <option value="employed">Employed</option>
                <option value="not_employed">Not currently employed</option>
              </NativeSelect>
            </Field>
            <Field label="Years in current employment" htmlFor="years_employed" error={errors.years_employed}>
              {num('years_employed', { disabled: !employed, placeholder: employed ? '' : 'Not applicable' })}
            </Field>
            <Field label="Children" htmlFor="children" error={errors.children}>
              {num('children')}
            </Field>
            <Field label="People in household" htmlFor="household_size" error={errors.household_size}>
              {num('household_size')}
            </Field>
            <Field label="Area rating" htmlFor="region_rating" hint="1 is the best-rated area. Used by the models; never offered as a reason.">
              <NativeSelect id="region_rating" value={raw.region_rating} onChange={set('region_rating')}>
                <option value="1">1 · Best</option>
                <option value="2">2 · Middle</option>
                <option value="3">3 · Lowest</option>
              </NativeSelect>
            </Field>
            <Field label="Years at current address" htmlFor="years_at_address" error={errors.years_at_address}>
              {num('years_at_address')}
            </Field>
            <Field label="Years since ID was issued" htmlFor="years_since_id_issued" error={errors.years_since_id_issued}>
              {num('years_since_id_issued')}
            </Field>
            <Field label="Years since phone number changed" htmlFor="years_since_phone_change" optional error={errors.years_since_phone_change}>
              {num('years_since_phone_change')}
            </Field>
            <Field label="Age of own car (years)" htmlFor="own_car_age" optional error={errors.own_car_age}>
              {num('own_car_age')}
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>External credit scores</CardTitle>
            <CardDescription>From other credit agencies, between 0 and 1, higher is better. Leave blank when not available; the assessment will note what is missing.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-3">
            <Field label="Score 1" htmlFor="external_score_1" optional error={errors.external_score_1}>
              {num('external_score_1')}
            </Field>
            <Field label="Score 2" htmlFor="external_score_2" optional error={errors.external_score_2}>
              {num('external_score_2')}
            </Field>
            <Field label="Score 3" htmlFor="external_score_3" optional error={errors.external_score_3}>
              {num('external_score_3')}
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Credit history</CardTitle>
            <CardDescription>
              Analysts do not type in credit-bureau records. For this demonstration, choose a synthetic history profile to attach to the application.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {profiles.isLoading ? (
              <LoadingBlock rows={2} />
            ) : profiles.isError ? (
              <ErrorState error={profiles.error} onRetry={() => profiles.refetch()} />
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" role="radiogroup" aria-label="Credit history profile">
                {profiles.data!.map((p) => (
                  <label
                    key={p.profile_key}
                    className={cn(
                      'cursor-pointer rounded-lg border p-3 text-sm transition-colors hover:bg-muted/60',
                      profile === p.profile_key && 'border-primary bg-accent ring-1 ring-primary/30',
                    )}
                  >
                    <input type="radio" name="history_profile" className="sr-only" checked={profile === p.profile_key} onChange={() => setProfile(p.profile_key)} />
                    <span className="block font-medium">{p.label}</span>
                    <span className="mt-1 block text-muted-foreground">{p.description}</span>
                  </label>
                ))}
              </div>
            )}
            <Notice tone="info" className="mt-4">
              Details the form does not collect take neutral demonstration defaults, and the credit history is synthetic. Scores for these applications are illustrative.
            </Notice>
          </CardContent>
        </Card>

        {editing && (
          <Card>
            <CardHeader>
              <CardTitle>Reason for the change</CardTitle>
              <CardDescription>Kept in the review history.</CardDescription>
            </CardHeader>
            <CardContent>
              <Field label="Reason" htmlFor="reason" error={errors.reason}>
                <Textarea id="reason" rows={2} value={reason} onChange={(e) => { setReason(e.target.value); setErrors((x) => ({ ...x, reason: '' })) }} aria-invalid={!!errors.reason} />
              </Field>
            </CardContent>
          </Card>
        )}

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => navigate(editing ? `/applications/${application!.id}` : '/applications')}>
            Cancel
          </Button>
          <Button type="submit" disabled={submit.isPending}>
            {submit.isPending ? 'Scoring…' : editing ? 'Save changes and reassess' : 'Submit for assessment'}
          </Button>
        </div>
      </form>
    </>
  )
}
