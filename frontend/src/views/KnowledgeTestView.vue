<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { BookOpen, Search, FlaskConical, FileText, Activity } from 'lucide-vue-next'
import { fullDataApi } from '@/api'
import { getErrorMessage } from '@/api/client'
const domain = ref('icd')
const q = ref('sepsis')
const loading = ref(false)
const error = ref('')
const items = ref<any[]>([])
const manifests = ref<any>(null)
const searched = ref(false)

async function search() {
  if (!q.value.trim()) return
  loading.value = true; error.value = ''
  try { items.value = (await fullDataApi.searchKnowledge({ q: q.value, domain: domain.value, limit: 30 })).items; searched.value = true }
  catch (e) { error.value = getErrorMessage(e) } finally { loading.value = false }
}

onMounted(async () => {
  try { manifests.value = await fullDataApi.testManifests() } catch { /* full ETL may still be running */ }
  await search()
})
</script>

<template>
  <div>
    <div class="page-header">
      <div><div class="breadcrumb"><span>语义与评测</span><span>/</span><span>内部知识与测试数据</span></div>
        <h1 class="page-title"><BookOpen :size="22" color="#0f766e" /> 知识构建与测试资产</h1>
        <p class="page-subtitle">ICD 术语、CXR 报告、ECG 测量用于知识检索；benchmark listfile 与 episode 索引只用于测试。</p>
      </div>
      <span class="badge badge-neutral">知识 ≠ 患者事实复制</span>
    </div>

    <div class="card" style="margin-bottom:18px">
      <div class="card-body">
        <div class="filter-row">
          <select v-model="domain" class="select" style="width:190px" @change="search">
            <option value="icd">ICD 诊断术语</option><option value="cxr_report">CXR 报告全文</option><option value="ecg">ECG 机器报告</option>
          </select>
          <input v-model="q" class="input" style="max-width:520px" placeholder="例如 sepsis / pneumonia / sinus rhythm" @keydown.enter="search" />
          <button class="btn btn-primary" :disabled="loading" @click="search"><Search :size="15" /> {{ loading ? '检索中…' : '检索知识' }}</button>
        </div>
        <div v-if="error" class="form-error mt-12">{{ error }}</div>
        <div class="knowledge-results">
          <article v-for="(item, index) in items" :key="index" class="knowledge-item">
            <div v-if="domain === 'icd'" class="flex items-center gap-8">
              <span class="badge badge-teal">ICD-{{ item.icd_version }}</span><code>{{ item.icd_code }}</code>
              <strong>{{ item.long_title }}</strong>
            </div>
            <template v-else-if="domain === 'cxr_report'">
              <div class="knowledge-meta"><FileText :size="14" /> 患者 {{ item.subject_id }} · study {{ item.study_id }} · <code>{{ item.report_path }}</code></div>
              <p class="report-text">{{ item.excerpt }}</p>
            </template>
            <template v-else>
              <div class="knowledge-meta"><Activity :size="14" /> 患者 {{ item.subject_id }} · study {{ item.study_id }} · {{ item.ecg_time }}</div>
              <p>{{ item.report || '无机器报告文本' }}</p>
            </template>
          </article>
          <div v-if="searched && !items.length && !loading" class="state-panel compact"><div class="state-title">没有匹配项</div><div class="state-description">尝试更短的英文关键词，或确认知识层已完成构建。</div></div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><div><h2 class="card-title"><FlaskConical :size="16" /> Benchmark 测试数据清单</h2><p class="card-description">来自已有 MIMIC-IV extracted benchmark；保留任务、划分、stay_id 与源 episode 路径，不将其混入全量事实表。</p></div></div>
      <div class="card-body">
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>任务</th><th>划分</th><th>Episode 数</th></tr></thead>
            <tbody><tr v-for="row in manifests?.episode_counts ?? []" :key="`${row.task}-${row.split}`">
              <td>{{ row.task }}</td><td><span class="chip">{{ row.split }}</span></td><td class="numeric">{{ row.count }}</td>
            </tr></tbody>
          </table>
        </div>
        <div v-for="note in manifests?.notes ?? []" :key="note" class="callout mt-12">{{ note }}</div>
        <p v-if="!manifests?.episode_counts?.length" class="muted">测试索引正在构建或尚不可用；请查看 dataset/full/manifests。</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.knowledge-results{display:grid;gap:10px;margin-top:18px}.knowledge-item{padding:14px 16px;border:1px solid var(--line);border-radius:9px;background:#fbfdfc}.knowledge-meta{display:flex;align-items:center;gap:7px;color:var(--muted);font-size:11px;margin-bottom:8px}.knowledge-item p{margin:6px 0 0;font-size:12px;line-height:1.7;white-space:pre-wrap}.report-text{max-height:190px;overflow:auto}
</style>
