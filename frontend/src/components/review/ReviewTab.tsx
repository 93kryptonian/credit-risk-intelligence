import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Field, NativeSelect } from '@/components/form'
import { Pill, RecommendationBadge, SuggestionBadge } from '@/components/badges'
import { LoadingBlock, Notice } from '@/components/states'
import { useAuth } from '@/auth/AuthContext'
import { ApiError, api } from '@/lib/api'
import { dateTime } from '@/lib/format'
import { RECOMMENDATION_LABEL } from '@/lib/labels'
import type { ApplicationDetail, RecommendationType } from '@/lib/types'
import { cn } from '@/lib/utils'

const OPTIONS: { value: RecommendationType; help: string }[] = [
  { value: 'APPROVE', help: 'Recommend that the loan is approved.' },
  { value: 'DECLINE', help: 'Recommend that the loan is declined.' },
  { value: 'REQUEST_INFORMATION', help: 'Ask the applicant for more information. The application waits for new details.' },
]

const isOverride = (suggestion: string, rec: RecommendationType) =>
  (suggestion === 'APPROVE' && rec === 'DECLINE') || (suggestion === 'DECLINE' && rec === 'APPROVE')

function messageOf(e: unknown): string {
  return e instanceof ApiError ? e.message : 'Something went wrong. Please try again.'
}

export function ReviewTab({ application }: { application: ApplicationDetail }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries()

  const a = application.current_assessment
  const isAnalyst = user?.role === 'analyst'
  const mine = application.assigned_to_id === user?.id
  const inReview = application.status === 'IN_REVIEW'

  const take = useMutation({
    mutationFn: () => api.take(application.id),
    onSuccess: () => { refresh(); toast.success('You are now reviewing this application.') },
    onError: (e) => toast.error(messageOf(e)),
  })
  const release = useMutation({
    mutationFn: () => api.release(application.id),
    onSuccess: () => { refresh(); toast.success('The application is back in the queue.') },
    onError: (e) => toast.error(messageOf(e)),
  })

  // ---- who can do what ------------------------------------------------------------------------
  let banner: React.ReactNode = null
  if (!isAnalyst) banner = <Notice tone="info">Administrators can see review work but cannot take cases or record recommendations.</Notice>
  else if (application.status === 'AWAITING_REVIEW')
    banner = (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-4">
        <div>
          <p className="font-medium">This application is waiting for an analyst.</p>
          <p className="text-sm text-muted-foreground">Take it to add notes and record a recommendation. Only one analyst works on an application at a time.</p>
        </div>
        <Button onClick={() => take.mutate()} disabled={take.isPending}>
          {take.isPending ? 'Taking…' : 'Take for review'}
        </Button>
      </div>
    )
  else if (inReview && !mine) banner = <Notice tone="info">{application.assigned_to} is reviewing this application. You can read it but not change it.</Notice>
  else if (application.status === 'RECOMMENDATION_RECORDED') banner = <Notice tone="info">A recommendation has been recorded and the review is closed.</Notice>
  else if (application.status === 'INFORMATION_REQUESTED') banner = <Notice tone="info">More information was requested. When the details are updated the application returns to the queue.</Notice>
  else if (application.status === 'SCORING_FAILED') banner = <Notice>The risk assessment could not be generated, so there is nothing to review yet.</Notice>

  return (
    <div className="space-y-4">
      {banner}

      {application.latest_recommendation && <RecordedRecommendation application={application} />}

      {isAnalyst && inReview && mine && a && (
        <>
          <div className="flex justify-end">
            <ReleaseButton onConfirm={() => release.mutate()} busy={release.isPending} />
          </div>
          <RecommendationForm application={application} onDone={refresh} />
          <NoteForm applicationId={application.id} onDone={refresh} />
        </>
      )}
    </div>
  )
}

function ReleaseButton({ onConfirm, busy }: { onConfirm: () => void; busy: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        Release to queue
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Release this application?"
        description="It goes back to the queue so another analyst can take it. Your notes stay in the history."
        confirmLabel="Release"
        busy={busy}
        onConfirm={() => {
          onConfirm()
          setOpen(false)
        }}
      />
    </>
  )
}

function RecordedRecommendation({ application }: { application: ApplicationDetail }) {
  const r = application.latest_recommendation!
  return (
    <Card data-testid="recorded-recommendation">
      <CardHeader>
        <CardTitle>Recorded recommendation</CardTitle>
        <CardDescription>
          By {r.analyst} on {dateTime(r.recorded_at)}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <RecommendationBadge value={r.recommendation} />
          <span className="text-muted-foreground">System suggestion was</span>
          <SuggestionBadge value={r.system_suggestion as 'APPROVE' | 'REFER' | 'DECLINE'} />
          {r.is_override && <Pill tone="warn">Departs from the suggestion</Pill>}
        </div>
        {r.is_override && (
          <div className="rounded-md bg-muted p-3">
            <p className="font-medium">{r.override_reason}</p>
            <p className="mt-1 whitespace-pre-wrap">{r.justification}</p>
          </div>
        )}
        {r.notes && <p className="whitespace-pre-wrap text-muted-foreground">{r.notes}</p>}
      </CardContent>
    </Card>
  )
}

