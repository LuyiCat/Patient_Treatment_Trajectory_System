<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Database, CheckCircle2, AlertTriangle, Search, Activity, ChevronRight, FlaskConical } from 'lucide-vue-next'
import { fullDataApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { formatNumber } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'

const auth = useAuthStore()
const data = ref<any>(null)
const quality = ref<any>(null)
const loading = ref(true)
const error = ref<unknown>(null)
const q = ref('')
const patients = ref<any[]>([])
const patientsTotal = ref(0)
const selected = ref<any>(null)
const domain = ref('lab')
const rows = ref<any[]>([])
const columns = ref<string[]>([])
const total = ref(0)
const detailLoading = ref(false)

const canAccess = computed(() => auth.isAdmin || auth.hasPermission('full_data:read'))
const missing = computed(() => data.value?.coverage?.missing_core_tables ?? [])
const inventory = computed(() => data.value?.inventory ?? [])
const checks = computed(() => Object.entries(quality.value?.cross_table_checks ?? {}))
const reconciliation = computed<Array<[string, { raw_rows: number; clean_rows: number; usable_rows: number; excluded_or_duplicate_rows: number }]>>(
  () => Object.entries(quality.value?.standardization?.row_reconciliation ?? {}) as Array<[string, { raw_rows: number; clean_rows: number; usable_rows: number; excluded_or_duplicate_rows: number }]>,
)

async function load() {
  loading.value = true; error.value = null
  try {
    data.value = await fullDataApi.overview()
    quality.value = await fullDataApi.quality()
    await searchPatients()
  } catch (e) { error.value = e } finally { loading.value = false }
}

async function searchPatients() {
  const result = await fullDataApi.patients({ q: q.value, limit: 50 })
  patients.value = result.items; patientsTotal.value = Number(result.total)
}

async function openPatient(patient: any) {
  selected.value = patient
  await loadDomain()
}

async function loadDomain() {
  if (!selected.value) return
  detailLoading.value = true
  try {
    const result = await fullDataApi.timeline(Number(selected.value.subject_id), { domain: domain.value, limit: 100 })
    rows.value = result.items; columns.value = result.columns; total.value = result.total
  } finally { detailLoading.value = false }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <div class="breadcrumb"><span>数据治理</span><span>/</span><span>全量 MIMIC 数据资产</span></div>
        <h1 class="page-title"><Database :size="22" color="#0f766e" /> 全量数据与质量</h1>
        <p class="page-subtitle">逐表处理本机全部可用行；这里的数字来自全量 Parquet/QA 清单，不是 40 人测试库。</p>
      </div>
      <span class="badge badge-teal">NO SAMPLING · 全量</span>
    </div>

    <AsyncState v-if="!canAccess" :loading="false" :empty="true" empty-title="当前角色无全量研究权限"
      empty-description="请使用 researcher / research123，或以管理员登录。" />
    <AsyncState v-else :loading="loading && !data" :error="error && !data" @retry="load">
      <template v-if="data">
        <div class="metric-grid">
          <div class="card metric-card"><div class="metric-top"><span class="metric-label">已处理数据行</span><Database :size="16" /></div><div class="metric-value">{{ formatNumber(data.total_rows) }}</div><div class="metric-foot">含原始事件与字典，逐表对账</div></div>
          <div class="card metric-card"><div class="metric-top"><span class="metric-label">全量患者</span><Activity :size="16" /></div><div class="metric-value">{{ formatNumber(patientsTotal) }}</div><div class="metric-foot">MIMIC-IV patients 全表</div></div>
          <div class="card metric-card"><div class="metric-top"><span class="metric-label">本地可用核心表</span><CheckCircle2 :size="16" /></div><div class="metric-value">{{ data.coverage?.available_core_table_count ?? '—' }}<span class="metric-unit">/ {{ data.coverage?.official_core_table_count ?? 31 }}</span></div><div class="metric-foot">未下载表在下方明确列出</div></div>
          <div class="card metric-card"><div class="metric-top"><span class="metric-label">缺失官方表</span><AlertTriangle :size="16" color="#c2410c" /></div><div class="metric-value">{{ missing.length }}</div><div class="metric-foot">不以样本、模拟值或推断替代</div></div>
        </div>

        <div v-if="reconciliation.length" class="card" style="margin-bottom:18px">
          <div class="card-header"><div><h2 class="card-title">raw → clean → usable 行数对账</h2><p class="card-description">usable 仅排除无效键/时间区间和完全重复事件；异常临床值保留</p></div></div>
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th>表</th><th>原始行</th><th>clean</th><th>usable</th><th>排除/重复</th></tr></thead>
            <tbody><tr v-for="[name, row] in reconciliation" :key="name"><td class="mono">{{ name }}</td><td>{{ formatNumber(row.raw_rows) }}</td><td>{{ formatNumber(row.clean_rows) }}</td><td>{{ formatNumber(row.usable_rows) }}</td><td>{{ formatNumber(row.excluded_or_duplicate_rows) }}</td></tr></tbody>
          </table></div>
        </div>

        <div class="card" style="margin-bottom:18px">
          <div class="card-header"><div><h2 class="card-title">逐表行数与处理状态</h2><p class="card-description">原始 CSV → 类型化 Parquet；完整质量明细位于 dataset/full/qa</p></div></div>
          <div class="table-wrap" style="max-height:420px;overflow:auto">
            <table class="data-table">
              <thead><tr><th>数据集</th><th>表</th><th>全量行数</th><th>列数</th><th>源大小</th><th>重复主键组</th><th>状态</th></tr></thead>
              <tbody><tr v-for="item in inventory" :key="`${item.dataset}.${item.table}`">
                <td><span class="chip">{{ item.dataset }}</span></td><td class="mono">{{ item.table }}</td>
                <td class="numeric strong">{{ formatNumber(item.rows) }}</td><td>{{ item.columns }}</td>
                <td>{{ item.source_bytes ? (item.source_bytes / 1024 ** 3).toFixed(2) + ' GiB' : '—' }}</td>
                <td>{{ item.duplicate_key_groups ?? '未定义' }}</td><td><span :class="item.status === 'pass_with_quality_flags' ? 'badge badge-teal' : 'badge badge-neutral'">{{ item.status === 'pass_with_quality_flags' ? '已完成' : '检查' }}</span></td>
              </tr></tbody>
            </table>
          </div>
        </div>

        <div class="dashboard-charts">
          <section class="card">
            <div class="card-header"><h2 class="card-title">跨表与时间校验</h2></div>
            <div class="card-body">
              <div v-for="[key, value] in checks" :key="key" class="quality-row">
                <span class="mono">{{ key }}</span><strong>{{ value }}</strong>
              </div>
              <p v-if="!checks.length" class="muted">全量 Mart 尚未生成；等待大表处理完成。</p>
            </div>
          </section>
          <section class="card">
            <div class="card-header"><h2 class="card-title">未拥有的官方核心表</h2></div>
            <div class="card-body missing-list">
              <span v-for="table in missing" :key="table" class="badge badge-neutral mono">{{ table }}</span>
              <p class="card-description">这些表需要 PhysioNet 授权后下载到对应 hosp/icu 目录，再运行同一 ETL；当前没有伪造其内容。</p>
            </div>
          </section>
        </div>

        <div class="card" style="margin-top:18px">
          <div class="card-header"><div><h2 class="card-title">全量患者明细查询</h2><p class="card-description">直接查询全量 Parquet；不会回退到 40 人测试库</p></div></div>
          <div class="card-body">
            <div class="filter-row">
              <input v-model="q" class="input" placeholder="输入完整 subject_id" @keydown.enter="searchPatients" />
              <button class="btn btn-primary" @click="searchPatients"><Search :size="14" /> 查询</button>
            </div>
            <div class="full-browser">
              <div class="table-wrap" style="max-height:430px;overflow:auto">
                <table class="data-table">
                  <thead><tr><th>subject_id</th><th>年龄</th><th>住院</th><th>ICU</th><th>检验</th><th>监护</th><th></th></tr></thead>
                  <tbody><tr v-for="p in patients" :key="p.subject_id" class="clickable" @click="openPatient(p)">
                    <td class="mono">{{ p.subject_id }}</td><td>{{ p.anchor_age }}</td><td>{{ p.encounter_count }}</td>
                    <td>{{ p.icu_stay_count }}</td><td>{{ formatNumber(p.lab_count) }}</td><td>{{ formatNumber(p.chart_count) }}</td>
                    <td><ChevronRight :size="14" /></td>
                  </tr></tbody>
                </table>
                <div class="table-footer">当前显示 {{ patients.length }} / {{ formatNumber(patientsTotal) }} 位；可用 subject_id 精确检索。</div>
              </div>
              <div v-if="selected" class="full-detail">
                <div class="flex items-center justify-between">
                  <h3 class="card-title">患者 {{ selected.subject_id }}</h3>
                  <select v-model="domain" class="select input-sm" @change="loadDomain">
                    <option value="lab">检验 labevents</option><option value="chart">监护 chartevents</option>
                    <option value="output">出入量 outputevents</option><option value="diagnosis">诊断</option>
                    <option value="ed">急诊 ED</option><option value="ecg">ECG 索引</option><option value="cxr">CXR 元数据</option>
                  </select>
                </div>
                <div v-if="detailLoading" class="loading-row">正在读取全量表…</div>
                <div v-else class="table-wrap" style="max-height:390px;overflow:auto">
                  <table class="data-table compact-table">
                    <thead><tr><th v-for="col in columns" :key="col">{{ col }}</th></tr></thead>
                    <tbody><tr v-for="(row, index) in rows" :key="index"><td v-for="col in columns" :key="col">{{ row[col] ?? '—' }}</td></tr></tbody>
                  </table>
                  <div class="table-footer">最新/排序后前 {{ rows.length }} 条，共 {{ formatNumber(total) }} 条；通过 API offset 可继续分页。</div>
                </div>
              </div>
              <div v-else class="state-panel compact"><FlaskConical :size="22" /><div class="state-title">选择患者查看全量记录</div></div>
            </div>
          </div>
        </div>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.quality-row { display:flex; justify-content:space-between; gap:16px; padding:9px 0; border-bottom:1px solid var(--line); font-size:12px; }
.missing-list { display:flex; flex-wrap:wrap; gap:7px; max-height:280px; overflow:auto; align-content:flex-start; }
.full-browser { display:grid; grid-template-columns:minmax(420px,.9fr) minmax(520px,1.3fr); gap:16px; margin-top:14px; }
.full-detail { min-width:0; border-left:1px solid var(--line); padding-left:16px; }
@media(max-width:1200px){.full-browser{grid-template-columns:1fr}.full-detail{border-left:0;border-top:1px solid var(--line);padding-left:0;padding-top:16px}}
</style>
