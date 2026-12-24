import { useQuery } from '@tanstack/react-query'
import { Navigate, useParams } from 'react-router-dom'
import { ErrorState, LoadingBlock } from '@/components/states'
import { api } from '@/lib/api'
import { ApplicationFormScreen } from './NewApplicationPage'

const CLOSED = ['RECOMMENDATION_RECORDED']

export function EditApplicationPage() {
  const { id = '' } = useParams()
  const q = useQuery({ queryKey: ['application', id], queryFn: () => api.application(id) })
  if (q.isLoading) return <LoadingBlock rows={8} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (CLOSED.includes(q.data!.status)) return <Navigate to={`/applications/${id}`} replace />
  return <ApplicationFormScreen application={q.data!} />
}