function RecommendationForm({ application, onDone }: { application: ApplicationDetail; onDone: () => void }) {
  const a = application.current_assessment!
  const reasons = useQuery({ queryKey: ['override-reasons'], queryFn: api.overrideReasons })
  const [choice, setChoice] = useState<RecommendationType | ''>('')
  const [reason, setReason] = useState('')
  const [justification, setJustification] = useState('')
  const [notes, setNotes] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [confirming, setConfirming] = useState(false)

  const override = choice !== '' && isOverride(a.system_suggestion, choice)

  const record = useMutation({
    mutationFn: () =>
      api.recommend(application.id, {
        assessment_id: a.id,
        recommendation: choice as RecommendationType,
        override_reason_code: override ? reason : null,
        justification: override ? justification.trim() : null,
        notes: notes.trim() || null,
      }),
    onSuccess: () => {
      toast.success('Recommendation recorded.')
      setConfirming(false)
      onDone()
    },
    onError: (e) => {
      setConfirming(false)
      if (e instanceof ApiError && e.fieldErrors.length) setErrors(Object.fromEntries(e.fieldErrors.map((f) => [f.field, f.message])))
      toast.error(messageOf(e))
    },
  })

  function validate(): boolean {
    const next: Record<string, string> = {}
    if (!choice) next.recommendation = 'Choose a recommendation.'
    if (override && !reason) next.override_reason_code = 'Choose a reason for departing from the suggestion.'
    if (override && justification.trim().length < 10) next.justification = 'Explain the decision in writing (at least 10 characters).'
    if (choice === 'REQUEST_INFORMATION' && !notes.trim()) next.notes = 'Describe the information that is needed.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Your recommendation</CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-2">
          The system suggests <SuggestionBadge value={a.system_suggestion} />. The decision is yours: the system never approves or declines on its own.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <fieldset className="space-y-2" aria-describedby={errors.recommendation ? 'rec-error' : undefined}>
          <legend className="sr-only">Recommendation</legend>
          <div className="grid gap-2 sm:grid-cols-3">
            {OPTIONS.map((o) => (
              <label
                key={o.value}
                className={cn('cursor-pointer rounded-lg border p-3 text-sm transition-colors hover:bg-muted/60', choice === o.value && 'border-primary bg-accent ring-1 ring-primary/30')}
              >
                <input type="radio" name="recommendation" value={o.value} checked={choice === o.value} onChange={() => { setChoice(o.value); setErrors({}) }} className="sr-only" />
                <span className="block font-medium">{RECOMMENDATION_LABEL[o.value]}</span>
                <span className="mt-0.5 block text-muted-foreground">{o.help}</span>
              </label>
            ))}
          </div>
          {errors.recommendation && (
            <p id="rec-error" role="alert" className="text-xs font-medium text-destructive">
              {errors.recommendation}
            </p>
          )}
        </fieldset>

        {override && (
          <div className="space-y-4 rounded-lg border border-warning-border bg-warning-surface p-4" data-testid="override-section">
            <p className="text-sm font-medium text-warning-foreground">
              This departs from the system's suggestion ({a.system_suggestion.toLowerCase()}). A reason and a written justification are required and will be kept in the history.
            </p>
            <Field label="Reason" htmlFor="override_reason_code" error={errors.override_reason_code}>
              {reasons.isLoading ? (
                <LoadingBlock rows={1} />
              ) : (
                <NativeSelect id="override_reason_code" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!errors.override_reason_code}>
                  <option value="">Choose a reason…</option>
                  {reasons.data?.map((r) => (
                    <option key={r.code} value={r.code}>
                      {r.description}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
            <Field label="Written justification" htmlFor="justification" error={errors.justification} hint="Say why this departs from the suggestion. Do not include personal contact details.">
              <Textarea id="justification" rows={3} value={justification} onChange={(e) => setJustification(e.target.value)} aria-invalid={!!errors.justification} />
            </Field>
          </div>
        )}

        <Field
          label={choice === 'REQUEST_INFORMATION' ? 'Information needed' : 'Notes for the record'}
          htmlFor="rec-notes"
          optional={choice !== 'REQUEST_INFORMATION'}
          error={errors.notes}
        >
          <Textarea id="rec-notes" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} aria-invalid={!!errors.notes} />
        </Field>

        <div className="flex justify-end">
          <Button onClick={() => validate() && setConfirming(true)} disabled={record.isPending}>
            Record recommendation
          </Button>
        </div>
      </CardContent>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Record this recommendation?"
        description="It closes the review and cannot be edited afterwards. It stays in the application history."
        confirmLabel="Record recommendation"
        busy={record.isPending}
        onConfirm={() => record.mutate()}
      >
        <dl className="space-y-1 rounded-md bg-muted p-3 text-sm">
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">Recommendation</dt>
            <dd className="font-medium">{choice ? RECOMMENDATION_LABEL[choice] : ''}</dd>
          </div>
          <div className="flex justify-between gap-4">
            <dt className="text-muted-foreground">System suggestion</dt>
            <dd>{a.system_suggestion.toLowerCase()}</dd>
          </div>
          {override && (
            <div className="flex justify-between gap-4">
              <dt className="text-muted-foreground">Departs from suggestion</dt>
              <dd className="font-medium">Yes</dd>
            </div>
          )}
        </dl>
      </ConfirmDialog>
    </Card>
  )
}

function NoteForm({ applicationId, onDone }: { applicationId: string; onDone: () => void }) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const add = useMutation({
    mutationFn: () => api.addNote(applicationId, text.trim()),
    onSuccess: () => { setText(''); setError(''); toast.success('Note added to the history.'); onDone() },
    onError: (e) => setError(messageOf(e)),
  })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Add a note</CardTitle>
        <CardDescription>Notes are part of the permanent history. Do not include personal contact details or identity numbers.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Field label="Note" htmlFor="note" error={error}>
          <Textarea id="note" rows={2} value={text} onChange={(e) => { setText(e.target.value); setError('') }} aria-invalid={!!error} />
        </Field>
        <div className="flex justify-end">
          <Button variant="outline" onClick={() => (text.trim() ? add.mutate() : setError('Enter a note.'))} disabled={add.isPending}>
            {add.isPending ? 'Adding…' : 'Add note'}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

