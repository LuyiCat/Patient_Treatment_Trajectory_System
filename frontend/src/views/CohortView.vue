<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { EChartsOption } from 'echarts'
import {
  ArrowDownToLine,
  ArrowRight,
  Beaker,
  BookOpen,
  Filter,
  History,
  Info,
  Layers3,
  LoaderCircle,
  Play,
  Plus,
  Trash2,
  UsersRound,
} from 'lucide-vue-next'
import { cohortApi, exportApi } from '@/api'
import { getErrorCode, getErrorMessage } from '@/api/client'
import type { CohortDefinition, CohortRule, CohortSnapshot, PatientSummary } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { useUiStore } from '@/stores/ui'
import { RULE_FIELDS } from '@/utils/labels'
import { downloadBlob, formatDateTime, formatNumber, genderLabel, initials } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import BaseChart from '@/components/BaseChart.vue'
import StatusBadge from '@/components/StatusBadge.vue'

interface RuleDraft extends CohortRule {
  key: number
}

const auth = useAuthStore()
const patientStore = usePatientStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()

const definitions = ref<CohortDefinition[]>([])
const listLoading = ref(true)
const listError = ref<unknown>(null)
const name = ref('肌酐异常与感染风险研究队列')
const description = ref('按顺序叠加条件，观察每一步的纳入与排除人数。')
const rules = ref<RuleDraft[]>([
  { key: 1, field: 'age_min', value: 18, operator: 'gt' },
  { key: 2, field: 'diagnosis', value: '感染', operator: 'contains' },
  { key: 3, field: 'lab_flag', value: 'abnormal', operator: 'abnormal' },
])
const nextKey = ref(4)
const evaluating = ref(false)
const result = ref<CohortSnapshot | null>(null)
const resultError = ref<unknown>(null)
const loadingSnapshot = ref(false)
const exporting = ref(false)
const snapshotIdInput = ref('')

const canEvaluate = computed(() => auth.hasAnyPermission('cohort:write', 'cohort:evaluate') || auth.isAdmin)

const attritionHeight = computed(() => `${Math.max(230, (result.value?.steps.length ?? 0) * 52 + 60)}px`)

const attritionOption = computed<EChartsOption>(() => {
  const steps = result.value?.steps ?? []
  return {
    animationDuration: 400,
    grid: { left: 12, right: 36, top: 20, bottom: 12, containLabel: true },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'shadow' }, backgroundColor: '#102e2a', borderWidth: 0,
      textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: (params: unknown) => {
        const list = params as Array<{ dataIndex: number }>
        const step = steps[list[0]?.dataIndex]
        return step ? `${step.index + 1}. ${step.label}<br/>进入：${step.input_count}<br/>排除：${step.excluded_count}<br/>剩余：<b>${step.remaining_count}</b>` : ''
      },
    },
    xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } }, axisLabel: { color: '#839891', fontSize: 10 } },
    yAxis: {
      type: 'category', inverse: true, data: steps.map((step) => `${step.index + 1}. ${step.label}`),
      axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#526c65', fontSize: 10.5, width: 150, overflow: 'truncate' },
    },
    series: [
      {
        name: '剩余患者', type: 'bar', barWidth: 15, data: steps.map((step) => step.remaining_count),
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#0f766e' },
        label: { show: true, position: 'right', color: '#49675f', fontSize: 10 },
      },
      {
        name: '本步排除', type: 'bar', barWidth: 15, data: steps.map((step) => step.excluded_count),
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#f0c9b2' },
        label: { show: true, position: 'right', color: '#b07b5d', fontSize: 9, formatter: (p: unknown) => `排除 ${(p as { value: number }).value}` },
      },
    ],
  }
})

