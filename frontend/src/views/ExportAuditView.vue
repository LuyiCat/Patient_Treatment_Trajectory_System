<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  CheckCircle2,
  Download,
  FileClock,
  FileSpreadsheet,
  Files,
  Filter,
  History,
  Info,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  UserRound,
} from 'lucide-vue-next'
import { auditApi, cohortApi, exportApi, patientApi } from '@/api'
import { getErrorMessage } from '@/api/client'
import type { Audit, CohortDefinition, ExportRecord, ExportType, PatientSummary } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { useUiStore } from '@/stores/ui'
import { auditActionLabel, EXPORT_STATUS, purposeLabel } from '@/utils/labels'
import { downloadBlob, formatDateTime, formatNumber, safeJson } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const auth = useAuthStore()
const patientStore = usePatientStore()
const ui = useUiStore()
const route = useRoute()

const exportType = ref<ExportType>('timeline')
const patientId = ref(patientStore.currentPatientId)
const snapshotId = ref(patientStore.lastSnapshotId())
const patients = ref<PatientSummary[]>([])
const cohorts = ref<CohortDefinition[]>([])
const formLoading = ref(true)
const formError = ref<unknown>(null)
const creating = ref(false)
const downloadingId = ref('')
const exports = ref<ExportRecord[]>([])
const exportsLoading = ref(true)
const exportsError = ref<unknown>(null)

const audits = ref<Audit[]>([])
const auditTotal = ref(0)
const auditLimit = ref(50)
const auditLoading = ref(true)
const auditError = ref<unknown>(null)
const expandedAudit = ref('')

const canExport = computed(() => auth.hasPermission('export:create') || auth.isAdmin)
const fullAudit = computed(() => auth.isAdmin || auth.hasPermission('audit:read'))

async function loadFormData() {
  formLoading.value = true
  formError.value = null
  try {
    const [patientResult, cohortResult] = await Promise.allSettled([
      patientApi.list({ purpose: auth.purpose, limit: 100 }),
      cohortApi.list(auth.purpose),
    ])
    if (patientResult.status === 'fulfilled') {
      patients.value = patientResult.value.items
      if (!patientId.value && patients.value.length) patientId.value = patients.value[0].patient_id
    }
    if (cohortResult.status === 'fulfilled') {
      cohorts.value = cohortResult.value.items
      const latest = cohorts.value.find((cohort) => cohort.snapshot?.snapshot_id)?.snapshot?.snapshot_id
      if (!snapshotId.value && latest) snapshotId.value = latest
    }
    if (patientResult.status === 'rejected' && cohortResult.status === 'rejected') throw patientResult.reason
  } catch (error) {
    formError.value = error
  } finally {
    formLoading.value = false
  }
}

async function loadExports() {
  exportsLoading.value = true
  exportsError.value = null
  try {
    exports.value = (await exportApi.list(auth.purpose)).items
  } catch (error) {
    exportsError.value = error
  } finally {
    exportsLoading.value = false
  }
}

function refreshAll() {
  void Promise.all([loadExports(), loadAudits()])
}

async function loadAudits() {
  auditLoading.value = true
  auditError.value = null
  try {
    const result = await auditApi.list(auditLimit.value, auth.purpose)
    audits.value = result.items
    auditTotal.value = result.total
  } catch (error) {
    auditError.value = error
  } finally {
    auditLoading.value = false
  }
}

async function createExport() {
  if (!canExport || creating.value) return
  if (exportType.value === 'timeline' && !patientId.value) {
    ui.error('请选择要导出的患者')
    return
  }
  if (exportType.value === 'cohort' && !snapshotId.value.trim()) {
    ui.error('请选择或输入队列快照 ID')
    return
  }
  creating.value = true
  try {
    const record = await exportApi.create({
      export_type: exportType.value,
      patient_id: exportType.value === 'timeline' ? patientId.value : undefined,
      snapshot_id: exportType.value === 'cohort' ? snapshotId.value.trim() : undefined,
      purpose: auth.purpose,
    })
    exports.value = [record, ...exports.value]
    ui.success(`导出文件已生成：${record.filename}`)
    await download(record)
  } catch (error) {
    ui.error(getErrorMessage(error, '创建导出失败'))
  } finally {
    creating.value = false
  }
}

async function download(record: ExportRecord) {
  if (downloadingId.value) return
  downloadingId.value = record.export_id
  try {
    const result = await exportApi.download(record.export_id, auth.purpose)
    downloadBlob(result.blob, result.filename || record.filename)
    ui.success('CSV 下载已开始')
  } catch (error) {
    ui.error(getErrorMessage(error, '文件下载失败'))
  } finally {
    downloadingId.value = ''
  }
}

function patientLabel(id?: string | null) {
  if (!id) return '—'
  const patient = patients.value.find((item) => item.patient_id === id)
  return patient ? `${patient.display_label} · ${id}` : id
}

