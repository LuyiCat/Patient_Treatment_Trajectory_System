<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { EChartsOption } from 'echarts'
import {
  ArrowRight,
  Bot,
  ChevronDown,
  History,
  Info,
  LoaderCircle,
  MessageSquareText,
  Play,
  Send,
  Sparkles,
  UserRound,
} from 'lucide-vue-next'
import { nlqApi, patientApi } from '@/api'
import { getErrorMessage } from '@/api/client'
import type { NLQTask, PatientSummary } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { useUiStore } from '@/stores/ui'
import { formatDateTime, formatNumber, safeJson } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import BaseChart from '@/components/BaseChart.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const auth = useAuthStore()
const patientStore = usePatientStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()

const examples = ref<string[]>([])
const examplesLoading = ref(true)
const examplesError = ref<unknown>(null)
const question = ref('')
const selectedPatientId = ref(typeof route.query.patient_id === 'string' ? route.query.patient_id : '')
const patients = ref<PatientSummary[]>([])
const patientsLoading = ref(false)
const currentTask = ref<NLQTask | null>(null)
const tasks = ref<NLQTask[]>([])
const submitting = ref(false)
const polling = ref(false)
const submitError = ref('')
const pollError = ref('')
const answerSuffix = ref('')
const composer = ref<HTMLTextAreaElement | null>(null)
let pollTimer: number | undefined
let pollController: AbortController | null = null
let pollSeq = 0
let stopped = false

const suggestions = computed(() => {
  if (examples.value.length) return examples.value
  return [
    '入院后肌酐趋势如何？',
    '肌酐异常的患者队列有多少？',
    '白细胞和感染诊断之间有什么关系？',
    '当前患者使用了哪些药物？',
  ]
})

const isWorking = computed(() => ['queued', 'planned', 'running'].includes(currentTask.value?.status ?? '') || submitting.value)
const progress = computed(() => currentTask.value?.progress ?? (submitting.value ? 8 : 0))

const taskErrorText = computed(() => {
  const error = currentTask.value?.error
  if (!error) return '查询执行失败，请调整问题后重试。'
  return typeof error === 'string' ? error : error.message ?? '查询执行失败'
})

const resultRows = computed<Record<string, unknown>[]>(() => {
  const rows = currentTask.value?.result?.rows
  return Array.isArray(rows) ? rows : []
})

const resultColumns = computed(() => {
  const columns = currentTask.value?.result?.columns
  if (columns?.length) return columns
  return resultRows.value.length ? Object.keys(resultRows.value[0]).slice(0, 8) : []
})

const stats = computed(() => {
  const raw = currentTask.value?.result?.stats
  if (!raw) return []
  const labels: Record<string, string> = {
    patient_count: '患者数', initial_count: '初始人数', rule_count: '规则数', count: '记录数',
    min: '最小值', max: '最大值', first: '首次', last: '末次', change: '变化量',
  }
  return Object.entries(raw).slice(0, 6).map(([key, value]) => ({
    key, label: labels[key] ?? key, value: typeof value === 'number' ? formatNumber(value, 2) : String(value),
  }))
})

const chart = computed(() => currentTask.value?.chart_spec)

