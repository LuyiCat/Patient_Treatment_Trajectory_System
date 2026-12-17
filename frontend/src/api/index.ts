import { http, type RequestOptions } from './client'
import type {
  AuditList,
  Claim,
  ClaimEvidence,
  CohortEvaluatePayload,
  CohortList,
  CohortSnapshot,
  DashboardData,
  Evidence,
  ExportList,
  ExportRecord,
  ExportType,
  GraphResponse,
  LabsResponse,
  LoginPayload,
  LoginResult,
  NLQExampleList,
  NLQTask,
  NLQTaskPayload,
  PatientDetail,
  PatientList,
  ReviewPayload,
  TimelinePage,
  TimelineQuery,
  User,
} from './types'

export const authApi = {
  login: (payload: LoginPayload) => http.post<LoginResult>('/auth/login', payload).then((r) => r.data),
  me: (options?: RequestOptions) =>
    http.get<User & { user?: User }>('/auth/me', { signal: options?.signal })
      .then((r) => r.data.user ?? r.data),
}

export const dashboardApi = {
  get: (purpose: string) =>
    http.get<DashboardData>('/dashboard', { params: { purpose } }).then((r) => r.data),
}

export const patientApi = {
  list: (params: { q?: string; purpose?: string; limit?: number; signal?: AbortSignal }) =>
    http.get<PatientList>('/patients', { params, signal: params.signal }).then((r) => r.data),
  detail: (patientId: string, purpose?: string, signal?: AbortSignal) =>
    http.get<PatientDetail>(`/patients/${encodeURIComponent(patientId)}`, {
      params: { purpose },
      signal,
    }).then((r) => r.data),
  timeline: (patientId: string, params: TimelineQuery & { signal?: AbortSignal }) =>
    http
      .get<TimelinePage>(`/patients/${encodeURIComponent(patientId)}/timeline`, {
        params,
        signal: params.signal,
      })
      .then((r) => r.data),
  labs: (
    patientId: string,
    params: { concept_ids?: string[]; start?: string; end?: string; purpose?: string; signal?: AbortSignal },
  ) =>
    http
      .get<LabsResponse>(`/patients/${encodeURIComponent(patientId)}/labs`, {
        params,
        signal: params.signal,
      })
      .then((r) => r.data),
  graph: (patientId: string, purpose?: string, maxHops = 2, signal?: AbortSignal) =>
    http
      .get<GraphResponse>(`/patients/${encodeURIComponent(patientId)}/graph`, {
        params: { purpose, max_hops: maxHops },
        signal,
      })
      .then((r) => r.data),
  claims: (patientId: string, status?: string, purpose?: string) =>
    http
      .get<{ items: Claim[] }>(`/patients/${encodeURIComponent(patientId)}/claims`, {
        params: { status, purpose },
      })
      .then((r) => r.data),
}

export const evidenceApi = {
  get: (evidenceId: string, purpose?: string) =>
    http.get<Evidence>(`/evidence/${encodeURIComponent(evidenceId)}`, { params: { purpose } }).then((r) => r.data),
}

export const reviewApi = {
  update: (claimId: string, payload: ReviewPayload, purpose?: string) =>
    http.post<Claim>(`/claims/${encodeURIComponent(claimId)}/reviews`, payload, { params: { purpose } }).then((r) => r.data),
  get: (claimId: string, purpose?: string) =>
    http.get<Claim>(`/claims/${encodeURIComponent(claimId)}`, { params: { purpose } }).then((r) => r.data),
}

export const cohortApi = {
  list: (purpose?: string) => http.get<CohortList>('/cohorts', { params: { purpose } }).then((r) => r.data),
  evaluate: (payload: CohortEvaluatePayload, purpose?: string) =>
    http.post<CohortSnapshot>('/cohorts/evaluate', payload, { params: { purpose } }).then((r) => r.data),
  get: (snapshotId: string, purpose?: string) =>
    http.get<CohortSnapshot>(`/cohorts/${encodeURIComponent(snapshotId)}`, { params: { purpose } }).then((r) => r.data),
}

export const nlqApi = {
  examples: () => http.get<NLQExampleList>('/nlq/examples').then((r) => r.data),
  create: (payload: NLQTaskPayload) => http.post<NLQTask>('/nlq/tasks', payload).then((r) => r.data),
  get: (taskId: string) =>
    http.get<NLQTask>(`/nlq/tasks/${encodeURIComponent(taskId)}`).then((r) => r.data),
}

export const exportApi = {
  list: (purpose?: string) => http.get<ExportList>('/exports', { params: { purpose } }).then((r) => r.data),
  create: (payload: { export_type: ExportType; patient_id?: string; snapshot_id?: string; purpose?: string }) =>
    http.post<ExportRecord>('/exports', payload, { params: payload.purpose ? { purpose: payload.purpose } : undefined }).then((r) => r.data),
  download: async (exportId: string, purpose?: string) => {
    const response = await http.get<Blob>(`/exports/${encodeURIComponent(exportId)}/download`, {
      responseType: 'blob',
      params: { purpose },
    })
    const disposition = String(response.headers['content-disposition'] ?? '')
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    const plainMatch = disposition.match(/filename="?([^";]+)"?/i)
    let filename = plainMatch?.[1] ?? `medtrace-export-${exportId}.csv`
    if (utf8Match?.[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1])
      } catch {
        filename = utf8Match[1]
      }
    }
    return { blob: response.data, filename }
  },
}

export const fullDataApi = {
  overview: () => http.get('/full/overview').then((r) => r.data),
  quality: () => http.get('/full/quality').then((r) => r.data),
  patients: (params: { q?: string; limit?: number; offset?: number }) =>
    http.get('/full/patients', { params }).then((r) => r.data),
  timeline: (subjectId: number, params: { domain: string; itemid?: number; limit?: number; offset?: number }) =>
    http.get(`/full/patients/${subjectId}/timeline`, { params }).then((r) => r.data),
  searchKnowledge: (payload: { q: string; domain: string; limit?: number }) =>
    http.post('/full/knowledge/search', payload).then((r) => r.data),
  testManifests: () => http.get('/full/test-manifests').then((r) => r.data),
}

export const auditApi = {
  list: (limit = 50, purpose?: string) => http.get<AuditList>('/audit', { params: { limit, purpose } }).then((r) => r.data),
}

export type { ClaimEvidence }
