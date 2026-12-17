<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { EChartsOption } from 'echarts'
import {
  Activity,
  ArrowRight,
  ClipboardCheck,
  Database,
  FileSearch,
  FlaskConical,
  ShieldAlert,
  UsersRound,
} from 'lucide-vue-next'
import { dashboardApi } from '@/api'
import type { DashboardData } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { auditActionLabel, eventTypeColor } from '@/utils/labels'
import { formatDateTime, formatNumber, genderLabel, initials, patientTitle } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import BaseChart from '@/components/BaseChart.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const auth = useAuthStore()
const patientStore = usePatientStore()
const router = useRouter()
const data = ref<DashboardData | null>(null)
const loading = ref(true)
const error = ref<unknown>(null)

const metrics = computed(() => {
  const stats = data.value?.stats
  return [
    { label: '测试工作区患者', value: stats?.patient_count, unit: '人', icon: UsersRound, foot: 'SQLite 测试夹具 · 非全量患者数', tone: '' },
    { label: '统一诊疗事件', value: stats?.event_count, unit: '条', icon: Activity, foot: `${stats?.encounter_count ?? 0} 次住院就诊记录`, tone: '' },
    { label: '可定位证据', value: stats?.evidence_count, unit: '条', icon: FileSearch, foot: '源表主键与内容哈希索引', tone: '' },
    { label: '待复核主张', value: stats?.pending_reviews, unit: '项', icon: ClipboardCheck, foot: `${stats?.cohort_count ?? 0} 个已保存队列快照`, tone: 'orange' },
  ]
})

const diagnosisOption = computed<EChartsOption>(() => {
  const rows = [...(data.value?.diagnosis_distribution ?? [])].sort((a, b) => a.value - b.value).slice(-8)
  return {
    animationDuration: 450,
    grid: { left: 8, right: 32, top: 12, bottom: 8, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: '#102e2a',
      borderWidth: 0,
      textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: (params: unknown) => {
        const list = params as Array<{ name: string; value: number }>
        return list.length ? `${list[0].name}<br/>患者数：<b>${list[0].value}</b>` : ''
      },
    },
    xAxis: {
      type: 'value',
      minInterval: 1,
      splitLine: { lineStyle: { color: '#edf2f0', type: 'dashed' } },
      axisLabel: { color: '#8a9d97', fontSize: 10 },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'category',
      data: rows.map((row) => row.name),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#526c65', fontSize: 10.5, width: 112, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        data: rows.map((row) => row.value),
        barWidth: 12,
        itemStyle: {
          borderRadius: [0, 4, 4, 0],
          color: {
            type: 'linear', x: 0, y: 0, x2: 1, y2: 0,
            colorStops: [{ offset: 0, color: '#9bcfc0' }, { offset: 1, color: '#0f766e' }],
          },
        },
        label: { show: true, position: 'right', color: '#607a72', fontSize: 10 },
      },
    ],
  }
})

