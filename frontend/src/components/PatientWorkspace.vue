<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { EChartsOption } from 'echarts'
import {
  Activity,
  ArrowUpRight,
  CalendarDays,
  ChevronRight,
  Download,
  FlaskConical,
  Network,
  Info,
  Pill,
  RefreshCw,
  Stethoscope,
} from 'lucide-vue-next'
import { exportApi, patientApi } from '@/api'
import { getErrorMessage } from '@/api/client'
import type {
  Encounter,
  GraphNode,
  GraphResponse,
  LabSeries,
  LabsResponse,
  PatientSummary,
  TimelineEvent,
} from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { useUiStore } from '@/stores/ui'
import { EVENT_TYPES, eventTypeColor, eventTypeLabel } from '@/utils/labels'
import {
  formatDate,
  formatDateTime,
  formatNumber,
  formatShortDateTime,
  genderLabel,
  initials,
  fromInputDateTime,
  downloadBlob,
} from '@/utils/format'
import AsyncState from './AsyncState.vue'
import BaseChart from './BaseChart.vue'
import EvidenceDrawer from './EvidenceDrawer.vue'

const props = defineProps<{ patient: PatientSummary; encounters: Encounter[] }>()
const auth = useAuthStore()
const patientStore = usePatientStore()
const ui = useUiStore()

const events = ref<TimelineEvent[]>([])
const timelineLoading = ref(true)
const loadingMore = ref(false)
const timelineError = ref<unknown>(null)
const hasMore = ref(false)
const nextCursor = ref<string | null>(null)
const queryMeta = ref<{ snapshot?: string; query_hash?: string; policy_version?: string }>({})
const activeKinds = ref<string[]>(EVENT_TYPES.map((item) => item.value))
const startInput = ref('')
const endInput = ref('')
const activeTab = ref<'labs' | 'treatments' | 'graph' | 'table'>('labs')
const selectedEventId = ref('')
const drawerOpen = ref(false)
const drawerNode = ref<GraphNode | null>(null)
const drawerEvidenceId = ref('')
const exporting = ref(false)

const labs = ref<LabSeries[]>([])
const treatments = ref<TimelineEvent[]>([])
const labsLoading = ref(false)
const labsError = ref<unknown>(null)
const selectedConcept = ref('')
const graph = ref<GraphResponse | null>(null)
const graphLoading = ref(false)
const graphError = ref<unknown>(null)
const graphHops = ref(2)
const tabLoaded = ref<Record<string, boolean>>({})

let timelineController: AbortController | null = null
let labController: AbortController | null = null
let graphController: AbortController | null = null
let timelineSeq = 0
let labSeq = 0
let graphSeq = 0

const availableKinds = computed(() => {
  const kinds = new Set(events.value.map((event) => event.event_type))
  if (!kinds.size) return EVENT_TYPES.filter((item) => !['icu'].includes(item.value))
  return EVENT_TYPES.filter((item) => kinds.has(item.value) || !['icu', 'vital', 'intake_output'].includes(item.value))
})

const visibleEvents = computed(() =>
  events.value.filter((event) => activeKinds.value.includes(event.event_type)),
)

const range = computed(() => {
  const times = events.value.map((event) => new Date(event.event_time.replace(' ', 'T')).getTime()).filter(Number.isFinite)
  if (!times.length) return { min: 0, max: 1, span: 1 }
  let min = Math.min(...times)
  let max = Math.max(...times)
  if (min === max) {
    min -= 3600_000
    max += 3600_000
  }
  const pad = Math.max((max - min) * 0.035, 60_000)
  return { min: min - pad, max: max + pad, span: max - min + pad * 2 }
})

const axisTicks = computed(() => Array.from({ length: 5 }, (_, index) => {
  const ratio = index / 4
  const time = range.value.min + range.value.span * ratio
  const date = new Date(time)
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return { ratio: ratio * 100, label: `${month}-${day} ${hour}:${minute}` }
}))

const lanes = computed(() => {
  const order = ['encounter', 'diagnosis', 'lab', 'medication', 'procedure', 'note', 'vital', 'intake_output', 'icu']
  const groups = order
    .map((type) => {
      const all = visibleEvents.value.filter((event) => event.event_type === type)
      // Dense ICU series must not create thousands of absolutely positioned nodes.
      const maxMarkers = ['vital', 'intake_output'].includes(type) ? 120 : 240
      return {
        type,
        label: eventTypeLabel(type),
        color: eventTypeColor(type),
        events: all.slice(0, maxMarkers),
        total: all.length,
        hidden: Math.max(0, all.length - maxMarkers),
      }
    })
    .filter((lane) => lane.events.length)
  for (const event of visibleEvents.value) {
    if (!order.includes(event.event_type)) {
      const existing = groups.find((lane) => lane.type === event.event_type)
      if (existing) existing.events.push(event)
      else groups.push({ type: event.event_type, label: eventTypeLabel(event.event_type), color: eventTypeColor(event.event_type), events: [event], total: 1, hidden: 0 })
    }
  }
  return groups
})

