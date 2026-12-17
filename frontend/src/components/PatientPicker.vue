<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { Search, UserRoundSearch } from 'lucide-vue-next'
import { patientApi } from '@/api'
import type { PatientSummary } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { genderLabel } from '@/utils/format'
import AsyncState from './AsyncState.vue'

defineProps<{ modelValue?: string; selectedId?: string }>()
const emit = defineEmits<{ select: [patient: PatientSummary] }>()
const auth = useAuthStore()
const query = ref('')
const items = ref<PatientSummary[]>([])
const total = ref(0)
const loading = ref(true)
const error = ref<unknown>(null)
let timer: number | undefined
let controller: AbortController | null = null
let seq = 0

async function load() {
  controller?.abort()
  controller = new AbortController()
  const current = ++seq
  loading.value = true
  error.value = null
  try {
    const result = await patientApi.list({
      q: query.value.trim(),
      purpose: auth.purpose,
      limit: 100,
      signal: controller.signal,
    })
    if (current !== seq) return
    items.value = result.items
    total.value = result.total
  } catch (err) {
    if (current === seq && !(err instanceof DOMException) && !(err instanceof Error && err.name === 'CanceledError')) {
      error.value = err
    }
  } finally {
    if (current === seq) loading.value = false
  }
}

watch(query, () => {
  window.clearTimeout(timer)
  timer = window.setTimeout(load, 260)
})

watch(
  () => auth.purpose,
  () => void load(),
)

function choose(patient: PatientSummary) {
  emit('select', patient)
}

void load()
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  controller?.abort()
})
</script>

<template>
  <aside class="patient-sidebar" aria-label="患者列表">
    <div class="patient-search-head">
      <div class="patient-search-title">
        <h2>患者列表</h2>
        <span class="patient-count tnum">{{ total }} 位</span>
      </div>
      <div class="search-input-wrap">
        <Search :size="14" />
        <input v-model="query" class="search-input" placeholder="搜索 ID、诊断或姓名" aria-label="筛选患者列表" />
      </div>
    </div>
    <div class="patient-list">
      <AsyncState
        :loading="loading && !items.length"
        :error="error && !items.length"
        :empty="!items.length"
        compact
        empty-title="未找到匹配患者"
        empty-description="请尝试其他关键词，或切换当前数据用途。"
        @retry="load"
      >
        <button
          v-for="patient in items"
          :key="patient.patient_id"
          class="patient-list-item"
          :class="{ active: patient.patient_id === (selectedId || modelValue) }"
          @click="choose(patient)"
        >
          <div class="patient-list-top">
            <span class="patient-list-name">{{ patient.display_label || patient.patient_id }}</span>
            <span v-if="patient.is_synthetic" class="badge synthetic-mark" style="font-size: 9px; padding: 0 5px">合成</span>
          </div>
          <div class="patient-list-id mono">{{ patient.patient_id }}</div>
          <div class="patient-list-diagnosis">{{ patient.primary_diagnosis || '未记录主要诊断' }}</div>
          <div class="patient-list-meta">
            <span>{{ genderLabel(patient.gender) }} · {{ patient.age ?? '—' }} 岁</span>
            <span style="margin-left: auto">{{ patient.event_count ?? 0 }} 事件</span>
          </div>
        </button>
      </AsyncState>
      <div v-if="loading && items.length" class="loading-row" style="padding: 12px">正在更新…</div>
    </div>
    <div style="padding: 9px 14px; border-top: 1px solid var(--line); color: var(--faint); font-size: 9.5px; display: flex; gap: 5px; align-items: center">
      <UserRoundSearch :size="12" /> 仅显示当前用途已授权患者
    </div>
  </aside>
</template>
