<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowUpRight,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileSearch,
  Fingerprint,
  LoaderCircle,
} from 'lucide-vue-next'
import { evidenceApi, patientApi } from '@/api'
import { getErrorMessage } from '@/api/client'
import type { Claim, Evidence, GraphNode, TimelineEvent } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { eventTypeLabel } from '@/utils/labels'
import { formatDateTime, safeJson } from '@/utils/format'
import AsyncState from './AsyncState.vue'
import StatusBadge from './StatusBadge.vue'

const props = defineProps<{
  event?: TimelineEvent | null
  node?: GraphNode | null
  evidenceId?: string | null
  patientId?: string
}>()
const emit = defineEmits<{ close: []; openEvidence: [evidenceId: string] }>()
const auth = useAuthStore()
const ui = useUiStore()
const evidence = ref<Evidence | null>(null)
const claims = ref<Claim[]>([])
const loadingEvidence = ref(false)
const evidenceError = ref<unknown>(null)
const claimsError = ref('')
const copied = ref(false)
let controller: AbortController | null = null

const evidenceRef = computed(
  () => props.evidenceId ?? props.event?.evidence_ref ?? (props.event?.details?.evidence_ref as string | undefined) ?? '',
)

const title = computed(() => evidence.value?.title ?? props.event?.display_name ?? props.node?.label ?? '证据详情')

const details = computed(() => {
  if (!props.event) return []
  return Object.entries(props.event.details ?? {})
    .filter(([, value]) => value !== null && value !== undefined && typeof value !== 'object')
    .slice(0, 14)
    .map(([key, value]) => [key, String(value)] as const)
})

async function loadEvidence(id: string) {
  if (!id) {
    evidence.value = null
    return
  }
  loadingEvidence.value = true
  evidenceError.value = null
  try {
    evidence.value = await evidenceApi.get(id, auth.purpose)
  } catch (error) {
    evidence.value = null
    evidenceError.value = error
  } finally {
    loadingEvidence.value = false
  }
}

async function loadClaims(patientId: string) {
  claims.value = []
  claimsError.value = ''
  if (!patientId || (!auth.hasAnyPermission('review:read', 'claim:read', 'review:write') && !auth.isAdmin)) return
  try {
    const result = await patientApi.claims(patientId, undefined, auth.purpose)
    claims.value = result.items.filter((claim) => {
      if (!evidenceRef.value) return true
      return claim.evidence.some((item) => item.evidence_id === evidenceRef.value || item.event_id === props.event?.event_id)
    })
  } catch (error) {
    claimsError.value = getErrorMessage(error, '关联主张加载失败')
  }
}

async function copyLocator() {
  const text = safeJson({
    evidence_id: evidenceRef.value,
    source_table: evidence.value?.source_table ?? props.event?.source_table,
    source_id: evidence.value?.source_id ?? props.event?.source_id,
    locator: evidence.value?.locator,
    content_hash: evidence.value?.content_hash,
  })
  try {
    await navigator.clipboard.writeText(text)
    copied.value = true
    ui.success('证据定位信息已复制')
    window.setTimeout(() => (copied.value = false), 1600)
  } catch {
    ui.error('浏览器未允许访问剪贴板')
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') emit('close')
}

watch(
  () => [props.event?.event_id, props.evidenceId],
  () => {
    controller?.abort()
    controller = new AbortController()
    evidence.value = null
    claims.value = []
    void loadEvidence(evidenceRef.value)
    if (props.patientId) void loadClaims(props.patientId)
  },
  { immediate: true },
)

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  controller?.abort()
})
</script>