const stats = computed(() => {
  const source = events.value
  return [
    { label: '检验记录', value: source.filter((e) => e.event_type === 'lab').length, icon: FlaskConical, tone: '' },
    { label: '用药 / 操作', value: source.filter((e) => ['medication', 'procedure'].includes(e.event_type)).length, icon: Pill, tone: 'blue' },
    { label: '诊断记录', value: source.filter((e) => e.event_type === 'diagnosis').length, icon: Stethoscope, tone: 'purple' },
    { label: '异常标记', value: source.filter(isAbnormal).length, icon: Activity, tone: 'orange' },
  ]
})

const latestEncounter = computed(() => props.encounters[0] ?? props.patient.encounters?.[0] ?? null)
const selectedSeries = computed(() => labs.value.find((series) => series.concept_id === selectedConcept.value) ?? labs.value[0] ?? null)

const selectedEvent = computed(() => events.value.find((event) => event.event_id === selectedEventId.value) ?? patientStore.selectedEvent)

const labOption = computed<EChartsOption>(() => {
  const series = selectedSeries.value
  if (!series) return {}
  const values = series.points.map((point) => point.value)
  const low = series.ref_low ?? Math.min(...values)
  const high = series.ref_high ?? Math.max(...values)
  const padding = Math.max((high - low) * 0.22, Math.abs(high || 1) * 0.08, 1)
  return {
    animationDuration: 350,
    grid: { left: 18, right: 26, top: 28, bottom: 54, containLabel: true },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#102e2a',
      borderWidth: 0,
      textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: (params: unknown) => {
        const list = params as Array<{ dataIndex: number }>
        if (!list.length) return ''
        const point = series.points[list[0].dataIndex]
        if (!point) return ''
        return `${formatDateTime(point.event_time, true)}<br/><b>${point.value} ${point.unit ?? series.unit ?? ''}</b>${point.flag && point.flag !== 'normal' ? `<br/><span style="color:#f5ad86">${point.flag}</span>` : ''}<br/><span style="color:#9fbcb1">${point.event_id}</span>`
      },
    },
    xAxis: {
      type: 'category',
      data: series.points.map((point) => formatShortDateTime(point.event_time)),
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#dfe8e4' } },
      axisTick: { show: false },
      axisLabel: { color: '#829890', fontSize: 9.5, hideOverlap: true, rotate: series.points.length > 10 ? 28 : 0 },
    },
    yAxis: {
      type: 'value',
      scale: true,
      min: Math.min(...values, low) - padding,
      max: Math.max(...values, high) + padding,
      splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } },
      axisLabel: { color: '#829890', fontSize: 10 },
    },
    series: [
      {
        name: series.display_name,
        type: 'line',
        data: series.points.map((point) => ({
          value: point.value,
          itemStyle: { color: isAbnormalFlag(point.flag) ? '#c2410c' : '#0f766e', borderColor: '#fff', borderWidth: 1.5 },
        })),
        smooth: 0.18,
        symbol: 'circle',
        symbolSize: 7,
        lineStyle: { width: 2, color: '#0f766e' },
        areaStyle: {
          color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(15,118,110,0.14)' }, { offset: 1, color: 'rgba(15,118,110,0.005)' }] },
        },
        markLine: series.ref_low !== null && series.ref_low !== undefined || series.ref_high !== null && series.ref_high !== undefined
          ? {
              silent: true,
              symbol: 'none',
              lineStyle: { color: '#c7a27d', type: 'dashed', width: 1 },
              label: { color: '#9a7651', fontSize: 9, formatter: '{b}' },
              data: [
                ...(series.ref_low !== null && series.ref_low !== undefined ? [{ yAxis: series.ref_low, name: `下限 ${series.ref_low}` }] : []),
                ...(series.ref_high !== null && series.ref_high !== undefined ? [{ yAxis: series.ref_high, name: `上限 ${series.ref_high}` }] : []),
              ],
            }
          : undefined,
      },
    ],
  }
})

