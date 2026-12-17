<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, ArrowRight, UserRoundSearch } from 'lucide-vue-next'
import PatientPicker from '@/components/PatientPicker.vue'
import AsyncState from '@/components/AsyncState.vue'
import PatientWorkspace from '@/components/PatientWorkspace.vue'
import { patientApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import type { PatientDetail, PatientSummary } from '@/api/types'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const patientStore = usePatientStore()
const detail = ref<PatientDetail | null>(null)
const loading = ref(false)
const error = ref<unknown>(null)
const resolving = ref(false)
let seq = 0
let controller: AbortController | null = null

async function load(patientId: string) {
  controller?.abort()
  controller = new AbortController()
  const current = ++seq
  loading.value = true
  error.value = null
  detail.value = null
  try {
    const result = await patientApi.detail(patientId, auth.purpose, controller.signal)
    if (current !== seq) return
    detail.value = result
    patientStore.setCurrentPatient(result.patient)
  } catch (err) {
    if (current !== seq || patientStore.isStaleError(err)) return
    error.value = err
  } finally {
    if (current === seq) loading.value = false
  }
}

async function resolveFirstPatient() {
  resolving.value = true
  try {
    const result = await patientApi.list({ purpose: auth.purpose, limit: 1 })
    if (result.items[0]) {
      await router.replace({ name: 'patients', params: { patientId: result.items[0].patient_id } })
    }
  } catch {
    // PatientPicker 会展示列表错误，这里保留手动选择入口。
  } finally {
    resolving.value = false
  }
}

function selectPatient(patient: PatientSummary) {
  patientStore.setCurrentPatient(patient)
  void router.push({ name: 'patients', params: { patientId: patient.patient_id } })
}

watch(
  () => [route.params.patientId, auth.purpose] as const,
  ([patientId]) => {
    if (patientId && typeof patientId === 'string') void load(patientId)
    else {
      seq += 1
      controller?.abort()
      detail.value = null
      error.value = null
      loading.value = false
      void resolveFirstPatient()
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  seq += 1
  controller?.abort()
})
</script>

<template>
  <div class="patient-workspace">
    <PatientPicker :selected-id="typeof route.params.patientId === 'string' ? route.params.patientId : ''" @select="selectPatient" />

    <main class="patient-main">
      <AsyncState
        v-if="route.params.patientId"
        :loading="loading"
        :error="error"
        :empty="!detail && !loading && !error"
        :min-height="560"
        error-title="无法读取患者诊疗工作区"
        empty-title="未找到患者信息"
        @retry="load(String(route.params.patientId))"
      >
        <PatientWorkspace
          v-if="detail"
          :patient="detail.patient"
          :encounters="detail.encounters"
          @changed-patient="router.push({ name: 'patients', params: { patientId: $event } })"
        />
      </AsyncState>

      <div v-else class="state-panel" style="min-height: calc(100vh - 180px)">
        <div class="state-icon"><UserRoundSearch :size="23" /></div>
        <div class="state-title">{{ resolving ? '正在定位首位授权患者…' : '选择患者，开始轨迹分析' }}</div>
        <div class="state-description">
          从左侧列表搜索患者，或使用顶部全局搜索。进入后可查看统一时间轴、检验趋势、治疗操作、关系图与原始证据。
        </div>
        <div v-if="patientStore.recentPatients.length" class="mt-16" style="width: min(440px, 90%)">
          <div class="drawer-section-title" style="text-align: left">最近访问</div>
          <button
            v-for="patient in patientStore.recentPatients.slice(0, 3)"
            :key="patient.patient_id"
            class="search-result"
            style="border: 1px solid var(--line); border-radius: 7px; margin-bottom: 7px"
            @click="selectPatient(patient)"
          >
            <Activity :size="15" color="#0f766e" />
            <span class="search-result-main" style="text-align: left">
              <span class="search-result-title">{{ patient.display_label }}</span>
              <span class="search-result-sub">{{ patient.patient_id }} · {{ patient.primary_diagnosis }}</span>
            </span>
            <ArrowRight :size="14" />
          </button>
        </div>
      </div>
    </main>
  </div>
</template>