<template>
  <div class="drawer-backdrop" @click.self="emit('close')">
    <aside class="evidence-drawer" role="dialog" aria-modal="true" aria-label="事件与证据详情">
      <header class="drawer-header">
        <div style="min-width: 0">
          <div class="flex items-center gap-6 mb-12">
            <span v-if="event" class="badge badge-teal">{{ eventTypeLabel(event.event_type) }}</span>
            <StatusBadge v-if="event?.review_status" :status="event.review_status" />
            <span v-if="event?.flag && event.flag !== 'normal'" class="badge badge-danger">异常 · {{ event.flag }}</span>
          </div>
          <h2 class="drawer-title">{{ title }}</h2>
          <p class="drawer-subtitle">
            {{ formatDateTime(event?.event_time ?? evidence?.record_time) }}
            <template v-if="event?.encounter_id"> · {{ event.encounter_id }}</template>
          </p>
        </div>
        <button class="icon-btn" aria-label="关闭证据详情" @click="emit('close')">
          <ExternalLink :size="17" style="transform: rotate(180deg)" />
        </button>
      </header>

      <div class="drawer-body">
        <section v-if="event" class="drawer-section">
          <h3 class="drawer-section-title">标准化结果</h3>
          <div class="flex gap-8" style="flex-wrap: wrap">
            <span v-if="event.value_label" class="chip">{{ event.value_label }}</span>
            <span v-if="event.value_num !== null && event.value_num !== undefined" class="chip">
              <strong class="tnum">{{ event.value_num }}</strong> {{ event.value_unit || '' }}
            </span>
            <span v-if="event.normalized_value !== null && event.normalized_value !== undefined" class="chip">
              归一值 {{ event.normalized_value }} {{ event.normalized_unit || '' }}
            </span>
            <span v-if="event.concept_id" class="chip mono">{{ event.concept_id }}</span>
            <span v-if="event.assertion" class="chip">断言：{{ event.assertion }}</span>
            <span v-if="event.status" class="chip">状态：{{ event.status }}</span>
          </div>
        </section>

        <section class="drawer-section">
          <h3 class="drawer-section-title">原始证据</h3>
          <AsyncState
            :loading="loadingEvidence"
            :error="evidenceError"
            :empty="!evidence && !evidenceRef"
            compact
            :min-height="120"
            empty-title="该事件未绑定独立证据记录"
            empty-description="下方仍保留统一事件的来源表与主键，可据此回查源系统。"
            @retry="loadEvidence(evidenceRef)"
          >
            <div v-if="evidence" class="evidence-excerpt">{{ evidence.excerpt || '证据记录未提供原文摘录。' }}</div>
            <div v-else-if="event" class="evidence-excerpt">{{ event.value_label || event.display_name || '结构化事件记录' }}</div>
          </AsyncState>
        </section>

        <section v-if="event || evidence" class="drawer-section">
          <h3 class="drawer-section-title">来源与定位</h3>
          <dl class="detail-grid">
            <template v-if="event">
              <dt>event_id</dt><dd>{{ event.event_id }}</dd>
              <dt>source_table</dt><dd>{{ evidence?.source_table ?? event.source_table }}</dd>
              <dt>source_id</dt><dd>{{ evidence?.source_id ?? event.source_id }}</dd>
              <dt>encounter_id</dt><dd>{{ event.encounter_id || '—' }}</dd>
              <dt>stay_id</dt><dd>{{ event.stay_id || '—' }}</dd>
              <dt>source_time</dt><dd>{{ formatDateTime(event.event_time, true) }}</dd>
              <dt>precision</dt><dd>{{ event.time_precision || '—' }}</dd>
            </template>
            <template v-if="evidence">
              <dt>evidence_id</dt><dd>{{ evidence.evidence_id }}</dd>
              <dt>source_version</dt><dd>{{ evidence.source_version || '—' }}</dd>
              <dt>record_time</dt><dd>{{ formatDateTime(evidence.record_time, true) }}</dd>
              <dt>locator</dt><dd>{{ safeJson(evidence.locator ?? {}) }}</dd>
            </template>
            <template v-for="([key, value]) in details" :key="key">
              <dt>{{ key }}</dt><dd>{{ value }}</dd>
            </template>
          </dl>
          <div v-if="evidence?.content_hash" class="mt-12">
            <div class="drawer-section-title flex items-center gap-6"><Fingerprint :size="12" /> 内容哈希</div>
            <div class="hash-box">SHA-256 · {{ evidence.content_hash }}</div>
          </div>
        </section>

        <section class="drawer-section">
          <h3 class="drawer-section-title">关联医学主张 · {{ claims.length }}</h3>
          <div v-if="claimsError" class="alert alert-warning">{{ claimsError }}</div>
          <div v-else-if="!claims.length" class="muted" style="font-size: 11px; padding: 4px 0">
            暂无直接关联的主张，或当前角色无审核读取权限。
          </div>
          <div v-for="claim in claims" :key="claim.claim_id" class="linked-claim">
            <div class="flex items-center justify-between gap-8">
              <span class="mono muted">{{ claim.claim_id }}</span>
              <StatusBadge :status="claim.status" />
            </div>
            <p>{{ claim.text }}</p>
            <div class="muted mt-8" style="font-size: 10px">v{{ claim.version }} · 置信度 {{ claim.confidence ?? '—' }}</div>
          </div>
        </section>
      </div>

      <footer class="drawer-footer">
        <button class="btn flex-1" @click="copyLocator">
          <CheckCircle2 v-if="copied" :size="14" color="#0f766e" />
          <Copy v-else :size="14" /> 复制定位信息
        </button>
        <button v-if="evidenceRef" class="btn btn-primary flex-1" @click="emit('openEvidence', evidenceRef)">
          <FileSearch :size="14" /> 证据 ID
          <ArrowUpRight :size="12" />
        </button>
        <LoaderCircle v-if="loadingEvidence" class="spinner" :size="15" style="align-self: center" />
      </footer>
    </aside>
  </div>
</template>