const eventOption = computed<EChartsOption>(() => {
  const rows = data.value?.event_distribution ?? []
  return {
    animationDuration: 450,
    tooltip: {
      trigger: 'item',
      backgroundColor: '#102e2a',
      borderWidth: 0,
      textStyle: { color: '#eff8f4', fontSize: 11 },
      formatter: '{b}<br/>{c} 条 · {d}%',
    },
    legend: {
      orient: 'vertical',
      right: 8,
      top: 'center',
      itemWidth: 7,
      itemHeight: 7,
      icon: 'circle',
      itemGap: 12,
      textStyle: { color: '#607a72', fontSize: 10.5 },
    },
    series: [
      {
        type: 'pie',
        radius: ['52%', '72%'],
        center: ['35%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 4 },
        label: { show: false },
        emphasis: { scaleSize: 4 },
        data: rows.map((row, index) => ({
          ...row,
          itemStyle: { color: ['#0f766e', '#6ea99b', '#8ba9c9', '#c39a6b', '#9886b8', '#c47b5d', '#7b968e'][index % 7] },
        })),
      },
    ],
  }
})

async function load() {
  loading.value = true
  error.value = null
  try {
    data.value = await dashboardApi.get(auth.purpose)
  } catch (err) {
    error.value = err
  } finally {
    loading.value = false
  }
}

function openPatient(patientId: string) {
  const patient = data.value?.quick_patients.find((item) => item.patient_id === patientId)
  if (patient) patientStore.setCurrentPatient(patient)
  void router.push({ name: 'patients', params: { patientId } })
}

onMounted(load)
</script>

<template>
  <div>
    <div class="welcome-row">
      <div>
        <div class="breadcrumb"><span>工作台</span><span>/</span><span>临床研究总览</span></div>
        <h1 class="welcome-title">{{ auth.user?.display_name ?? '您好' }}，欢迎回到迹析</h1>
        <p class="welcome-subtitle">
          当前为交互测试工作区，计数仅来自 40 人 SQLite 夹具；全量 6.12 亿行请前往
          <RouterLink :to="{ name: 'full-data' }" class="inline-link">全量数据</RouterLink>。操作将写入审计。
        </p>
      </div>
      <div v-if="data" class="dataset-pill">
        <Database :size="16" color="#0f766e" />
        <div class="version-stack">
          <div><strong>{{ data.dataset.name || '本地诊疗数据集' }}</strong></div>
          <div class="mono">{{ data.dataset.version || data.dataset.source_version || '版本未提供' }}</div>
        </div>
      </div>
    </div>

    <AsyncState
      :loading="loading && !data"
      :error="error && !data"
      error-title="总览数据暂不可用"
      @retry="load"
    >
      <template v-if="data">
        <div class="metric-grid">
          <div v-for="metric in metrics" :key="metric.label" class="card metric-card">
            <div class="metric-top">
              <span class="metric-label">{{ metric.label }}</span>
              <span class="metric-icon" :class="metric.tone"><component :is="metric.icon" :size="16" /></span>
            </div>
            <div class="metric-value">
              {{ formatNumber(metric.value) }}<span class="metric-unit">{{ metric.unit }}</span>
            </div>
            <div class="metric-foot">{{ metric.foot }}</div>
          </div>
        </div>

        <div class="dashboard-charts">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title"><UsersRound :size="15" /> 主要诊断分布</h2>
                <p class="card-description">按患者主要诊断聚合，最多展示前 8 类</p>
              </div>
              <span class="badge badge-neutral">患者数</span>
            </div>
            <div class="card-body" style="padding-top: 8px">
              <BaseChart :option="diagnosisOption" :empty="!data.diagnosis_distribution.length" height="278px" />
            </div>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title"><Activity :size="15" /> 事件类型构成</h2>
                <p class="card-description">统一事件模型中的记录数量</p>
              </div>
              <FlaskConical :size="16" color="#8ca29b" />
            </div>
            <div class="card-body" style="padding-top: 8px">
              <BaseChart :option="eventOption" :empty="!data.event_distribution.length" height="278px" />
            </div>
          </section>
        </div>

        <div class="dashboard-bottom">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title"><UsersRound :size="15" /> 快捷患者</h2>
                <p class="card-description">点击进入完整诊疗轨迹与证据视图</p>
              </div>
              <RouterLink :to="{ name: 'patients' }" class="btn btn-ghost btn-sm">
                全部患者 <ArrowRight :size="13" />
              </RouterLink>
            </div>
            <AsyncState :loading="false" :empty="!data.quick_patients.length" compact>
              <div class="table-wrap">
                <table class="data-table">
                  <thead>
                    <tr><th>患者</th><th>诊断 / 数据源</th><th>就诊</th><th>最近事件</th><th></th></tr>
                  </thead>
                  <tbody>
                    <tr v-for="patient in data.quick_patients" :key="patient.patient_id" class="clickable" @click="openPatient(patient.patient_id)">
                      <td>
                        <div class="flex items-center gap-8">
                          <span class="search-avatar">{{ initials(patient.display_label) }}</span>
                          <div>
                            <div class="cell-primary">{{ patientTitle(patient) }}</div>
                            <div class="cell-secondary mono">{{ patient.patient_id }} · {{ genderLabel(patient.gender) }} · {{ patient.age ?? '—' }} 岁</div>
                          </div>
                        </div>
                      </td>
                      <td style="max-width: 220px">
                        <div class="ellipsis" :title="patient.primary_diagnosis ?? ''">{{ patient.primary_diagnosis || '未记录主要诊断' }}</div>
                        <div class="cell-secondary">
                          <span v-if="patient.is_synthetic" class="badge synthetic-mark" style="margin-right: 5px">合成病例</span>
                          {{ patient.dataset || 'MIMIC-IV' }}
                        </div>
                      </td>
                      <td class="numeric">{{ patient.encounter_count ?? patient.encounters?.length ?? 0 }}</td>
                      <td class="nowrap muted">{{ formatDateTime(patient.latest_event_time) }}</td>
                      <td class="cell-actions"><ArrowRight :size="14" color="#8aa199" /></td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </AsyncState>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title"><ShieldAlert :size="15" /> 最近审计</h2>
                <p class="card-description">
                  {{ auth.isAdmin || auth.hasPermission('audit:read') ? '全系统最近操作记录' : '当前账号最近操作记录' }}
                </p>
              </div>
              <RouterLink :to="{ name: 'exports' }" class="icon-btn" aria-label="查看审计详情">
                <ArrowRight :size="15" />
              </RouterLink>
            </div>
            <AsyncState :empty="!data.recent_audits.length" compact empty-title="暂无审计记录">
              <div style="padding: 5px 16px 12px">
                <div v-for="audit in data.recent_audits.slice(0, 7)" :key="audit.audit_id" class="audit-feed-row">
                  <span class="audit-feed-dot" :style="{ background: audit.outcome === 'success' ? eventTypeColor('lab') : '#c2410c' }" />
                  <div class="flex-1">
                    <div class="flex items-center justify-between gap-8">
                      <span class="strong" style="font-size: 11.5px">{{ auditActionLabel(audit.action) }}</span>
                      <StatusBadge :status="audit.outcome" :label="audit.outcome === 'success' ? '成功' : audit.outcome" tone="neutral" />
                    </div>
                    <div class="cell-secondary">{{ audit.actor }} · {{ audit.patient_id || '全局资源' }}</div>
                  </div>
                  <time class="audit-time">{{ formatDateTime(audit.occurred_at) }}</time>
                </div>
              </div>
            </AsyncState>
          </section>
        </div>

        <div class="alert mt-16">
          <ShieldAlert :size="15" />
          <span>研究 / 演示环境：MIMIC 记录已去标识，部分用药、操作或笔记可能为明确标记的合成数据。本平台输出不构成诊断建议，临床决策须由授权专业人员结合原始病历判断。</span>
        </div>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.audit-feed-row {
  position: relative;
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 11px 0;
  border-bottom: 1px solid #edf2f0;
}
.audit-feed-row:last-child { border-bottom: 0; }
.audit-feed-dot {
  width: 6px;
  height: 6px;
  margin-top: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
}
.audit-time {
  color: #93a39f;
  font-size: 9.5px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 640px) {
  .audit-feed-row { flex-wrap: wrap; }
  .audit-time { margin-left: 16px; }
}
</style>
