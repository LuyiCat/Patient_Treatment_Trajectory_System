export type Purpose = 'clinical_care' | 'research' | 'quality_review'
export type Role = 'clinician' | 'researcher' | 'admin' | string

export interface User {
  id: number | string
  username: string
  display_name: string
  role: Role
  permissions: string[]
  purposes: Purpose[]
}

export interface LoginPayload {
  username: string
  password: string
}

export interface LoginResult {
  access_token: string
  token_type: string
  user: User
}

export interface ApiErrorDetail {
  code: string
  message: string
  request_id?: string
  details?: unknown
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail
}

export interface Encounter {
  encounter_id: string
  admittime: string
  dischtime?: string | null
  admission_type?: string | null
  stay_count?: number | null
  race?: string | null
  insurance?: string | null
  [key: string]: unknown
}

export interface PatientSummary {
  patient_id: string
  display_label: string
  gender?: string | null
  age?: number | null
  primary_diagnosis?: string | null
  dataset?: string | null
  is_synthetic?: boolean
  encounter_count?: number | null
  event_count?: number | null
  latest_event_time?: string | null
  encounters?: Encounter[]
}

export interface PatientDetail {
  patient: PatientSummary
  encounters: Encounter[]
}

export interface PatientList {
  items: PatientSummary[]
  total: number
}

export interface DashboardStats {
  patient_count: number
  encounter_count: number
  event_count: number
  evidence_count: number
  pending_reviews: number
  cohort_count: number
}

export interface DatasetInfo {
  name: string
  version: string
  source_version: string
  concept_version: string
  graph_version: string
  mimic_patients: number
  synthetic_patients: number
}

export interface NameValue {
  name: string
  value: number
}

export interface Audit {
  audit_id: string
  occurred_at: string
  actor: string
  action: string
  patient_id?: string | null
  outcome: string
  [key: string]: unknown
}

export interface DashboardData {
  stats: DashboardStats
  dataset: DatasetInfo
  diagnosis_distribution: NameValue[]
  event_distribution: NameValue[]
  recent_audits: Audit[]
  quick_patients: PatientSummary[]
}

export type EventType =
  | 'encounter'
  | 'lab'
  | 'medication'
  | 'procedure'
  | 'diagnosis'
  | 'note'
  | 'icu'
  | string

export interface TimelineEvent {
  event_id: string
  patient_id: string
  encounter_id?: string | null
  stay_id?: string | null
  event_type: EventType
  event_time: string
  end_time?: string | null
  time_precision?: string | null
  display_name: string
  concept_id?: string | null
  value_label?: string | null
  value_num?: number | null
  value_unit?: string | null
  normalized_value?: number | null
  normalized_unit?: string | null
  flag?: string | null
  status?: string | null
  assertion?: string | null
  evidence_ref?: string | null
  source_table: string
  source_id: string
  review_status?: string | null
  details: Record<string, unknown>
}

export interface TimelineQuery {
  start?: string
  end?: string
  kinds?: string[]
  limit?: number
  cursor?: string
  purpose?: Purpose
}

export interface TimelinePage {
  patient_id: string
  events: TimelineEvent[]
  next_cursor?: string | null
  snapshot?: string | null
  query_hash?: string | null
  scope_fingerprint?: string | null
  policy_version?: string | null
  request_id?: string | null
  has_more: boolean
}

export interface LabPoint {
  event_id: string
  event_time: string
  value: number
  unit?: string | null
  flag?: string | null
  evidence_ref?: string | null
}

export interface LabSeries {
  concept_id: string
  display_name: string
  unit?: string | null
  ref_low?: number | null
  ref_high?: number | null
  points: LabPoint[]
}

export interface LabsResponse {
  series: LabSeries[]
  treatments: TimelineEvent[]
}

export interface GraphNode {
  id: string
  label: string
  type: string
  event_time?: string | null
  status?: string | null
  concept_id?: string | null
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  label?: string | null
  type?: string | null
  review_status?: string | null
}

export interface GraphMeta {
  graph_version: string
  node_count: number
  edge_count: number
  source: 'postgres_projection' | 'neo4j' | string
}

export interface GraphResponse {
  nodes: GraphNode[]
  edges: GraphEdge[]
  meta: GraphMeta
}

