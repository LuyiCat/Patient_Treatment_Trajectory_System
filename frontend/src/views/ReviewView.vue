<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  FileSearch,
  GitCompareArrows,
  Info,
  MessageSquareWarning,
  RefreshCw,
  Search,
  ShieldCheck,
  X,
} from 'lucide-vue-next'
import { patientApi, reviewApi } from '@/api'
import { getErrorCode, getErrorMessage } from '@/api/client'
import type { Claim, ClaimEvidence, PatientSummary } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { useUiStore } from '@/stores/ui'
import { formatConfidence, formatDateTime, safeJson } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import EvidenceDrawer from '@/components/EvidenceDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const auth = useAuthStore()
const patientStore = usePatientStore()
const ui = useUiStore()
const route = useRoute()

const claims = ref<Claim[]>([])
const patients = ref<Map<string, PatientSummary>>(new Map())
const loading = ref(true)
const error = ref<unknown>(null)
const statusFilter = ref('pending')
const search = ref('')
const selectedClaimId = ref('')
const reason = ref('')
const reasonError = ref('')
const submitting = ref<'approve' | 'reject' | 'request_change' | null>(null)
const actionError = ref('')
const conflict = ref(false)
const refreshing = ref(false)
const drawerEvidenceId = ref('')
let requestSeq = 0

const canReview = computed(() => auth.hasPermission('review:write') || auth.isAdmin)
const counts = computed(() => ({
  all: claims.value.length,
  pending: claims.value.filter((claim) => ['pending', 'planned'].includes(claim.status)).length,
  approved: claims.value.filter((claim) => claim.status === 'approved').length,
  rejected: claims.value.filter((claim) => claim.status === 'rejected').length,
  changes_requested: claims.value.filter((claim) => ['changes_requested', 'needs_change'].includes(claim.status)).length,
}))

const filteredClaims = computed(() => {
  const query = search.value.trim().toLowerCase()
  return claims.value.filter((claim) => {
    const matchesStatus = statusFilter.value === 'all'
      || (statusFilter.value === 'pending' ? ['pending', 'planned'].includes(claim.status) : claim.status === statusFilter.value)
    if (!matchesStatus) return false
    if (!query) return true
    const patient = patients.value.get(claim.patient_id)
    return [claim.claim_id, claim.text, claim.patient_id, patient?.display_label, claim.model_version]
      .some((value) => String(value ?? '').toLowerCase().includes(query))
  })
})

const selectedClaim = computed(() => claims.value.find((claim) => claim.claim_id === selectedClaimId.value) ?? null)
const supporting = computed(() => selectedClaim.value?.evidence.filter((item) => item.polarity !== 'refutes') ?? [])
const refuting = computed(() => selectedClaim.value?.evidence.filter((item) => item.polarity === 'refutes') ?? [])
const selectedPatient = computed(() => selectedClaim.value ? patients.value.get(selectedClaim.value.patient_id) : undefined)