const chartOption = computed<EChartsOption>(() => {
  const spec = chart.value
  if (!spec) return {}
  const rawData = Array.isArray(spec.data) ? spec.data : []
  if (spec.chart_type === 'funnel') {
    return {
      tooltip: { trigger: 'item', formatter: '{b}<br/>剩余 {c} 人' },
      series: [{
        type: 'funnel', left: '8%', right: '8%', top: 20, bottom: 20, minSize: '18%',
        label: { color: '#405b56', fontSize: 11, formatter: '{b} · {c}' },
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        data: rawData.map((row, index) => ({
          name: String(row.label ?? `步骤 ${index + 1}`), value: Number(row.remaining_count ?? 0),
          itemStyle: { color: ['#0f766e', '#2c8a7e', '#55a094', '#7db5a9', '#a4c9c0'][index % 5] },
        })),
      }],
    }
  }
  if (spec.chart_type === 'bar') {
    const xKey = spec.x ?? 'name'
    const yKey = spec.y ?? 'value'
    return {
      grid: { left: 20, right: 24, top: 24, bottom: 50, containLabel: true },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: rawData.map((row) => String(row[xKey] ?? '')), axisLabel: { color: '#6f857e', fontSize: 10, rotate: 20 }, axisTick: { show: false } },
      yAxis: { type: 'value', splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } } },
      series: [{ type: 'bar', data: rawData.map((row) => Number(row[yKey] ?? 0)), itemStyle: { color: '#0f766e', borderRadius: [4, 4, 0, 0] }, barMaxWidth: 38 }],
    }
  }
  const xKey = spec.x ?? 'event_time'
  const yKey = spec.y ?? 'value'
  const points = rawData.map((row) => ({
    time: String(row[xKey] ?? row.event_time ?? ''),
    value: Number(row[yKey] ?? row.value ?? 0),
    flag: String(row.flag ?? ''),
    evidence: row.evidence_ref,
  })).filter((point) => Number.isFinite(point.value))
  return {
    grid: { left: 20, right: 25, top: 28, bottom: 55, containLabel: true },
    tooltip: {
      trigger: 'axis', backgroundColor: '#102e2a', borderWidth: 0, textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: (params: unknown) => {
        const list = params as Array<{ dataIndex: number }>
        const point = points[list[0]?.dataIndex]
        return point ? `${formatDateTime(point.time, true)}<br/><b>${point.value} ${spec.unit ?? ''}</b>${point.flag ? `<br/>${point.flag}` : ''}` : ''
      },
    },
    xAxis: {
      type: 'category', boundaryGap: false, data: points.map((p) => formatDateTime(p.time)),
      axisLabel: { color: '#7b9189', fontSize: 9.5, rotate: points.length > 8 ? 28 : 0, hideOverlap: true },
      axisTick: { show: false }, axisLine: { lineStyle: { color: '#dfe8e4' } },
    },
    yAxis: {
      type: 'value', scale: true, splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } },
      axisLabel: { color: '#7b9189', fontSize: 10 },
    },
    series: [{
      type: 'line', smooth: 0.18, symbol: 'circle', symbolSize: 7,
      data: points.map((point) => ({ value: point.value, itemStyle: { color: point.flag && !['normal', 'N', ''].includes(point.flag) ? '#c2410c' : '#0f766e' } })),
      lineStyle: { color: '#0f766e', width: 2 },
      areaStyle: { color: 'rgba(15,118,110,0.09)' },
      markLine: spec.ref_low !== undefined && spec.ref_low !== null || spec.ref_high !== undefined && spec.ref_high !== null ? {
        silent: true, symbol: 'none', lineStyle: { color: '#c7a27d', type: 'dashed' },
        data: [
          ...(spec.ref_low !== undefined && spec.ref_low !== null ? [{ yAxis: Number(spec.ref_low), name: '下限' }] : []),
          ...(spec.ref_high !== undefined && spec.ref_high !== null ? [{ yAxis: Number(spec.ref_high), name: '上限' }] : []),
        ],
      } : undefined,
    }],
  }
})

async function loadExamples() {
  examplesLoading.value = true
  examplesError.value = null
  try {
    examples.value = (await nlqApi.examples()).examples
  } catch (error) {
    examplesError.value = error
  } finally {
    examplesLoading.value = false
  }
}

async function loadPatients() {
  patientsLoading.value = true
  try {
    const result = await patientApi.list({ purpose: auth.purpose, limit: 100 })
    patients.value = result.items
    if (!selectedPatientId.value && patientStore.currentPatientId) selectedPatientId.value = patientStore.currentPatientId
    if (!selectedPatientId.value && route.query.patient_id) selectedPatientId.value = String(route.query.patient_id)
  } catch {
    // 全局搜索仍可使用；患者范围可留空，由问题或澄清确定。
  } finally {
    patientsLoading.value = false
  }
}

function useExample(example: string) {
  question.value = example
  const explicit = example.match(/P-[A-Z0-9]+(?:-[A-Z0-9]+)*/)?.[0]
  if (explicit) selectedPatientId.value = explicit
  void submit()
}

function stopPolling() {
  window.clearTimeout(pollTimer)
  pollController?.abort()
  pollController = null
  pollSeq += 1
  polling.value = false
}

function schedulePoll(taskId: string, delay = 650) {
  if (stopped) return
  window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(() => void pollTask(taskId), delay)
}