const genderOption = computed(() => donutOption(result.value?.distribution.gender ?? [], ['#0f766e', '#8ba9c9', '#b7c7c1']))
const ageOption = computed(() => barOption(result.value?.distribution.age_bands ?? [], '#6ea99b'))
const diagnosisOption = computed(() => barOption((result.value?.distribution.diagnoses ?? []).slice(0, 8), '#8ba9c9', true))

function donutOption(rows: Array<{ name: string; value: number }>, colors: string[]): EChartsOption {
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 人 ({d}%)' },
    legend: { bottom: 0, itemWidth: 7, itemHeight: 7, icon: 'circle', textStyle: { color: '#688078', fontSize: 10 } },
    series: [{
      type: 'pie', radius: ['48%', '70%'], center: ['50%', '43%'],
      itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 4 }, label: { show: false },
      data: rows.map((row, index) => ({ ...row, itemStyle: { color: colors[index % colors.length] } })),
    }],
  }
}

function barOption(rows: Array<{ name: string; value: number }>, color: string, horizontal = false): EChartsOption {
  if (horizontal) rows = [...rows].sort((a, b) => a.value - b.value)
  return {
    grid: { left: 8, right: 26, top: 16, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: horizontal
      ? { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } }, axisLabel: { color: '#8a9d97', fontSize: 9 } }
      : { type: 'category', data: rows.map((r) => r.name), axisTick: { show: false }, axisLine: { lineStyle: { color: '#dfe8e4' } }, axisLabel: { color: '#718580', fontSize: 9.5 } },
    yAxis: horizontal
      ? { type: 'category', data: rows.map((r) => r.name), axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: '#526c65', fontSize: 9.5, width: 95, overflow: 'truncate' } }
      : { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } }, axisLabel: { color: '#8a9d97', fontSize: 9 } },
    series: [{
      type: 'bar', data: rows.map((r) => r.value), barMaxWidth: horizontal ? 11 : 26,
      itemStyle: { color, borderRadius: horizontal ? [0, 3, 3, 0] : [3, 3, 0, 0] },
      label: { show: true, position: horizontal ? 'right' : 'top', color: '#6c837b', fontSize: 9 },
    }],
  }
}

function fieldConfig(field: string) {
  return RULE_FIELDS.find((item) => item.value === field) ?? RULE_FIELDS[0]
}

function fieldOptions(field: string): Array<{ label: string; value: string }> {
  return fieldConfig(field).options ?? []
}

function addRule(field = 'age_min') {
  const config = fieldConfig(field)
  const defaultValue = config.kind === 'select' ? fieldOptions(field)[0]?.value ?? '' : ''
  rules.value.push({ key: nextKey.value++, field, value: defaultValue, operator: operatorFor(field) })
}

function removeRule(key: number) {
  rules.value = rules.value.filter((rule) => rule.key !== key)
}

function changeField(rule: RuleDraft) {
  const config = fieldConfig(rule.field)
  rule.value = config.kind === 'select' ? fieldOptions(rule.field)[0]?.value ?? '' : ''
  rule.operator = operatorFor(rule.field)
}

function operatorFor(field: string): string {
  if (field === 'age_min' || field === 'age_max') return 'gt'
  if (field === 'diagnosis') return 'contains'
  if (field === 'lab_flag') return 'abnormal'
  if (field === 'has_lab') return 'contains'
  return 'eq'
}

function payloadRules(): CohortRule[] {
  return rules.value.map(({ key: _key, ...rule }) => ({
    ...rule,
    value: ['age_min', 'age_max'].includes(rule.field) ? Number(rule.value) : rule.value,
  }))
}

function validate(): string | null {
  if (!name.value.trim()) return '请填写队列名称'
  for (const rule of rules.value) {
    if (rule.value === '' || rule.value === null || rule.value === undefined) return `请填写「${fieldConfig(rule.field).label}」条件`
    if (['age_min', 'age_max'].includes(rule.field) && (!Number.isFinite(Number(rule.value)) || Number(rule.value) < 0 || Number(rule.value) > 130)) {
      return '年龄条件需为 0–130 之间的数字'
    }
  }
  return null
}