const graphOption = computed<EChartsOption>(() => {
  if (!graph.value) return {}
  const categories = [
    { name: '患者' }, { name: '就诊' }, { name: '检验' }, { name: '用药' },
    { name: '诊断' }, { name: '操作' }, { name: '证据' }, { name: '事件' },
  ]
  const typeIndex: Record<string, number> = { patient: 0, encounter: 1, lab: 2, medication: 3, diagnosis: 4, procedure: 5, evidence: 6 }
  const colors = ['#102e2a', '#64748b', '#0f766e', '#2563eb', '#b45309', '#7c3aed', '#0891b2', '#78908a']
  return {
    animationDurationUpdate: 400,
    tooltip: {
      backgroundColor: '#102e2a', borderWidth: 0, textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: (params: unknown) => {
        const item = params as { dataType?: string; data?: { label?: string; type?: string; event_time?: string; status?: string } }
        if (item.dataType === 'edge') return '关联关系'
        return `${item.data?.label ?? ''}<br/><span style="color:#a7c3b8">${item.data?.type ?? ''}${item.data?.event_time ? ` · ${formatDateTime(item.data.event_time)}` : ''}</span>`
      },
    },
    legend: { bottom: 0, itemWidth: 7, itemHeight: 7, icon: 'circle', textStyle: { color: '#6c837b', fontSize: 10 }, data: categories.map((c) => c.name) },
    series: [{
      type: 'graph',
      layout: 'force',
      roam: true,
      draggable: true,
      categories,
      force: { repulsion: 210, edgeLength: [70, 145], gravity: 0.08 },
      label: { show: true, position: 'right', color: '#405b56', fontSize: 9.5, formatter: (params: unknown) => {
        const p = params as { data?: { display_label?: string } }
        const label = p.data?.display_label ?? ''
        return label.length > 18 ? `${label.slice(0, 18)}…` : label
      } },
      edgeSymbol: ['none', 'arrow'],
      edgeSymbolSize: [0, 5],
      lineStyle: { color: '#bdcec7', width: 1, curveness: 0.08, opacity: 0.8 },
      emphasis: { focus: 'adjacency', lineStyle: { width: 2, color: '#0f766e' } },
      data: graph.value.nodes.map((node) => ({
        id: node.id,
        name: node.id,
        display_label: node.label,
        type: node.type,
        event_time: node.event_time,
        status: node.status,
        concept_id: node.concept_id,
        category: typeIndex[node.type] ?? 7,
        symbolSize: node.type === 'patient' ? 48 : node.type === 'encounter' ? 34 : Math.min(28, 17 + Math.sqrt(node.label.length) * 1.4),
        itemStyle: { color: colors[typeIndex[node.type] ?? 7], borderColor: '#fff', borderWidth: 2, shadowBlur: 5, shadowColor: 'rgba(16,46,42,0.1)' },
      })),
      links: graph.value.edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        edge_type: edge.type,
        review_status: edge.review_status,
        label: { show: false, formatter: edge.label ?? '' },
      })),
    }],
  }
})

const tableEvents = computed(() => [...visibleEvents.value].sort((a, b) => b.event_time.localeCompare(a.event_time)))

function isAbnormal(event: TimelineEvent): boolean {
  return isAbnormalFlag(event.flag) || String(event.status ?? '').toLowerCase() === 'abnormal'
}

function isAbnormalFlag(flag?: string | null): boolean {
  if (!flag) return false
  const normalized = flag.toLowerCase()
  return !['normal', 'n', 'ok', '正常', ''].includes(normalized)
}

function eventPosition(event: TimelineEvent): { left: number; width?: number } {
  const time = new Date(event.event_time.replace(' ', 'T')).getTime()
  const left = ((time - range.value.min) / range.value.span) * 100
  if (!event.end_time) return { left: Math.max(1, Math.min(99, left)) }
  const end = new Date(event.end_time.replace(' ', 'T')).getTime()
  const width = Math.max(0.8, ((end - time) / range.value.span) * 100)
  return { left: Math.max(1, Math.min(98, left)), width: Math.min(99 - left, width) }
}

function eventStyle(event: TimelineEvent): Record<string, string> {
  const position = eventPosition(event)
  return {
    left: `${position.left}%`,
    width: position.width ? `${position.width}%` : '',
    '--event-color': eventTypeColor(event.event_type),
  } as Record<string, string>
}

function shortValue(event: TimelineEvent): string {
  if (event.value_num !== null && event.value_num !== undefined) return `${formatNumber(event.value_num, 1)}${event.value_unit ? ` ${event.value_unit}` : ''}`
  return event.value_label ?? ''
}