async function pollTask(taskId: string) {
  if (stopped) return
  pollController?.abort()
  pollController = new AbortController()
  const seq = ++pollSeq
  polling.value = true
  pollError.value = ''
  try {
    const task = await nlqApi.get(taskId)
    if (seq !== pollSeq) return
    currentTask.value = task
    upsertTask(task)
    if (['queued', 'planned', 'running'].includes(task.status)) {
      schedulePoll(taskId, Math.min(2200, 650 + (task.progress ?? 0) * 8))
    } else {
      polling.value = false
      if (task.status === 'succeeded') ui.success('查询完成，结果已关联可核验证据')
      if (task.status === 'failed') ui.error(taskErrorText.value)
    }
  } catch (error) {
    if (seq !== pollSeq || patientStore.isStaleError(error)) return
    pollError.value = getErrorMessage(error, '任务状态更新失败')
    schedulePoll(taskId, 2500)
  }
}

function upsertTask(task: NLQTask) {
  const index = tasks.value.findIndex((item) => item.task_id === task.task_id)
  if (index >= 0) tasks.value[index] = task
  else tasks.value.unshift(task)
  tasks.value = tasks.value.slice(0, 12)
}

async function submit(clarificationValue?: string) {
  const text = question.value.trim()
  if (!text || submitting.value) return
  stopPolling()
  submitting.value = true
  submitError.value = ''
  pollError.value = ''
  answerSuffix.value = clarificationValue ? `已选择：${clarificationValue}` : ''
  try {
    const task = await nlqApi.create({
      question: text,
      patient_id: selectedPatientId.value || undefined,
      purpose: auth.purpose,
      clarification_value: clarificationValue,
    })
    currentTask.value = task
    upsertTask(task)
    if (task.status === 'clarification_required' || task.status === 'succeeded' || task.status === 'failed') {
      if (task.status === 'failed') ui.error(taskErrorText.value)
    } else {
      schedulePoll(task.task_id)
    }
  } catch (error) {
    submitError.value = getErrorMessage(error, '无法提交查询任务')
  } finally {
    submitting.value = false
  }
}

function chooseClarification(value: string, label: string) {
  selectedPatientId.value = value
  answerSuffix.value = `补充选择：${label}`
  void submit(value)
}

function openTask(task: NLQTask) {
  stopPolling()
  currentTask.value = task
  question.value = task.question
  if (['queued', 'planned', 'running'].includes(task.status)) schedulePoll(task.task_id, 200)
}

function openEvidence(evidenceId: string) {
  void router.push({ name: 'reviews', query: { evidence_id: evidenceId } })
}

function openSnapshot(snapshotId?: string) {
  if (!snapshotId) return
  patientStore.saveLastSnapshot(snapshotId)
  void router.push({ name: 'cohorts', query: { snapshot_id: snapshotId } })
}

function onComposerKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void submit()
  }
}

watch(selectedPatientId, (value) => {
  if (value) {
    const patient = patients.value.find((item) => item.patient_id === value)
    if (patient) patientStore.setCurrentPatient(patient)
    void router.replace({ query: { ...route.query, patient_id: value } })
  }
})

onMounted(() => {
  void loadExamples()
  void loadPatients()
  if (!selectedPatientId.value && patientStore.currentPatientId) selectedPatientId.value = patientStore.currentPatientId
})