async function evaluate() {
  const validation = validate()
  if (validation) {
    ui.error(validation)
    return
  }
  evaluating.value = true
  resultError.value = null
  try {
    result.value = await cohortApi.evaluate({ name: name.value.trim(), description: description.value.trim(), rules: payloadRules() }, auth.purpose)
    patientStore.saveLastSnapshot(result.value.snapshot_id)
    snapshotIdInput.value = result.value.snapshot_id
    ui.success(`队列计算完成，纳入 ${result.value.patient_count} 位患者`)
    await loadDefinitions()
  } catch (error) {
    resultError.value = error
    ui.error(getErrorMessage(error, '队列计算失败'))
  } finally {
    evaluating.value = false
  }
}

function applyDefinition(definition: CohortDefinition) {
  name.value = definition.name
  description.value = definition.description ?? ''
  rules.value = (definition.rules ?? []).map((rule) => ({ ...rule, key: nextKey.value++ }))
  if (!rules.value.length) addRule()
  if (definition.snapshot?.snapshot_id) void openSnapshot(definition.snapshot.snapshot_id, definition)
  ui.notify(`已载入「${definition.name}」的规则${definition.snapshot ? '与最近快照' : ''}`)
}

async function openSnapshot(snapshotId: string, fallback?: CohortDefinition) {
  if (!snapshotId.trim()) return
  loadingSnapshot.value = true
  resultError.value = null
  try {
    result.value = await cohortApi.get(snapshotId.trim(), auth.purpose)
    patientStore.saveLastSnapshot(result.value.snapshot_id)
    snapshotIdInput.value = result.value.snapshot_id
    const restoredRules = result.value.rules ?? fallback?.rules
    if (restoredRules?.length) rules.value = restoredRules.map((rule) => ({ ...rule, key: nextKey.value++ }))
    if (result.value.name) name.value = result.value.name
    if (result.value.description !== undefined && result.value.description !== null) description.value = result.value.description
  } catch (error) {
    if (getErrorCode(error) === 'SNAPSHOT_NOT_FOUND') {
      result.value = null
      resultError.value = null
      snapshotIdInput.value = ''
      patientStore.clearLastSnapshot()
      ui.notify('该本地最近快照已随数据重建失效，请重新运行队列或选择已保存定义。')
    } else {
      resultError.value = error
      ui.error(getErrorMessage(error, '快照读取失败'))
    }
  } finally {
    loadingSnapshot.value = false
  }
}

function openPatient(patient: PatientSummary) {
  patientStore.setCurrentPatient(patient)
  void router.push({ name: 'patients', params: { patientId: patient.patient_id } })
}

async function exportCohort() {
  if (!result.value || !auth.hasPermission('export:create') && !auth.isAdmin) {
    ui.error('当前角色没有队列导出权限')
    return
  }
  exporting.value = true
  try {
    const record = await exportApi.create({ export_type: 'cohort', snapshot_id: result.value.snapshot_id, purpose: auth.purpose })
    const downloaded = await exportApi.download(record.export_id, auth.purpose)
    downloadBlob(downloaded.blob, downloaded.filename)
    ui.success(`队列成员已导出 · ${record.row_count ?? result.value.patient_count} 行`)
  } catch (error) {
    ui.error(getErrorMessage(error, '队列导出失败'))
  } finally {
    exporting.value = false
  }
}

async function loadDefinitions() {
  listLoading.value = true
  listError.value = null
  try {
    definitions.value = (await cohortApi.list(auth.purpose)).items
  } catch (error) {
    listError.value = error
  } finally {
    listLoading.value = false
  }
}