async function loadTimeline(reset = true) {
  if (!reset && (!hasMore.value || loadingMore.value)) return
  if (reset) {
    timelineController?.abort()
    timelineController = new AbortController()
    timelineSeq += 1
  }
  const seq = timelineSeq
  const signal = timelineController?.signal
  if (reset) {
    timelineLoading.value = true
    loadingMore.value = false
    timelineError.value = null
    events.value = []
    nextCursor.value = null
    hasMore.value = false
  } else {
    loadingMore.value = true
  }
  try {
    const page = await patientApi.timeline(props.patient.patient_id, {
      start: fromInputDateTime(startInput.value),
      end: fromInputDateTime(endInput.value),
      limit: 200,
      cursor: reset ? undefined : nextCursor.value ?? undefined,
      purpose: auth.purpose,
      signal,
    })
    if (seq !== timelineSeq) return
    events.value = reset ? page.events : [...events.value, ...page.events]
    nextCursor.value = page.next_cursor ?? null
    hasMore.value = page.has_more
    queryMeta.value = { snapshot: page.snapshot ?? undefined, query_hash: page.query_hash ?? undefined, policy_version: page.policy_version ?? undefined }
    if (reset) {
      const firstLab = events.value.find((event) => event.event_type === 'lab')
      selectedEventId.value = firstLab?.event_id ?? events.value[0]?.event_id ?? ''
      patientStore.selectEvent(events.value.find((event) => event.event_id === selectedEventId.value) ?? null)
      const dates = events.value.map((event) => event.event_time).sort()
      if (dates.length && !startInput.value && !endInput.value) {
        patientStore.setTimeRange(dates[0], dates[dates.length - 1])
      }
    }
  } catch (error) {
    if (seq !== timelineSeq || patientStore.isStaleError(error)) return
    if (reset) timelineError.value = error
    else ui.error(getErrorMessage(error, '加载更多事件失败'))
  } finally {
    if (seq === timelineSeq) {
      timelineLoading.value = false
      loadingMore.value = false
    }
  }
}

async function loadLabs() {
  labController?.abort()
  labController = new AbortController()
  const seq = ++labSeq
  labsLoading.value = true
  labsError.value = null
  try {
    const result: LabsResponse = await patientApi.labs(props.patient.patient_id, {
      start: fromInputDateTime(startInput.value),
      end: fromInputDateTime(endInput.value),
      purpose: auth.purpose,
      signal: labController.signal,
    })
    if (seq !== labSeq) return
    labs.value = result.series
    treatments.value = result.treatments
    if (!result.series.some((item) => item.concept_id === selectedConcept.value)) {
      selectedConcept.value = result.series[0]?.concept_id ?? ''
    }
    tabLoaded.value.labs = true
    tabLoaded.value.treatments = true
  } catch (error) {
    if (seq === labSeq && !patientStore.isStaleError(error)) labsError.value = error
  } finally {
    if (seq === labSeq) labsLoading.value = false
  }
}

async function loadGraph() {
  graphController?.abort()
  graphController = new AbortController()
  const seq = ++graphSeq
  graphLoading.value = true
  graphError.value = null
  try {
    const nextGraph = await patientApi.graph(props.patient.patient_id, auth.purpose, graphHops.value, graphController.signal)
    if (seq !== graphSeq) return
    graph.value = nextGraph
    tabLoaded.value.graph = true
  } catch (error) {
    if (seq === graphSeq && !patientStore.isStaleError(error)) graphError.value = error
  } finally {
    if (seq === graphSeq) graphLoading.value = false
  }
}

function switchTab(tab: 'labs' | 'treatments' | 'graph' | 'table') {
  activeTab.value = tab
  if ((tab === 'labs' || tab === 'treatments') && !tabLoaded.value.labs && !labsLoading.value) void loadLabs()
  if (tab === 'graph' && !tabLoaded.value.graph && !graphLoading.value) void loadGraph()
}

function selectEvent(event: TimelineEvent) {
  selectedEventId.value = event.event_id
  patientStore.selectEvent(event)
  drawerNode.value = null
  drawerEvidenceId.value = ''
  drawerOpen.value = true
}

function openEvidence(evidenceId: string) {
  drawerEvidenceId.value = evidenceId
  drawerNode.value = null
  drawerOpen.value = true
}

function onChartClick(params: unknown) {
  const item = params as { dataIndex?: number; seriesIndex?: number }
  if (activeTab.value === 'labs' && item.dataIndex !== undefined) {
    const point = selectedSeries.value?.points[item.dataIndex]
    const event = events.value.find((candidate) => candidate.event_id === point?.event_id)
    if (event) selectEvent(event)
    else if (point?.evidence_ref) openEvidence(point.evidence_ref)
  }
}

function onGraphClick(params: unknown) {
  const item = params as { dataType?: string; data?: GraphNode & { event_id?: string } }
  if (item.dataType !== 'node' || !item.data) return
  const node = item.data
  const eventId = (node as GraphNode & { event_id?: string }).event_id
  const event = events.value.find((candidate) => candidate.event_id === eventId || candidate.event_id === node.id)
  if (event) selectEvent(event)
  else {
    drawerNode.value = node
    drawerEvidenceId.value = node.type === 'evidence' ? node.id : ''
    patientStore.selectEvent(null)
    drawerOpen.value = true
  }
}

