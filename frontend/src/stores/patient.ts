import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { patientApi } from '@/api'
import { isCanceled } from '@/api/client'
import type { PatientSummary, TimelineEvent } from '@/api/types'
import { useAuthStore } from './auth'

const RECENT_KEY = 'medtrace_recent_patients'
const SNAPSHOT_KEY = 'medtrace_last_cohort_snapshot'

function readRecent(): PatientSummary[] {
  try {
    const value = JSON.parse(localStorage.getItem(RECENT_KEY) ?? '[]') as PatientSummary[]
    return Array.isArray(value) ? value.slice(0, 6) : []
  } catch {
    return []
  }
}

export const usePatientStore = defineStore('patient-context', () => {
  const auth = useAuthStore()
  const currentPatient = ref<PatientSummary | null>(null)
  const recentPatients = ref<PatientSummary[]>(readRecent())
  const selectedEvent = ref<TimelineEvent | null>(null)
  const timeStart = ref('')
  const timeEnd = ref('')
  const requestSeq = ref(0)
  let controller: AbortController | null = null

  const currentPatientId = computed(() => currentPatient.value?.patient_id ?? '')
  const purpose = computed(() => auth.purpose)

  function remember(patient: PatientSummary) {
    recentPatients.value = [
      patient,
      ...recentPatients.value.filter((item) => item.patient_id !== patient.patient_id),
    ].slice(0, 6)
    localStorage.setItem(RECENT_KEY, JSON.stringify(recentPatients.value))
  }

  function setCurrentPatient(patient: PatientSummary | null) {
    currentPatient.value = patient
    if (patient) remember(patient)
  }

  function selectEvent(event: TimelineEvent | null) {
    selectedEvent.value = event
  }

  function setTimeRange(start: string, end: string) {
    timeStart.value = start
    timeEnd.value = end
  }

  function clearContext() {
    requestSeq.value += 1
    controller?.abort()
    controller = null
    currentPatient.value = null
    selectedEvent.value = null
    timeStart.value = ''
    timeEnd.value = ''
  }

  async function loadPatient(patientId: string, force = false): Promise<PatientSummary> {
    if (!force && currentPatient.value?.patient_id === patientId) return currentPatient.value
    controller?.abort()
    controller = new AbortController()
    const seq = ++requestSeq.value
    const signal = controller.signal
    const detail = await patientApi.detail(patientId, auth.purpose, signal)
    if (seq !== requestSeq.value) throw new DOMException('Stale patient response', 'AbortError')
    currentPatient.value = detail.patient
    selectedEvent.value = null
    remember(detail.patient)
    return detail.patient
  }

  async function searchPatients(query: string, signal?: AbortSignal) {
    const result = await patientApi.list({ q: query, purpose: auth.purpose, limit: 8, signal })
    return result.items
  }

  function isStaleError(error: unknown) {
    return isCanceled(error) || (error instanceof DOMException && error.name === 'AbortError')
  }

  function saveLastSnapshot(snapshotId: string) {
    localStorage.setItem(SNAPSHOT_KEY, snapshotId)
  }

  function lastSnapshotId(): string {
    return localStorage.getItem(SNAPSHOT_KEY) ?? ''
  }

  function clearLastSnapshot() {
    localStorage.removeItem(SNAPSHOT_KEY)
  }

  return {
    currentPatient,
    currentPatientId,
    purpose,
    recentPatients,
    selectedEvent,
    timeStart,
    timeEnd,
    requestSeq,
    loadPatient,
    setCurrentPatient,
    selectEvent,
    setTimeRange,
    clearContext,
    searchPatients,
    isStaleError,
    saveLastSnapshot,
    lastSnapshotId,
    clearLastSnapshot,
  }
})