onMounted(async () => {
  await loadDefinitions()
  const querySnapshot = typeof route.query.snapshot_id === 'string' ? route.query.snapshot_id : ''
  const saved = querySnapshot || patientStore.lastSnapshotId()
  if (saved) await openSnapshot(saved)
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <div class="breadcrumb"><span>临床研究</span><span>/</span><span>队列构建</span></div>
        <h1 class="page-title"><UsersRound :size="21" color="#0f766e" /> 队列研究</h1>
        <p class="page-subtitle">按顺序叠加纳排条件，保留每一步人数变化与可复现规则哈希。</p>
      </div>
      <div class="page-actions">
        <div class="snapshot-history">
          <input v-model="snapshotIdInput" class="input input-sm mono" style="width: 190px" placeholder="输入 snapshot_id" @keydown.enter="openSnapshot(snapshotIdInput)" />
          <button class="btn btn-sm" :disabled="loadingSnapshot || !snapshotIdInput.trim()" @click="openSnapshot(snapshotIdInput)">
            <History :size="13" /> 打开快照
          </button>
        </div>
        <button class="btn btn-sm" :disabled="exporting || !result" @click="exportCohort">
          <LoaderCircle v-if="exporting" :size="13" class="spinner" /><ArrowDownToLine v-else :size="13" /> 导出成员 CSV
        </button>
      </div>
    </div>

    <div class="cohort-layout">
      <aside class="card rule-builder">
        <div class="card-header">
          <div><h2 class="card-title"><Filter :size="15" /> 纳排规则构建器</h2><p class="card-description">规则顺序会影响分步 attrition 计数</p></div>
          <span class="badge badge-teal">{{ rules.length }} 条</span>
        </div>
        <div class="card-body">
          <div class="field">
            <label class="field-label" for="cohort-name">队列名称</label>
            <input id="cohort-name" v-model="name" class="input" maxlength="160" :disabled="!canEvaluate" />
          </div>
          <div class="field mt-12">
            <label class="field-label" for="cohort-description">研究说明</label>
            <textarea id="cohort-description" v-model="description" class="textarea" rows="2" maxlength="1000" />
          </div>

          <div class="drawer-section-title mt-20">顺序执行条件</div>
          <div class="rule-list">
            <div v-for="(rule, index) in rules" :key="rule.key" class="rule-row">
              <div class="rule-row-head">
                <span class="rule-index">{{ index + 1 }}</span>
                <select v-model="rule.field" class="select select-sm" style="flex: 1" @change="changeField(rule)">
                  <option v-for="field in RULE_FIELDS" :key="field.value" :value="field.value">{{ field.label }}</option>
                </select>
                <button class="icon-btn" aria-label="删除条件" @click="removeRule(rule.key)"><Trash2 :size="14" /></button>
              </div>
              <div class="rule-value-wrap">
                <select v-if="fieldConfig(rule.field).kind === 'select'" v-model="rule.value" class="select">
                  <option v-for="option in fieldOptions(rule.field)" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
                <input
                  v-else
                  v-model="rule.value"
                  class="input"
                  :type="fieldConfig(rule.field).kind === 'number' ? 'number' : 'text'"
                  :min="fieldConfig(rule.field).kind === 'number' ? 0 : undefined"
                  :placeholder="fieldConfig(rule.field).placeholder"
                  @keydown.enter="evaluate"
                />
                <span v-if="'unit' in fieldConfig(rule.field) && fieldConfig(rule.field).unit" class="rule-unit">{{ fieldConfig(rule.field).unit }}</span>
              </div>
            </div>
          </div>

          <div class="flex gap-8 mt-12">
            <select class="select select-sm" style="flex: 1" aria-label="选择要添加的条件" @change="addRule(($event.target as HTMLSelectElement).value); ($event.target as HTMLSelectElement).value = ''">
              <option value="">+ 添加筛选条件</option>
              <option v-for="field in RULE_FIELDS" :key="field.value" :value="field.value">{{ field.label }}</option>
            </select>
            <button class="btn btn-sm" @click="addRule()"><Plus :size="13" /> 添加</button>
          </div>

          <div class="rule-order-note"><Info :size="13" style="flex: 0 0 auto; margin-top: 2px" /> 每一步在前一步剩余患者中继续筛选；调整顺序可能改变中间排除数，但通常不改变最终集合。</div>
          <button class="btn btn-primary btn-block" :disabled="evaluating || !canEvaluate" @click="evaluate">
            <LoaderCircle v-if="evaluating" :size="15" class="spinner" /><Play v-else :size="15" />
            {{ evaluating ? '正在按序计算…' : '运行队列' }}
          </button>
          <p v-if="!canEvaluate" class="field-hint" style="color: var(--orange)">当前角色仅有队列查看权限，不能重新计算。</p>

          <div class="mt-20">
            <div class="drawer-section-title flex items-center gap-6"><BookOpen :size="12" /> 已保存定义与最近快照</div>
            <AsyncState :loading="listLoading" :error="listError" :empty="!definitions.length" compact @retry="loadDefinitions">
              <button v-for="definition in definitions.slice(0, 8)" :key="definition.cohort_id" class="cohort-definition" @click="applyDefinition(definition)">
                <span class="flex-1" style="min-width: 0">
                  <span class="ellipsis strong" style="display: block; font-size: 11.5px">{{ definition.name }}</span>
                  <span class="muted" style="display: block; font-size: 9.5px; margin-top: 3px">
                    v{{ definition.version }} · {{ definition.rules.length }} 条件
                    <template v-if="definition.snapshot"> · {{ definition.snapshot.patient_count }} 人</template>
                  </span>
                </span>
                <ArrowRight :size="13" />
              </button>
            </AsyncState>
          </div>
        </div>
      </aside>

      <main class="cohort-result">
        <AsyncState
          :loading="loadingSnapshot || evaluating && !result"
          :error="resultError && !result"
          :empty="!result && !evaluating"
          :min-height="520"
          empty-title="尚未运行队列"
          empty-description="使用左侧规则构建器定义研究人群，或打开最近保存的队列快照。"
          error-title="队列结果读取失败"
          @retry="result ? openSnapshot(result.snapshot_id) : evaluate"
        >
          <template v-if="result">
            <div class="card card-pad">
              <div class="flex items-start justify-between gap-12" style="flex-wrap: wrap">
                <div>
                  <h2 style="font-size: 17px; font-weight: 650">{{ result.name || name }}</h2>
                  <p class="muted mt-8" style="font-size: 11px">{{ result.description || description || '未填写研究说明' }}</p>
                </div>
                <StatusBadge status="succeeded" label="快照已固定" />
              </div>
              <div class="flex gap-12 mt-12" style="flex-wrap: wrap; color: var(--muted); font-size: 10px">
                <span class="mono">{{ result.snapshot_id }}</span>
                <span>{{ formatDateTime(result.created_at) }}</span>
                <span class="mono">rules_hash: {{ result.rules_hash.slice(0, 18) }}{{ result.rules_hash.length > 18 ? '…' : '' }}</span>
              </div>
            </div>

            <div v-if="result.notice" class="alert alert-warning mt-12"><Info :size="14" />{{ result.notice }}</div>

            <div class="cohort-summary">
              <div class="card cohort-stat"><div class="cohort-stat-value">{{ result.patient_count }}</div><div class="cohort-stat-label">最终纳入患者</div></div>
              <div class="card cohort-stat"><div class="cohort-stat-value">{{ result.steps.reduce((sum, step) => sum + step.excluded_count, 0) }}</div><div class="cohort-stat-label">各步累计排除人次</div></div>
              <div class="card cohort-stat"><div class="cohort-stat-value">{{ result.steps.length }}</div><div class="cohort-stat-label">顺序筛选步骤</div></div>
            </div>

            <div class="card">
              <div class="card-header">
                <div><h3 class="card-title"><Layers3 :size="15" /> 队列 attrition · 逐步筛选</h3><p class="card-description">绿色为剩余人数，浅色为本步排除人数；悬停查看输入与排除明细。</p></div>
                <span class="badge badge-neutral">有序规则</span>
              </div>
              <BaseChart :option="attritionOption" :empty="!result.steps.length" :height="attritionHeight" />
              <div class="table-wrap">
                <table class="data-table">
                  <thead><tr><th>步骤</th><th>规则</th><th>进入</th><th>排除</th><th>剩余</th></tr></thead>
                  <tbody>
                    <tr v-for="step in result.steps" :key="`${step.index}-${step.field}`">
                      <td class="mono">{{ step.index + 1 }}</td>
                      <td class="cell-primary">{{ step.label }}</td>
                      <td class="numeric">{{ step.input_count }}</td>
                      <td class="numeric" style="color: var(--orange)">−{{ step.excluded_count }}</td>
                      <td class="numeric strong">{{ step.remaining_count }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>

            <div class="cohort-chart-grid">
              <section class="card">
                <div class="card-header"><h3 class="card-title">性别分布</h3><UsersRound :size="15" color="#8ba199" /></div>
                <BaseChart :option="genderOption" :empty="!result.distribution.gender.length" height="225px" />
              </section>
              <section class="card">
                <div class="card-header"><h3 class="card-title">年龄段分布</h3><Beaker :size="15" color="#8ba199" /></div>
                <BaseChart :option="ageOption" :empty="!result.distribution.age_bands.length" height="225px" />
              </section>
            </div>

            <section class="card">
              <div class="card-header"><div><h3 class="card-title">主要诊断分布</h3><p class="card-description">队列成员主要诊断聚合</p></div></div>
              <BaseChart :option="diagnosisOption" :empty="!result.distribution.diagnoses.length" height="260px" />
            </section>

            <section class="card mt-16">
              <div class="card-header"><div><h3 class="card-title">队列成员</h3><p class="card-description">点击患者进入授权范围内的诊疗轨迹</p></div><span class="badge badge-teal">{{ result.members.length }} 条可见</span></div>
              <AsyncState :empty="!result.members.length" compact empty-title="最终队列为空" empty-description="请放宽至少一个筛选条件后重新运行。">
                <div class="table-wrap">
                  <table class="data-table">
                    <thead><tr><th>患者</th><th>性别 / 年龄</th><th>主要诊断</th><th>数据源</th><th>事件数</th><th></th></tr></thead>
                    <tbody>
                      <tr v-for="member in result.members" :key="member.patient_id" class="clickable" @click="openPatient(member)">
                        <td><div class="flex items-center gap-8"><span class="search-avatar">{{ initials(member.display_label) }}</span><div><div class="cell-primary">{{ member.display_label }}</div><div class="cell-secondary mono">{{ member.patient_id }}</div></div></div></td>
                        <td>{{ genderLabel(member.gender) }} · {{ member.age ?? '—' }} 岁</td>
                        <td style="max-width: 240px"><div class="ellipsis">{{ member.primary_diagnosis || '未记录' }}</div></td>
                        <td><span v-if="member.is_synthetic" class="badge synthetic-mark">合成</span><span v-else class="muted">MIMIC-IV</span></td>
                        <td class="numeric">{{ formatNumber(member.event_count) }}</td>
                        <td class="cell-actions"><ArrowRight :size="14" /></td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </AsyncState>
            </section>
          </template>
        </AsyncState>
      </main>
    </div>
  </div>
</template>

<style scoped>
.cohort-definition {
  display: flex;
  width: 100%;
  gap: 8px;
  align-items: center;
  padding: 9px 7px;
  border: 0;
  border-bottom: 1px solid #edf2f0;
  color: var(--ink-2);
  background: transparent;
  text-align: left;
}
.cohort-definition:hover { background: #f0f7f4; }
.cohort-definition:last-child { border-bottom: 0; }
</style>