function toggleKind(kind: string) {
  activeKinds.value = activeKinds.value.includes(kind)
    ? activeKinds.value.filter((item) => item !== kind)
    : [...activeKinds.value, kind]
}

function resetFilters() {
  startInput.value = ''
  endInput.value = ''
  activeKinds.value = EVENT_TYPES.map((item) => item.value)
  void applyRange()
}

async function applyRange() {
  patientStore.setTimeRange(fromInputDateTime(startInput.value) ?? '', fromInputDateTime(endInput.value) ?? '')
  await Promise.all([loadTimeline(true), activeTab.value === 'graph' ? Promise.resolve() : loadLabs()])
  if (activeTab.value === 'graph') await loadGraph()
}

async function exportTimeline() {
  if (!auth.hasPermission('export:create') && !auth.isAdmin) {
    ui.error('当前角色没有导出权限')
    return
  }
  exporting.value = true
  try {
    const record = await exportApi.create({ export_type: 'timeline', patient_id: props.patient.patient_id, purpose: auth.purpose })
    const result = await exportApi.download(record.export_id, auth.purpose)
    downloadBlob(result.blob, result.filename)
    ui.success(`时间轴已导出 · ${record.row_count ?? 0} 条记录`)
  } catch (error) {
    ui.error(getErrorMessage(error, '导出失败'))
  } finally {
    exporting.value = false
  }
}

function encounterRange(encounter: Encounter): string {
  return `${formatDate(encounter.admittime)} → ${formatDate(encounter.dischtime) || '在院/未记录'}`
}

function ganttStyle(event: TimelineEvent): Record<string, string> {
  const start = range.value.min
  const span = range.value.span
  const eventStart = new Date(event.event_time.replace(' ', 'T')).getTime()
  const eventEnd = event.end_time ? new Date(event.end_time.replace(' ', 'T')).getTime() : eventStart + 3600_000 * 12
  const left = Math.max(0, ((eventStart - start) / span) * 100)
  const width = Math.max(0.7, Math.min(100 - left, ((eventEnd - eventStart) / span) * 100))
  return { left: `${left}%`, width: `${width}%`, background: eventTypeColor(event.event_type) }
}

watch(
  () => props.patient.patient_id,
  () => {
    startInput.value = ''
    endInput.value = ''
    selectedConcept.value = ''
    graph.value = null
    labs.value = []
    tabLoaded.value = {}
    activeTab.value = 'labs'
    void loadTimeline(true)
    void loadLabs()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  timelineSeq += 1
  labSeq += 1
  graphSeq += 1
  timelineController?.abort()
  labController?.abort()
  graphController?.abort()
})
</script>