onMounted(() => {
  if (typeof route.query.snapshot_id === 'string') snapshotId.value = route.query.snapshot_id
  void loadFormData()
  void loadExports()
  void loadAudits()
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <div class="breadcrumb"><span>数据使用</span><span>/</span><span>导出与操作审计</span></div>
        <h1 class="page-title"><Download :size="21" color="#0f766e" /> 导出与审计</h1>
        <p class="page-subtitle">生成受控 CSV，追踪下载记录；所有数据访问与导出均保留请求级审计。</p>
      </div>
      <button class="btn btn-sm" @click="refreshAll"><RefreshCw :size="13" /> 刷新记录</button>
    </div>

    <div class="export-grid">
      <section class="card">
        <div class="card-header"><div><h2 class="card-title"><FileSpreadsheet :size="15" /> 创建 CSV 导出</h2><p class="card-description">UTF-8 BOM 编码，表格软件可直接打开</p></div></div>
        <AsyncState :loading="formLoading" :error="formError" :empty="false" compact @retry="loadFormData">
          <div class="card-body export-form">
            <div class="radio-cards">
              <label class="radio-card" :class="{ active: exportType === 'timeline' }">
                <input v-model="exportType" type="radio" value="timeline" />
                <span class="radio-card-title"><FileClock :size="15" /> 患者时间轴</span>
                <span class="radio-card-desc">统一事件、检验结果、来源表与证据引用，最多导出 20,000 条。</span>
              </label>
              <label class="radio-card" :class="{ active: exportType === 'cohort' }">
                <input v-model="exportType" type="radio" value="cohort" />
                <span class="radio-card-title"><Files :size="15" /> 队列成员</span>
                <span class="radio-card-desc">导出指定快照中当前账号可见的患者及主要诊断。</span>
              </label>
            </div>

            <div v-if="exportType === 'timeline'" class="field">
              <label class="field-label" for="export-patient">目标患者</label>
              <select id="export-patient" v-model="patientId" class="select">
                <option value="" disabled>请选择授权患者</option>
                <option v-for="patient in patients" :key="patient.patient_id" :value="patient.patient_id">
                  {{ patient.display_label }} · {{ patient.patient_id }}
                </option>
              </select>
              <p class="field-hint">导出范围受当前用途与患者授权约束，不局限于页面已加载的分页。</p>
            </div>

            <div v-else class="field">
              <label class="field-label" for="export-snapshot">队列快照</label>
              <select id="export-snapshot" v-model="snapshotId" class="select">
                <option value="">请选择最近快照，或在下方输入 ID</option>
                <template v-for="cohort in cohorts" :key="cohort.cohort_id">
                  <option v-if="cohort.snapshot?.snapshot_id" :value="cohort.snapshot.snapshot_id">
                    {{ cohort.name }} · {{ cohort.snapshot.snapshot_id }}（{{ cohort.snapshot.patient_count }} 人）
                  </option>
                </template>
              </select>
              <input v-model="snapshotId" class="input mono mt-8" placeholder="或输入 snapshot_id，例如 SNAP-…" aria-label="队列快照 ID" />
            </div>

            <div class="alert alert-warning"><ShieldCheck :size="14" /><span>导出属于敏感操作。文件包含患者级数据，请遵循数据使用协议，禁止向未授权位置传输。</span></div>
            <button class="btn btn-primary btn-block" :disabled="creating || !canExport" @click="createExport">
              <LoaderCircle v-if="creating" :size="15" class="spinner" /><Download v-else :size="15" />
              {{ creating ? '正在生成并下载…' : '生成并下载 CSV' }}
            </button>
            <p v-if="!canExport" class="field-hint" style="color: var(--orange)">当前角色没有 export:create 权限，但仍可查看自己的导出历史。</p>
          </div>
        </AsyncState>
      </section>

      <section class="card">
        <div class="card-header"><div><h2 class="card-title"><History :size="15" /> 导出历史</h2><p class="card-description">仅显示当前账号创建的导出记录</p></div><span class="badge badge-neutral">{{ exports.length }} 条</span></div>
        <AsyncState :loading="exportsLoading && !exports.length" :error="exportsError" :empty="!exports.length" compact empty-title="暂无导出记录" empty-description="完成一次时间轴或队列导出后，可从这里再次下载。" @retry="loadExports">
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>文件 / ID</th><th>类型与范围</th><th>行数</th><th>状态</th><th>创建时间</th><th></th></tr></thead>
              <tbody>
                <tr v-for="record in exports" :key="record.export_id">
                  <td style="max-width: 240px">
                    <div class="cell-primary ellipsis" :title="record.filename">{{ record.filename }}</div>
                    <div class="cell-secondary mono">{{ record.export_id }}</div>
                  </td>
                  <td><span class="badge badge-neutral">{{ record.export_type === 'timeline' ? '时间轴' : '队列' }}</span><div class="cell-secondary ellipsis" style="max-width: 170px">{{ patientLabel(record.patient_id || record.snapshot_id) }}</div></td>
                  <td class="numeric">{{ formatNumber(record.row_count) }}</td>
                  <td><StatusBadge :status="record.status" :label="EXPORT_STATUS[record.status] ?? record.status" dot /></td>
                  <td class="nowrap muted">{{ formatDateTime(record.created_at) }}</td>
                  <td class="cell-actions"><button class="btn btn-sm" :disabled="downloadingId === record.export_id || !['ready', 'succeeded', 'completed'].includes(record.status)" @click="download(record)"><LoaderCircle v-if="downloadingId === record.export_id" :size="12" class="spinner" /><Download v-else :size="12" /> 下载</button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </AsyncState>
      </section>
    </div>

    <section class="card audit-section">
      <div class="card-header">
        <div>
          <h2 class="card-title"><ShieldCheck :size="15" /> 操作审计</h2>
          <p class="card-description">记录访问目的、资源、结果与请求 ID，支持安全核查与问题定位。</p>
        </div>
        <div class="flex items-center gap-8">
          <span class="badge" :class="fullAudit ? 'badge-teal' : 'badge-neutral'">
            {{ fullAudit ? '完整审计范围' : '仅当前账号记录' }}
          </span>
          <select v-model.number="auditLimit" class="select select-sm" style="width: 105px" aria-label="审计条数" @change="loadAudits">
            <option :value="50">最近 50 条</option><option :value="100">最近 100 条</option><option :value="200">最近 200 条</option>
          </select>
        </div>
      </div>
      <div class="card-body" style="padding-bottom: 0">
        <div class="audit-access-note">
          <UserRound :size="13" />
          <span v-if="fullAudit">您拥有 audit:read 或管理员角色，可查看全系统审计；当前总数 {{ auditTotal }}。</span>
          <span v-else>当前角色未授予 audit:read，后端仅返回 actor 为您本人的审计记录；当前可见总数 {{ auditTotal }}。</span>
        </div>
      </div>
      <AsyncState :loading="auditLoading && !audits.length" :error="auditError" :empty="!audits.length" compact empty-title="暂无审计记录" @retry="loadAudits">
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>用途</th><th>患者 / 资源</th><th>结果</th><th>行数 / 耗时</th><th>请求 ID</th><th></th></tr></thead>
            <tbody>
              <template v-for="audit in audits" :key="audit.audit_id">
                <tr class="clickable" @click="expandedAudit = expandedAudit === audit.audit_id ? '' : audit.audit_id">
                  <td class="nowrap">{{ formatDateTime(audit.occurred_at, true) }}</td>
                  <td><span class="cell-primary">{{ audit.actor }}</span></td>
                  <td>{{ auditActionLabel(audit.action) }}<div class="cell-secondary mono">{{ audit.action }}</div></td>
                  <td><span class="chip">{{ purposeLabel(String(audit.purpose ?? '')) }}</span></td>
                  <td><div class="mono">{{ audit.patient_id || '—' }}</div><div class="cell-secondary ellipsis" style="max-width: 150px">{{ String(audit.resource_type ?? '') }} {{ audit.resource_id ? `/ ${audit.resource_id}` : '' }}</div></td>
                  <td><StatusBadge :status="String(audit.outcome)" :label="audit.outcome === 'success' ? '成功' : String(audit.outcome)" :tone="audit.outcome === 'success' ? 'success' : 'danger'" /></td>
                  <td class="nowrap numeric">{{ audit.result_count ?? '—' }} / {{ audit.latency_ms ?? '—' }} ms</td>
                  <td><span class="mono" style="font-size: 9.5px">{{ String(audit.request_id ?? audit.audit_id).slice(0, 18) }}</span></td>
                  <td class="cell-actions"><Filter :size="13" style="transform: rotate(90deg)" /></td>
                </tr>
                <tr v-if="expandedAudit === audit.audit_id">
                  <td colspan="9" style="background: #f8faf9; padding: 0 18px 14px">
                    <div class="drawer-section-title mt-12">审计详情 · request_id {{ audit.request_id || '—' }}</div>
                    <pre class="plan-json">{{ safeJson(audit.details ?? audit) }}</pre>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <div class="table-footer">
          <span class="flex items-center gap-6"><CheckCircle2 :size="12" /> 审计记录由服务端写入，前端不可修改</span>
          <span>显示 {{ audits.length }} / 总计 {{ auditTotal }}</span>
        </div>
      </AsyncState>
    </section>

    <div class="alert mt-16"><Info :size="14" /><span>若下载失败，请保留对应 request_id 并联系管理员；不要通过浏览器开发者工具绕过权限或审计限制。</span></div>
  </div>
</template>