export interface ClaimEvidence {
  evidence_id: string
  polarity: 'supports' | 'refutes' | 'neutral' | string
  role?: string | null
  title?: string | null
  excerpt?: string | null
  source_table?: string | null
  source_id?: string | null
  record_time?: string | null
  event_id?: string | null
  locator?: Record<string, unknown>
}

export interface Claim {
  claim_id: string
  patient_id: string
  claim_type: string
  text: string
  status: 'pending' | 'approved' | 'rejected' | 'needs_change' | string
  version: number
  confidence?: number | null
  model_version?: string | null
  updated_at: string
  evidence: ClaimEvidence[]
}

export interface Evidence {
  evidence_id: string
  patient_id?: string
  encounter_id?: string | null
  event_id?: string | null
  source_table: string
  source_id: string
  source_version?: string | null
  record_time?: string | null
  title?: string | null
  excerpt?: string | null
  locator?: Record<string, unknown>
  content_hash?: string | null
  [key: string]: unknown
}

export interface ReviewPayload {
  action: 'approve' | 'reject' | 'request_change'
  reason?: string
  expected_version: number
}

export interface CohortRule {
  field: 'age_min' | 'age_max' | 'gender' | 'diagnosis' | 'has_lab' | 'lab_flag' | 'icu' | string
  value: string | number
  operator?: 'eq' | 'contains' | 'gt' | 'lt' | 'abnormal' | string
}

export interface CohortDefinition {
  cohort_id: string
  name: string
  description?: string | null
  version: number
  rules: CohortRule[]
  snapshot?: CohortSnapshot | null
}

export interface CohortList {
  items: CohortDefinition[]
}

export interface CohortEvaluatePayload {
  name?: string
  description?: string
  rules: CohortRule[]
}

export interface CohortStep {
  index: number
  label: string
  field: string
  input_count: number
  excluded_count: number
  remaining_count: number
}

export interface CohortDistribution {
  gender: NameValue[]
  age_bands: NameValue[]
  diagnoses: NameValue[]
}

export interface CohortSnapshot {
  snapshot_id: string
  cohort_id: string
  name?: string | null
  description?: string | null
  rules?: CohortRule[]
  notice?: string | null
  rules_hash: string
  patient_count: number
  created_at: string
  steps: CohortStep[]
  distribution: CohortDistribution
  members: PatientSummary[]
}

export interface NLQExampleList {
  examples: string[]
}

export interface NLQTaskPayload {
  question: string
  patient_id?: string
  purpose?: Purpose
  clarification_value?: string
  idempotency_key?: string
}

export interface ClarificationOption {
  label: string
  value: string
}

export interface Clarification {
  question: string
  options: ClarificationOption[]
  field?: string | null
}

export interface NLQSeries {
  name?: string
  type?: string
  data?: Array<number | string | Record<string, unknown>>
  [key: string]: unknown
}

export interface NLQResult {
  title?: string
  summary?: string
  columns?: string[]
  rows?: Record<string, unknown>[]
  series?: NLQSeries[]
  evidence_ids?: string[]
  stats?: Record<string, unknown>
}

export interface ChartSpec {
  chart_type: 'line' | 'bar' | 'table' | 'funnel' | string
  title?: string
  x?: string
  y?: string
  series?: NLQSeries[]
  data?: Array<Record<string, unknown>>
  unit?: string
  ref_low?: number | null
  ref_high?: number | null
  snapshot_id?: string
  [key: string]: unknown
}

export interface NLQTask {
  task_id: string
  status: 'clarification_required' | 'planned' | 'running' | 'succeeded' | 'failed' | string
  question: string
  progress?: number | null
  plan: Record<string, unknown>
  result?: NLQResult | null
  chart_spec?: ChartSpec | null
  clarification?: Clarification | null
  error?: { code?: string; message?: string } | string | null
  created_at?: string
  updated_at?: string
}

export type ExportType = 'timeline' | 'cohort'

export interface ExportRecord {
  export_id: string
  export_type: ExportType
  patient_id?: string | null
  snapshot_id?: string | null
  filename: string
  row_count?: number | null
  status: string
  created_at: string
}

export interface ExportList {
  items: ExportRecord[]
}

export interface AuditList {
  items: Audit[]
  total: number
}

export interface ScopeQuery {
  purpose?: Purpose
}