<template>
  <div class="patient-main-inner">
    <section class="card patient-banner">
      <div class="patient-banner-top">
        <div class="patient-identity">
          <div class="patient-large-avatar">{{ initials(patient.display_label) }}</div>
          <div style="min-width: 0">
            <div class="patient-name-line">
              <h1 class="patient-name">{{ patient.display_label || patient.patient_id }}</h1>
              <span v-if="patient.is_synthetic" class="badge synthetic-mark">合成病例</span>
              <span v-else class="badge badge-neutral">MIMIC-IV</span>
              <span class="mono muted" style="font-size: 10px">{{ patient.patient_id }}</span>
            </div>
            <div class="patient-demographics">
              <span>{{ genderLabel(patient.gender) }} · {{ patient.age ?? '年龄未知' }} 岁</span>
              <span><Stethoscope :size="12" /> {{ patient.primary_diagnosis || '主要诊断未记录' }}</span>
              <span><Activity :size="12" /> {{ patient.event_count ?? '—' }} 条总事件</span>
            </div>
          </div>
        </div>
        <div class="patient-banner-actions">
          <button class="btn btn-sm" :disabled="exporting" @click="exportTimeline">
            <RefreshCw v-if="exporting" :size="13" class="spinner" /><Download v-else :size="13" />
            {{ exporting ? '生成中…' : '导出时间轴' }}
          </button>
          <RouterLink :to="{ name: 'nlq', query: { patient_id: patient.patient_id } }" class="btn btn-sm btn-primary">
            针对此患者提问 <ArrowUpRight :size="13" />
          </RouterLink>
        </div>
      </div>
      <div class="patient-facts">
        <div>
          <div class="patient-fact-label">最近住院</div>
          <div class="patient-fact-value" :title="latestEncounter ? encounterRange(latestEncounter) : ''">
            {{ latestEncounter ? encounterRange(latestEncounter) : '暂无就诊记录' }}
          </div>
        </div>
        <div>
          <div class="patient-fact-label">入院类型</div>
          <div class="patient-fact-value">{{ latestEncounter?.admission_type || '—' }}</div>
        </div>
        <div>
          <div class="patient-fact-label">本次住院 ICU / 保险</div>
          <div class="patient-fact-value">{{ latestEncounter?.stay_count ?? 0 }} 次 · {{ latestEncounter?.insurance || '—' }}</div>
        </div>
        <div>
          <div class="patient-fact-label">数据版本</div>
          <div class="patient-fact-value mono" :title="patient.dataset ?? ''">{{ patient.dataset || queryMeta.snapshot || '—' }}</div>
        </div>
      </div>
    </section>

    <div class="patient-kpis">
      <div v-for="kpi in stats" :key="kpi.label" class="card patient-kpi">
        <span class="kpi-dot" :class="kpi.tone" />
        <component :is="kpi.icon" :size="15" color="#7c948c" />
        <div><span class="patient-kpi-value">{{ kpi.value }}</span><span class="patient-kpi-label">{{ kpi.label }}</span></div>
      </div>
    </div>
    <div class="muted mb-12" style="font-size: 10px; margin-top: -3px">
      KPI 基于当前已加载的 {{ events.length }} 条事件；时间窗与类型筛选只影响工作区，不修改源记录。
    </div>

    <div class="timeline-controls">
      <div class="date-range">
        <CalendarDays :size="14" color="#718580" />
        <input v-model="startInput" class="input" type="datetime-local" step="1" aria-label="开始时间" />
        <span class="muted">至</span>
        <input v-model="endInput" class="input" type="datetime-local" step="1" aria-label="结束时间" />
        <button class="btn btn-sm btn-primary" @click="applyRange">应用</button>
        <button class="btn btn-sm btn-ghost" @click="resetFilters">重置</button>
      </div>
      <div class="kind-filters">
        <button
          v-for="kind in availableKinds"
          :key="kind.value"
          class="kind-toggle"
          :class="{ active: activeKinds.includes(kind.value) }"
          @click="toggleKind(kind.value)"
        >
          <span class="kind-color" :style="{ background: kind.color }" />{{ kind.label }}
        </button>
      </div>
    </div>

    <section class="card timeline-card">
      <div class="timeline-head">
        <div class="flex items-center gap-8">
          <h3>诊疗轨迹</h3>
          <span class="badge badge-neutral">{{ visibleEvents.length }} 条已加载</span>
          <span v-if="selectedEvent" class="chip ellipsis" style="max-width: 230px">{{ selectedEvent.display_name }}</span>
        </div>
        <div class="timeline-meta">
          <span v-if="queryMeta.snapshot">snapshot: {{ queryMeta.snapshot }}</span>
          <span v-else>源本地时间 · 无时区转换</span>
        </div>
      </div>

      <AsyncState
        :loading="timelineLoading && !events.length"
        :error="timelineError"
        :empty="!timelineLoading && !events.length"
        :min-height="250"
        empty-title="当前时间窗内没有事件"
        empty-description="请扩大日期范围或启用更多事件类型。"
        @retry="loadTimeline(true)"
      >
        <div v-if="!visibleEvents.length" class="state-panel compact">
          <Info :size="20" color="#8ba29a" />
          <span class="state-title">所有事件类型均已隐藏</span>
          <button class="btn btn-sm mt-8" @click="activeKinds = EVENT_TYPES.map((item) => item.value)">显示全部类型</button>
        </div>
        <div v-else class="swimlane-scroll">
          <div class="swimlane">
            <div v-for="lane in lanes" :key="lane.type" class="lane">
              <div class="lane-label">
                <span class="kind-color" :style="{ background: lane.color }" />
                {{ lane.label }}<span class="lane-count">{{ lane.total ?? lane.events.length }}</span>
                <span v-if="lane.hidden" class="lane-hidden" :title="`时间轴仅绘制前 ${lane.events.length} 条，请使用原始事件表或筛选缩小范围`">+{{ lane.hidden }} 聚合</span>
              </div>
              <div class="lane-track">
                <div class="lane-events">
                  <button
                    v-for="event in lane.events"
                    :key="event.event_id"
                    class="event-point"
                    :class="{ selected: selectedEventId === event.event_id, abnormal: isAbnormal(event) }"
                    :style="eventStyle(event)"
                    :title="`${formatDateTime(event.event_time, true)} · ${event.display_name} ${shortValue(event)}`"
                    @click="selectEvent(event)"
                  >
                    <span class="event-dot" />
                    <span class="event-text">{{ event.display_name }}</span>
                    <span v-if="shortValue(event)" class="event-value">{{ shortValue(event) }}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
          <div class="timeline-axis">
            <div />
            <div class="axis-labels">
              <span v-for="tick in axisTicks" :key="tick.ratio" class="axis-label" :style="{ left: `${tick.ratio}%` }">{{ tick.label }}</span>
            </div>
          </div>
        </div>
        <div v-if="events.length" class="timeline-load-more">
          <button v-if="hasMore" class="btn btn-sm" :disabled="loadingMore" @click="loadTimeline(false)">
            <RefreshCw :size="13" :class="{ spinner: loadingMore }" />
            {{ loadingMore ? '正在加载…' : `加载更多（已加载 ${events.length}）` }}
          </button>
          <span v-else class="muted" style="font-size: 10px">已到达当前查询结果末尾 · 共 {{ events.length }} 条</span>
        </div>
      </AsyncState>
    </section>

    <div class="workspace-tabs" role="tablist" aria-label="患者数据分析视图">
      <button class="workspace-tab" :class="{ active: activeTab === 'labs' }" role="tab" @click="switchTab('labs')">检验趋势</button>
      <button class="workspace-tab" :class="{ active: activeTab === 'treatments' }" role="tab" @click="switchTab('treatments')">治疗与操作</button>
      <button class="workspace-tab" :class="{ active: activeTab === 'graph' }" role="tab" @click="switchTab('graph')">关系图</button>
      <button class="workspace-tab" :class="{ active: activeTab === 'table' }" role="tab" @click="switchTab('table')">原始事件表</button>
    </div>

    <div class="tab-panel">
      <section v-if="activeTab === 'labs'" class="card">
        <AsyncState
          :loading="labsLoading && !labs.length"
          :error="labsError"
          :empty="!labsLoading && !labs.length"
          :min-height="360"
          empty-title="暂无可绘制的定量检验"
          empty-description="当前时间窗内没有带数值的检验结果，可调整时间范围或查看原始事件表。"
          @retry="loadLabs"
        >
          <div class="lab-layout">
            <div class="concept-list">
              <button
                v-for="series in labs"
                :key="series.concept_id"
                class="concept-item"
                :class="{ active: selectedSeries?.concept_id === series.concept_id }"
                @click="selectedConcept = series.concept_id"
              >
                <span class="concept-name ellipsis">{{ series.display_name }}</span>
                <span class="concept-meta">{{ series.points.length }} 次 · {{ series.unit || '单位未记录' }}</span>
              </button>
            </div>
            <div style="min-width: 0">
              <div class="lab-chart-head">
                <div>
                  <h3 class="lab-chart-title">{{ selectedSeries?.display_name }}</h3>
                  <div class="mono muted mt-8" style="font-size: 9.5px">{{ selectedSeries?.concept_id }}</div>
                </div>
                <div class="lab-reference">
                  参考区间：{{ selectedSeries?.ref_low != null ? formatNumber(selectedSeries.ref_low, 2) : '—' }} – {{ selectedSeries?.ref_high != null ? formatNumber(selectedSeries.ref_high, 2) : '—' }} {{ selectedSeries?.unit }}
                </div>
              </div>
              <BaseChart :option="labOption" height="330px" @chart-click="onChartClick" />
              <div class="table-footer">
                <span>点击数据点查看来源事件与证据 · 异常点以橙红色标记</span>
                <span class="mono">{{ selectedSeries?.points.length ?? 0 }} points</span>
              </div>
            </div>
          </div>
        </AsyncState>
      </section>

      <section v-else-if="activeTab === 'treatments'" class="card">
        <div class="card-header">
          <div><h2 class="card-title"><Pill :size="15" /> 用药与操作时间分布</h2><p class="card-description">持续事件按起止时间绘制；无结束时间的事件以 12 小时示意，不代表实际疗程。</p></div>
          <span class="badge badge-neutral">{{ treatments.length }} 条</span>
        </div>
        <AsyncState :loading="labsLoading && !tabLoaded.labs" :error="labsError" :empty="!treatments.length" compact @retry="loadLabs">
          <div class="gantt-wrap">
            <div v-for="event in treatments.slice(0, 120)" :key="event.event_id" class="gantt-row">
              <div class="gantt-label ellipsis" :title="`${event.display_name} ${event.value_label ?? ''}`">
                <span class="kind-color" :style="{ background: eventTypeColor(event.event_type), display: 'inline-block', marginRight: '6px' }" />
                {{ event.display_name }}
                <div class="muted" style="font-size: 9px; margin-left: 12px">{{ formatShortDateTime(event.event_time) }}</div>
              </div>
              <div class="gantt-track">
                <button class="gantt-bar" :style="ganttStyle(event)" :title="`${event.display_name} · ${formatDateTime(event.event_time)} · ${event.value_label ?? ''}`" @click="selectEvent(event)">
                  {{ event.value_label || event.status || eventTypeLabel(event.event_type) }}
                </button>
              </div>
            </div>
          </div>
          <div v-if="treatments.length > 120" class="table-footer">仅展示前 120 条，完整记录请查看原始事件表。</div>
        </AsyncState>
      </section>

      <section v-else-if="activeTab === 'graph'" class="card">
        <div class="card-header">
          <div><h2 class="card-title"><Network :size="15" /> 诊疗事件关系图</h2><p class="card-description">节点包含就诊、检验、用药、诊断与证据；支持缩放、拖拽和邻接关系聚焦。</p></div>
          <div class="flex gap-8 items-center">
            <select v-model.number="graphHops" class="select select-sm" style="width: 100px" aria-label="关系图跳数" @change="loadGraph">
              <option :value="1">1 跳关系</option><option :value="2">2 跳关系</option><option :value="3">3 跳关系</option>
            </select>
            <button class="icon-btn" aria-label="刷新关系图" @click="loadGraph"><RefreshCw :size="14" /></button>
          </div>
        </div>
        <AsyncState :loading="graphLoading && !graph" :error="graphError" :empty="!graph?.nodes.length" :min-height="400" @retry="loadGraph">
          <div class="graph-legend">
            <span class="legend-item"><i class="legend-dot" style="background: #102e2a" />患者</span>
            <span class="legend-item"><i class="legend-dot" style="background: #64748b" />就诊</span>
            <span class="legend-item"><i class="legend-dot" style="background: #0f766e" />检验</span>
            <span class="legend-item"><i class="legend-dot" style="background: #2563eb" />用药</span>
            <span class="legend-item"><i class="legend-dot" style="background: #b45309" />诊断</span>
            <span class="legend-item"><i class="legend-dot" style="background: #0891b2" />证据</span>
          </div>
          <BaseChart :option="graphOption" height="460px" @chart-click="onGraphClick" />
          <div class="table-footer">
            <span>{{ graph?.meta.node_count ?? graph?.nodes.length ?? 0 }} 节点 · {{ graph?.meta.edge_count ?? graph?.edges.length ?? 0 }} 关系</span>
            <span class="mono">{{ graph?.meta.graph_version }} · {{ graph?.meta.source }}</span>
          </div>
        </AsyncState>
      </section>

      <section v-else class="card">
        <div class="card-header">
          <div><h2 class="card-title">原始统一事件</h2><p class="card-description">按事件时间倒序展示当前已加载结果；点击行查看完整来源字段。</p></div>
          <span class="mono muted">{{ queryMeta.query_hash || 'query hash —' }}</span>
        </div>
        <AsyncState :empty="!tableEvents.length" compact>
          <div class="table-wrap" style="max-height: 520px">
            <table class="data-table">
              <thead style="position: sticky; top: 0; z-index: 2">
                <tr><th>事件时间</th><th>类型</th><th>名称 / 概念</th><th>结果</th><th>异常 / 状态</th><th>来源</th><th>证据</th></tr>
              </thead>
              <tbody>
                <tr v-for="event in tableEvents" :key="event.event_id" class="clickable" @click="selectEvent(event)">
                  <td class="nowrap">{{ formatDateTime(event.event_time, true) }}</td>
                  <td><span class="badge badge-neutral"><span class="kind-color" :style="{ background: eventTypeColor(event.event_type) }" />{{ eventTypeLabel(event.event_type) }}</span></td>
                  <td style="max-width: 230px"><div class="cell-primary ellipsis">{{ event.display_name }}</div><div class="cell-secondary mono">{{ event.concept_id || event.event_id }}</div></td>
                  <td class="nowrap">{{ shortValue(event) || '—' }}</td>
                  <td><span v-if="isAbnormal(event)" class="badge badge-danger">{{ event.flag || '异常' }}</span><span v-else class="muted">{{ event.status || event.assertion || '—' }}</span></td>
                  <td><div class="mono">{{ event.source_table }}</div><div class="cell-secondary">{{ event.source_id }}</div></td>
                  <td><button class="btn btn-ghost btn-sm" @click.stop="event.evidence_ref ? openEvidence(event.evidence_ref) : selectEvent(event)">查看 <ChevronRight :size="12" /></button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </AsyncState>
      </section>
    </div>

    <div class="alert mt-16">
      <Info :size="14" />
      <span>时间按 MIMIC 源本地墙上时间原样展示，不进行时区换算。诊断时间可能为入院关联时间，具体语义以事件详情为准。</span>
    </div>

    <EvidenceDrawer
      v-if="drawerOpen"
      :event="drawerNode ? null : selectedEvent"
      :node="drawerNode"
      :evidence-id="drawerEvidenceId || null"
      :patient-id="patient.patient_id"
      @close="drawerOpen = false"
      @open-evidence="openEvidence"
    />
  </div>
</template>