async function loadClaims(preserveSelection = true) {
  const seq = ++requestSeq
  loading.value = true
  error.value = null
  try {
    const patientResult = await patientApi.list({ purpose: auth.purpose, limit: 100 })
    if (seq !== requestSeq) return
    const patientMap = new Map(patientResult.items.map((patient) => [patient.patient_id, patient]))
    patients.value = patientMap
    const results = await Promise.allSettled(
      patientResult.items.map((patient) => patientApi.claims(patient.patient_id, undefined, auth.purpose)),
    )
    if (seq !== requestSeq) return
    const merged: Claim[] = []
    let rejected = 0
    for (const result of results) {
      if (result.status === 'fulfilled') merged.push(...result.value.items)
      else rejected += 1
    }
    merged.sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    claims.value = merged
    if ((!preserveSelection || !merged.some((claim) => claim.claim_id === selectedClaimId.value))) {
      const first = merged.find((claim) => claim.status === 'pending') ?? merged[0]
      selectedClaimId.value = first?.claim_id ?? ''
    }
    if (rejected && !merged.length && patientResult.items.length) {
      throw new Error('患者主张读取失败，请确认后端审核接口已就绪')
    }
    if (rejected) ui.notify(`${rejected} 位患者的主张未能读取，其余结果已显示`, 'info')
    const evidenceId = route.query.evidence_id
    if (typeof evidenceId === 'string' && evidenceId) drawerEvidenceId.value = evidenceId
  } catch (err) {
    if (seq === requestSeq) error.value = err
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

async function refreshSelected() {
  if (!selectedClaim.value) return
  refreshing.value = true
  try {
    const fresh = await reviewApi.get(selectedClaim.value.claim_id, auth.purpose)
    replaceClaim(fresh)
    conflict.value = false
    actionError.value = ''
    ui.success('已加载最新版本')
  } catch (err) {
    actionError.value = getErrorMessage(err, '刷新主张失败')
  } finally {
    refreshing.value = false
  }
}

function selectClaim(claim: Claim) {
  selectedClaimId.value = claim.claim_id
  reason.value = ''
  reasonError.value = ''
  actionError.value = ''
  conflict.value = false
  if (claim.patient_id && selectedPatient.value) patientStore.setCurrentPatient(selectedPatient.value)
}

function replaceClaim(updated: Claim) {
  const index = claims.value.findIndex((claim) => claim.claim_id === updated.claim_id)
  if (index >= 0) claims.value[index] = updated
  else claims.value.unshift(updated)
  selectedClaimId.value = updated.claim_id
  reason.value = ''
}

async function review(action: 'approve' | 'reject' | 'request_change') {
  const claim = selectedClaim.value
  if (!claim || !canReview || submitting.value) return
  reasonError.value = ''
  actionError.value = ''
  conflict.value = false
  if (action === 'request_change' && !reason.value.trim()) {
    reasonError.value = '要求修改时必须填写具体原因，便于模型或数据人员修正。'
    return
  }
  if (action === 'reject' && !reason.value.trim() && !window.confirm('驳回未填写原因，确认继续吗？')) return
  const previous = claim
  const optimisticStatus = action === 'approve' ? 'approved' : action === 'reject' ? 'rejected' : 'changes_requested'
  submitting.value = action
  const index = claims.value.findIndex((item) => item.claim_id === claim.claim_id)
  if (index >= 0) claims.value[index] = { ...claim, status: optimisticStatus }
  try {
    const updated = await reviewApi.update(claim.claim_id, {
      action,
      reason: reason.value.trim() || undefined,
      expected_version: claim.version,
    }, auth.purpose)
    replaceClaim(updated)
    ui.success(`审核已提交 · ${updated.claim_id} v${updated.version}`)
  } catch (err) {
    if (index >= 0) claims.value[index] = previous
    if (getErrorCode(err) === 'VERSION_CONFLICT' || (err as { response?: { status?: number } }).response?.status === 409) {
      conflict.value = true
      actionError.value = '版本冲突：该主张已被其他审核人更新。请刷新查看最新文本与证据后再操作。'
    } else {
      actionError.value = getErrorMessage(err, '审核提交失败')
    }
  } finally {
    submitting.value = null
  }
}

function openEvidence(evidence: ClaimEvidence) {
  drawerEvidenceId.value = evidence.evidence_id
}

function evidencePolarityLabel(polarity: string) {
  return polarity === 'refutes' ? '反驳证据' : polarity === 'supports' ? '支持证据' : polarity
}

watch(statusFilter, () => {
  const first = filteredClaims.value[0]
  if (first && !filteredClaims.value.some((claim) => claim.claim_id === selectedClaimId.value)) selectClaim(first)
})

watch(
  () => route.query.evidence_id,
  (value) => {
    if (typeof value === 'string' && value) drawerEvidenceId.value = value
  },
)

onMounted(() => loadClaims(false))
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <div class="breadcrumb"><span>质量与证据</span><span>/</span><span>医学主张复核</span></div>
        <h1 class="page-title"><ShieldCheck :size="21" color="#0f766e" /> 证据审核</h1>
        <p class="page-subtitle">核对主张、支持与反驳证据及源记录；每次审核均记录版本、理由和审计上下文。</p>
      </div>
      <div class="page-actions">
        <span class="badge badge-neutral">待审 {{ counts.pending }} / 全部 {{ counts.all }}</span>
        <button class="btn btn-sm" :disabled="loading" @click="loadClaims(true)"><RefreshCw :size="13" :class="{ spinner: loading }" /> 刷新列表</button>
      </div>
    </div>

    <div class="alert mb-12">
      <Info :size="14" />
      <span>当前按授权患者汇总主张（每位患者最多读取 100 条）。审核不会修改原始病历；通过仅表示证据与主张在当前规则下一致。</span>
    </div>

    <div class="review-layout">
      <aside class="card review-list-card">
        <div style="padding: 13px; border-bottom: 1px solid var(--line)">
          <div class="search-input-wrap">
            <Search :size="14" />
            <input v-model="search" class="search-input" placeholder="搜索主张、患者或 claim_id" aria-label="搜索审核主张" />
          </div>
          <div class="segmented mt-12" style="width: 100%; overflow-x: auto">
            <button class="segment-btn" :class="{ active: statusFilter === 'pending' }" @click="statusFilter = 'pending'">待审 {{ counts.pending }}</button>
            <button class="segment-btn" :class="{ active: statusFilter === 'all' }" @click="statusFilter = 'all'">全部</button>
            <button class="segment-btn" :class="{ active: statusFilter === 'approved' }" @click="statusFilter = 'approved'">通过</button>
            <button class="segment-btn" :class="{ active: statusFilter === 'rejected' }" @click="statusFilter = 'rejected'">驳回</button>
            <button class="segment-btn" :class="{ active: statusFilter === 'changes_requested' }" @click="statusFilter = 'changes_requested'">需修改</button>
          </div>
        </div>

        <AsyncState
          :loading="loading && !claims.length"
          :error="error && !claims.length"
          :empty="!filteredClaims.length"
          compact
          :min-height="360"
          empty-title="当前筛选下没有主张"
          empty-description="可切换审核状态或清空搜索；新的待审主张会显示在这里。"
          @retry="loadClaims(false)"
        >
          <div class="claim-list">
            <button
              v-for="claim in filteredClaims"
              :key="claim.claim_id"
              class="claim-list-item"
              :class="{ active: selectedClaimId === claim.claim_id }"
              @click="selectClaim(claim)"
            >
              <div class="claim-list-top">
                <StatusBadge :status="claim.status" dot />
                <span class="mono" style="font-size: 9px; color: var(--faint)">v{{ claim.version }}</span>
              </div>
              <p class="claim-text">{{ claim.text }}</p>
              <div class="claim-list-meta">
                <span class="claim-patient">{{ patients.get(claim.patient_id)?.display_label || claim.patient_id }}</span>
                <span>{{ claim.evidence.length }} 证据</span>
                <span style="margin-left: auto">{{ formatDateTime(claim.updated_at) }}</span>
              </div>
            </button>
          </div>
        </AsyncState>
      </aside>

      <main class="card review-detail">
        <AsyncState
          :loading="loading && !selectedClaim"
          :error="error && !selectedClaim"
          :empty="!selectedClaim"
          :min-height="540"
          empty-title="选择一条主张开始审核"
          empty-description="左侧展示当前状态筛选下的医学主张及其证据数量。"
          @retry="loadClaims(false)"
        >
          <template v-if="selectedClaim">
            <header class="review-claim-head">
              <div class="flex items-center gap-8" style="flex-wrap: wrap">
                <StatusBadge :status="selectedClaim.status" dot />
                <span class="badge badge-neutral">{{ selectedClaim.claim_type }}</span>
                <span class="mono muted" style="font-size: 10px">{{ selectedClaim.claim_id }}</span>
                <button class="icon-btn" style="margin-left: auto" aria-label="刷新该主张最新版本" :disabled="refreshing" @click="refreshSelected">
                  <RefreshCw :size="14" :class="{ spinner: refreshing }" />
                </button>
              </div>
              <h2 class="review-claim-text">{{ selectedClaim.text }}</h2>
              <div class="confidence-row">
                <span>置信度 {{ formatConfidence(selectedClaim.confidence) }}</span>
                <div class="confidence-track"><div class="confidence-fill" :style="{ width: `${Math.max(0, Math.min(100, (selectedClaim.confidence ?? 0) <= 1 ? (selectedClaim.confidence ?? 0) * 100 : (selectedClaim.confidence ?? 0)))}%` }" /></div>
                <span>版本 v{{ selectedClaim.version }}</span>
                <span>{{ selectedClaim.model_version || '模型版本未提供' }}</span>
                <span style="margin-left: auto">更新于 {{ formatDateTime(selectedClaim.updated_at, true) }}</span>
              </div>
              <div v-if="selectedPatient" class="mt-12">
                <RouterLink :to="{ name: 'patients', params: { patientId: selectedClaim.patient_id } }" class="chip" style="cursor: pointer">
                  {{ selectedPatient.display_label }} · {{ selectedClaim.patient_id }} <FileSearch :size="11" />
                </RouterLink>
              </div>
            </header>

            <div class="card-body">
              <div class="flex items-center justify-between mb-12">
                <h3 class="card-title"><GitCompareArrows :size="15" /> 证据核验</h3>
                <div class="flex gap-6">
                  <span class="badge badge-success">{{ supporting.length }} 支持</span>
                  <span class="badge badge-danger">{{ refuting.length }} 反驳</span>
                </div>
              </div>

              <div v-if="!selectedClaim.evidence.length" class="alert alert-warning">
                <AlertTriangle :size="15" /><span>该主张没有关联证据，不能据当前界面确认其来源。建议要求补充证据或驳回。</span>
              </div>

              <div v-for="evidence in selectedClaim.evidence" :key="`${evidence.evidence_id}-${evidence.role}`" class="evidence-card mb-12" :class="{ refutes: evidence.polarity === 'refutes' }">
                <div class="evidence-card-head">
                  <div>
                    <div class="evidence-card-title">{{ evidence.title || evidence.role || '证据记录' }}</div>
                    <div class="mt-8"><span class="badge" :class="evidence.polarity === 'refutes' ? 'badge-danger' : 'badge-success'">{{ evidencePolarityLabel(evidence.polarity) }}</span></div>
                  </div>
                  <button class="btn btn-sm" @click="openEvidence(evidence)">查看原始记录 <FileSearch :size="12" /></button>
                </div>
                <p class="evidence-excerpt-small">{{ evidence.excerpt || '未提供证据摘录，请打开原始记录核验。' }}</p>
                <div class="evidence-source">
                  <span class="mono">{{ evidence.source_table || 'source_table —' }} / {{ evidence.source_id || 'source_id —' }}</span>
                  <span>{{ formatDateTime(evidence.record_time) }}</span>
                  <span class="mono">{{ evidence.evidence_id }}</span>
                </div>
              </div>

              <section v-if="selectedClaim.evidence.some((item) => item.locator && Object.keys(item.locator).length)" class="mt-16">
                <h3 class="drawer-section-title">定位信息</h3>
                <pre class="plan-json">{{ safeJson(selectedClaim.evidence.map((item) => ({ evidence_id: item.evidence_id, locator: item.locator }))) }}</pre>
              </section>
            </div>

            <footer class="review-actions">
              <div v-if="actionError" class="alert alert-danger mb-12">
                <AlertTriangle :size="15" />
                <span class="flex-1">{{ actionError }}</span>
                <button v-if="conflict" class="btn btn-sm" @click="refreshSelected">刷新最新版本</button>
              </div>
              <div v-if="!canReview" class="alert alert-warning"><Info :size="14" /> 当前角色只有查看权限，不能提交审核决定。</div>
              <template v-else>
                <div class="field review-reason">
                  <label class="field-label" for="review-reason">审核意见 <span class="muted">（request_change 必填，其他操作可选）</span></label>
                  <textarea id="review-reason" v-model="reason" class="textarea" rows="2" maxlength="2000" placeholder="记录证据判断、需要修正的内容或驳回原因…" />
                  <div v-if="reasonError" class="field-hint" style="color: var(--orange)">{{ reasonError }}</div>
                </div>
                <div class="review-action-row">
                  <button class="btn btn-danger" :disabled="submitting !== null || conflict" @click="review('reject')"><X :size="14" /> 驳回</button>
                  <button class="btn btn-warning" :disabled="submitting !== null || conflict" @click="review('request_change')"><MessageSquareWarning :size="14" /> 需修改</button>
                  <button class="btn btn-primary" :disabled="submitting !== null || conflict" @click="review('approve')">
                    <CheckCircle2 v-if="submitting === 'approve'" :size="14" class="spinner" /><Check v-else :size="14" /> 审核通过
                  </button>
                </div>
              </template>
            </footer>
          </template>
        </AsyncState>
      </main>
    </div>

    <EvidenceDrawer
      v-if="drawerEvidenceId"
      :evidence-id="drawerEvidenceId"
      :patient-id="selectedClaim?.patient_id"
      @close="drawerEvidenceId = ''"
      @open-evidence="drawerEvidenceId = $event"
    />
  </div>
</template>
