import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Field, NativeSelect } from '@/components/form'
import { Pill } from '@/components/badges'
import { PageHeader } from '@/components/PageHeader'
import { ErrorState, LoadingBlock, Notice } from '@/components/states'
import { ApiError, api } from '@/lib/api'
import { dateTime, pct } from '@/lib/format'
import type { RuleSet } from '@/lib/types'

function Users() {
  const queryClient = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [form, setForm] = useState({ username: '', display_name: '', password: '', role: 'analyst' })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const create = useMutation({
    mutationFn: () => api.createUser(form),
    onSuccess: () => {
      toast.success('User created.')
      setForm({ username: '', display_name: '', password: '', role: 'analyst' })
      setErrors({})
      queryClient.invalidateQueries({ queryKey: ['users'] })
    },
    onError: (e) => {
      if (e instanceof ApiError && e.fieldErrors.length) setErrors(Object.fromEntries(e.fieldErrors.map((f) => [f.field, f.message])))
      else setErrors({ username: e instanceof ApiError ? e.message : 'The user could not be created.' })
    },
  })
  const on = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))
  return (
    <div className="grid gap-4 lg:grid-cols-[1.5fr_1fr]">
      <Card>
        <CardHeader>
          <CardTitle>Users</CardTitle>
        </CardHeader>
        <CardContent>
          {users.isLoading ? (
            <LoadingBlock rows={4} />
          ) : users.isError ? (
            <ErrorState error={users.error} onRetry={() => users.refetch()} />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Username</TableHead>
                  <TableHead>Role</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.data!.map((u) => (
                  <TableRow key={u.id}>
                    <TableCell className="font-medium">{u.display_name}</TableCell>
                    <TableCell>{u.username}</TableCell>
                    <TableCell className="capitalize">{u.role}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Add a user</CardTitle>
          <CardDescription>Analysts work cases. Administrators manage users and review rules and have read-only access to cases.</CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="space-y-3"
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              create.mutate()
            }}
          >
            <Field label="Full name" htmlFor="display_name" error={errors.display_name}>
              <Input id="display_name" value={form.display_name} onChange={on('display_name')} required />
            </Field>
            <Field label="Username" htmlFor="new_username" error={errors.username}>
              <Input id="new_username" value={form.username} onChange={on('username')} required />
            </Field>
            <Field label="Initial password" htmlFor="new_password" hint="At least 10 characters." error={errors.password}>
              <Input id="new_password" type="password" autoComplete="new-password" value={form.password} onChange={on('password')} required />
            </Field>
            <Field label="Role" htmlFor="role">
              <NativeSelect id="role" value={form.role} onChange={on('role')}>
                <option value="analyst">Analyst</option>
                <option value="administrator">Administrator</option>
              </NativeSelect>
            </Field>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create user'}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}

const num = (s: string) => Number(s)

function RuleSets() {
  const queryClient = useQueryClient()
  const q = useQuery({ queryKey: ['rule-sets'], queryFn: api.ruleSets })
  const active = q.data?.find((r) => r.active)
  const [draft, setDraft] = useState<Record<string, string> | null>(null)
  const [activating, setActivating] = useState<RuleSet | null>(null)
  const [error, setError] = useState<string | null>(null)

  const fields = (r: RuleSet): Record<string, string> => ({
    ...Object.fromEntries(r.document.risk_bands.slice(0, -1).map((b) => [`cut_${b.band}`, String(b.pd_max)])),
    approve: String(r.document.suggestion.approve_pd_max),
    decline: String(r.document.suggestion.decline_pd_min),
    differ: String(r.document.flags.models_differ_bands),
    completeness: String(r.document.flags.low_completeness_below),
    thin: String(r.document.flags.thin_file_history_sources_at_most),
  })

  const create = useMutation({
    mutationFn: () => {
      const base = active!.document
      const bands = base.risk_bands.map((b, i, all) => ({ ...b, pd_max: i === all.length - 1 ? 1 : num(draft![`cut_${b.band}`]) }))
      return api.createRuleSet({
        ...base,
        risk_bands: bands,
        suggestion: { approve_pd_max: num(draft!.approve), decline_pd_min: num(draft!.decline) },
        flags: { models_differ_bands: num(draft!.differ), low_completeness_below: num(draft!.completeness), thin_file_history_sources_at_most: num(draft!.thin) },
      })
    },
    onSuccess: (r) => {
      toast.success(`Version ${r.version} created. It is not active until you activate it.`)
      setDraft(null)
      setError(null)
      queryClient.invalidateQueries({ queryKey: ['rule-sets'] })
    },
    onError: (e) => setError(e instanceof ApiError ? [e.message, ...e.fieldErrors.map((f) => f.message.replace(/^Value error, /, ''))].join(' ') : 'The rule set could not be saved.'),
  })
  const activate = useMutation({
    mutationFn: (id: string) => api.activateRuleSet(id),
    onSuccess: (r) => {
      toast.success(`Version ${r.version} is now active. New assessments use it.`)
      setActivating(null)
      queryClient.invalidateQueries()
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Activation failed.'),
  })

  if (q.isLoading) return <LoadingBlock rows={4} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />

  const set = (k: string) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d!, [k]: e.target.value }))

  return (
    <div className="space-y-4">
      <Notice title="Illustrative thresholds">These limits are demonstration values, not validated lending policy. Each change is a new version. An application is reassessed only when its details, a model or the active version change; earlier assessments stay in the history.</Notice>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>Review rules</CardTitle>
              <CardDescription>Risk band limits, the system suggestion and the flags that mark an application for a closer look.</CardDescription>
            </div>
            {active && !draft && (
              <Button variant="outline" onClick={() => setDraft(fields(active))}>
                Create a new version
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {draft && active ? (
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault()
                create.mutate()
              }}
            >
              {error && (
                <div role="alert" className="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2 text-sm text-destructive">
                  {error}
                </div>
              )}
              <p className="text-sm font-medium">Risk band upper limits (probability of default, 0 to 1)</p>
              <div className="grid gap-3 sm:grid-cols-4">
                {active.document.risk_bands.slice(0, -1).map((b) => (
                  <Field key={b.band} label={`Band ${b.band} · ${b.label}`} htmlFor={`cut_${b.band}`}>
                    <Input id={`cut_${b.band}`} inputMode="decimal" value={draft[`cut_${b.band}`]} onChange={set(`cut_${b.band}`)} />
                  </Field>
                ))}
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <Field label="Suggest approval up to" htmlFor="approve">
                  <Input id="approve" inputMode="decimal" value={draft.approve} onChange={set('approve')} />
                </Field>
                <Field label="Suggest decline from" htmlFor="decline">
                  <Input id="decline" inputMode="decimal" value={draft.decline} onChange={set('decline')} />
                </Field>
                <Field label="Models differ when bands are apart by" htmlFor="differ">
                  <Input id="differ" inputMode="numeric" value={draft.differ} onChange={set('differ')} />
                </Field>
                <Field label="Low completeness below" htmlFor="completeness">
                  <Input id="completeness" inputMode="decimal" value={draft.completeness} onChange={set('completeness')} />
                </Field>
                <Field label="No history when sources at most" htmlFor="thin">
                  <Input id="thin" inputMode="numeric" value={draft.thin} onChange={set('thin')} />
                </Field>
              </div>
              <div className="flex gap-2">
                <Button type="submit" disabled={create.isPending}>
                  {create.isPending ? 'Saving…' : 'Save as a new version'}
                </Button>
                <Button type="button" variant="outline" onClick={() => { setDraft(null); setError(null) }}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Version</TableHead>
                  <TableHead>Band limits</TableHead>
                  <TableHead>Suggestion</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {q.data!.map((r) => (
                  <TableRow key={r.id} data-testid="rule-set-row">
                    <TableCell className="font-medium">
                      v{r.version} {r.active && <Pill tone="info">Active</Pill>}
                    </TableCell>
                    <TableCell className="tabular text-xs">{r.document.risk_bands.map((b) => `${b.band} ≤ ${pct(b.pd_max, 0)}`).join(' · ')}</TableCell>
                    <TableCell className="tabular text-xs">
                      Approve ≤ {pct(r.document.suggestion.approve_pd_max, 0)} · decline ≥ {pct(r.document.suggestion.decline_pd_min, 0)}
                    </TableCell>
                    <TableCell>{dateTime(r.created_at)}</TableCell>
                    <TableCell className="text-right">
                      {!r.active && (
                        <Button size="sm" variant="outline" onClick={() => setActivating(r)}>
                          Activate
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      <ConfirmDialog
        open={!!activating}
        onOpenChange={(o) => !o && setActivating(null)}
        title={`Activate version ${activating?.version}?`}
        description="New assessments will use these rules. Applications already assessed keep their assessment until they are reassessed."
        confirmLabel="Activate"
        busy={activate.isPending}
        onConfirm={() => activating && activate.mutate(activating.id)}
      />
    </div>
  )
}

export function AdminPage() {
  return (
    <>
      <PageHeader title="Administration" description="Manage who can use the system and the versioned review rules. Administrators cannot work cases." />
      <Tabs defaultValue="rules">
        <TabsList>
          <TabsTrigger value="rules">Review rules</TabsTrigger>
          <TabsTrigger value="users">Users</TabsTrigger>
        </TabsList>
        <TabsContent value="rules" className="pt-3">
          <RuleSets />
        </TabsContent>
        <TabsContent value="users" className="pt-3">
          <Users />
        </TabsContent>
      </Tabs>
    </>
  )
}