onBeforeUnmount(() => {
  stopped = true
  stopPolling()
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <div class="breadcrumb"><span>研究工具</span><span>/</span><span>自然语言查询</span></div>
        <h1 class="page-title"><MessageSquareText :size="21" color="#0f766e" /> 智能问答</h1>
        <p class="page-subtitle">将临床问题转为可审计查询计划；结果保留数据范围、统计口径与证据引用。</p>
      </div>
      <span class="badge badge-teal"><Sparkles :size="12" /> 确定性模板 + 受约束解析</span>
    </div>

    <div class="nlq-layout">
      <aside class="card nlq-sidebar">
        <div class="card-header">
          <div><h2 class="card-title"><Sparkles :size="14" /> 示例问题</h2><p class="card-description">点击示例直接运行</p></div>
        </div>
        <div class="card-body">
          <AsyncState :loading="examplesLoading" :error="examplesError" :empty="false" compact @retry="loadExamples">
            <div class="example-list">
              <button v-for="example in suggestions" :key="example" class="example-button" @click="useExample(example)">
                {{ example }}<ArrowRight :size="12" style="float: right; margin-top: 4px; color: #8aa199" />
              </button>
            </div>
          </AsyncState>
        </div>
        <div class="card-header" style="border-top: 1px solid var(--line)">
          <h2 class="card-title"><History :size="14" /> 本次会话任务</h2>
          <span class="badge badge-neutral">{{ tasks.length }}</span>
        </div>
        <div class="card-body" style="padding-top: 10px">
          <div v-if="!tasks.length" class="muted" style="font-size: 11px; padding: 6px 2px">提交问题后，可在此切换查看任务。</div>
          <div v-else class="task-list">
            <button v-for="task in tasks" :key="task.task_id" class="task-button" :class="{ active: currentTask?.task_id === task.task_id }" @click="openTask(task)">
              <span class="task-question">{{ task.question }}</span>
              <span class="task-status flex items-center gap-6">
                <StatusBadge :status="task.status" dot /> <span class="mono">{{ task.task_id.slice(-6) }}</span>
              </span>
            </button>
          </div>
        </div>
      </aside>

      <section class="card nlq-conversation">
        <div class="nlq-messages">
          <div v-if="!currentTask" class="nlq-welcome">
            <div class="nlq-welcome-icon"><Bot :size="26" /></div>
            <h2>今天想从诊疗轨迹中了解什么？</h2>
            <p>可以询问单个患者的检验趋势、用药和诊断，也可以统计授权范围内的队列。<br />涉及患者但未指定身份时，我会先请求澄清。</p>
            <div class="flex gap-8 mt-16" style="justify-content: center; flex-wrap: wrap">
              <span class="chip">检验趋势</span><span class="chip">用药与诊断</span><span class="chip">队列计数</span><span class="chip">证据追溯</span>
            </div>
          </div>

          <template v-else>
            <div class="message-user">
              <div class="message-user-bubble">
                {{ currentTask.question }}
                <div v-if="answerSuffix" style="margin-top: 6px; color: #b8ddd1; font-size: 10.5px">{{ answerSuffix }}</div>
              </div>
            </div>

            <div class="message-assistant">
              <div class="message-ai-avatar"><Bot :size="16" /></div>
              <div class="message-ai-body">
                <div class="message-ai-head flex items-center gap-8">
                  <strong>MedTrace Query</strong>
                  <StatusBadge :status="currentTask.status" dot />
                  <span class="mono">{{ currentTask.task_id }}</span>
                </div>

                <div v-if="isWorking" class="query-progress">
                  <div class="flex items-center gap-8">
                    <LoaderCircle class="spinner" :size="15" color="#0f766e" />
                    <span class="strong" style="font-size: 12px">{{ currentTask.status === 'planned' ? '查询计划已生成，正在执行…' : currentTask.status === 'queued' ? '任务已进入队列…' : '正在读取授权数据并核验证据…' }}</span>
                    <span class="tnum muted" style="margin-left: auto">{{ progress }}%</span>
                  </div>
                  <div class="progress-track"><div class="progress-bar" :style="{ width: `${Math.max(5, progress)}%` }" /></div>
                  <div class="progress-steps">
                    <span class="progress-step done"><Play :size="11" /> 理解问题</span>
                    <span class="progress-step" :class="{ done: progress >= 20 }"><Play :size="11" /> 生成计划</span>
                    <span class="progress-step" :class="{ done: progress >= 70 }"><Play :size="11" /> 执行查询</span>
                    <span class="progress-step" :class="{ done: progress >= 100 }"><Play :size="11" /> 汇总结果</span>
                  </div>
                </div>

                <div v-else-if="currentTask.status === 'clarification_required' && currentTask.clarification" class="clarification-box">
                  <div class="strong" style="color: #705018; font-size: 12.5px">{{ currentTask.clarification.question }}</div>
                  <div class="clarification-options">
                    <button v-for="option in currentTask.clarification.options" :key="option.value" class="clarification-option" @click="chooseClarification(option.value, option.label)">
                      {{ option.label }}
                    </button>
                  </div>
                  <p class="field-hint" style="color: #947642">选择后将沿用原问题提交，并补充 patient_id。</p>
                </div>

                <div v-else-if="currentTask.status === 'failed'" class="alert alert-danger">
                  <Info :size="15" /><div><strong>查询未能完成</strong><div class="mt-8">{{ taskErrorText }}</div><button class="btn btn-sm mt-12" @click="submit()">重新执行</button></div>
                </div>

                <div v-else-if="currentTask.status === 'succeeded' && currentTask.result" class="nlq-result">
                  <h3 class="nlq-result-title">{{ currentTask.result.title || chart?.title || '查询结果' }}</h3>
                  <p class="nlq-summary">{{ currentTask.result.summary || '查询已完成。' }}</p>

                  <div v-if="stats.length" class="nlq-stats">
                    <div v-for="stat in stats" :key="stat.key" class="nlq-stat"><strong>{{ stat.value }}</strong><span>{{ stat.label }}</span></div>
                  </div>

                  <div v-if="chart && ['line', 'bar', 'funnel'].includes(chart.chart_type)" class="card mt-12" style="box-shadow: none">
                    <BaseChart :option="chartOption" :empty="!chart.data?.length && !chart.series?.length" height="310px" />
                  </div>

                  <div v-if="resultRows.length" class="table-wrap mt-12" style="max-height: 390px; border: 1px solid var(--line); border-radius: 8px">
                    <table class="data-table">
                      <thead><tr><th v-for="column in resultColumns" :key="column">{{ column }}</th></tr></thead>
                      <tbody>
                        <tr v-for="(row, rowIndex) in resultRows.slice(0, 100)" :key="rowIndex">
                          <td v-for="column in resultColumns" :key="column" style="max-width: 260px">
                            <div v-if="column === 'evidence_ref' && row[column]" class="ellipsis">
                              <button class="evidence-ref" style="cursor: pointer" @click="openEvidence(String(row[column]))">{{ String(row[column]) }}</button>
                            </div>
                            <div v-else class="ellipsis" :title="String(row[column] ?? '')">
                              {{ column.includes('time') ? formatDateTime(String(row[column] ?? '')) : typeof row[column] === 'object' ? safeJson(row[column]) : String(row[column] ?? '—') }}
                            </div>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div v-if="resultRows.length > 100" class="table-footer">仅展示前 100 行，完整数据可通过导出功能获取。</div>
                  </div>

                  <div v-if="currentTask.result.evidence_ids?.length" class="mt-12">
                    <div class="drawer-section-title">证据引用 · {{ currentTask.result.evidence_ids.length }}</div>
                    <div class="evidence-refs">
                      <button v-for="evidenceId in [...new Set(currentTask.result.evidence_ids.filter(Boolean))].slice(0, 16)" :key="evidenceId" class="evidence-ref" @click="openEvidence(evidenceId)">{{ evidenceId }}</button>
                    </div>
                  </div>

                  <button v-if="(chart?.snapshot_id || currentTask.result.rows?.[0]?.snapshot_id)" class="btn btn-sm mt-12" @click="openSnapshot(chart?.snapshot_id ?? String(currentTask.result?.rows?.[0]?.snapshot_id ?? ''))">
                    在队列研究中打开快照 <ArrowRight :size="13" />
                  </button>

                  <details class="plan-disclosure">
                    <summary class="flex items-center gap-6"><ChevronDown :size="12" /> 查看查询计划与审计口径</summary>
                    <pre class="plan-json">{{ safeJson(currentTask.plan) }}</pre>
                  </details>
                </div>

                <AsyncState v-else :empty="true" empty-title="任务已结束，但未返回结果" compact />

                <div v-if="pollError" class="alert alert-warning mt-12">
                  <Info :size="14" /><span>{{ pollError }}；将自动重试状态查询。</span>
                </div>
                <div v-if="submitError" class="alert alert-danger mt-12">{{ submitError }}</div>
              </div>
            </div>
          </template>
        </div>

        <div class="nlq-composer">
          <div class="composer-context">
            <UserRound :size="12" />
            <span>患者范围</span>
            <select v-model="selectedPatientId" :disabled="patientsLoading" aria-label="选择问答患者">
              <option value="">不指定 / 由问题识别或澄清</option>
              <option v-for="patient in patients" :key="patient.patient_id" :value="patient.patient_id">
                {{ patient.display_label }} · {{ patient.patient_id }}
              </option>
            </select>
            <span style="margin-left: auto" class="nowrap">Enter 发送 · Shift + Enter 换行</span>
          </div>
          <div class="composer-box">
            <textarea
              ref="composer"
              v-model="question"
              rows="1"
              maxlength="2000"
              placeholder="询问检验趋势、用药、诊断或队列人数…"
              aria-label="输入自然语言问题"
              @keydown="onComposerKeydown"
            />
            <button class="btn btn-primary" :disabled="!question.trim() || submitting" @click="submit()">
              <LoaderCircle v-if="submitting" :size="15" class="spinner" /><Send v-else :size="15" />
              {{ submitting ? '提交中' : '发送' }}
            </button>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
