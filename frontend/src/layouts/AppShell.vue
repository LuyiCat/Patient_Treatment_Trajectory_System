<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Activity,
  ChevronDown,
  Download,
  Database,
  BookOpen,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquareText,
  Search,
  ShieldCheck,
  UsersRound,
  X,
} from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'
import { PURPOSES, purposeLabel } from '@/utils/labels'
import { genderLabel, initials } from '@/utils/format'
import type { PatientSummary } from '@/api/types'
import ToastRegion from '@/components/ToastRegion.vue'

const auth = useAuthStore()
const patientStore = usePatientStore()
const route = useRoute()
const router = useRouter()

const mobileOpen = ref(false)
const userOpen = ref(false)
const searchOpen = ref(false)
const searchQuery = ref('')
const searching = ref(false)
const searchResults = ref<PatientSummary[]>([])
const searchError = ref('')
const searchInput = ref<HTMLInputElement | null>(null)
const searchRoot = ref<HTMLElement | null>(null)
const userRoot = ref<HTMLElement | null>(null)
let searchTimer: number | undefined
let searchController: AbortController | null = null

const roleLabel = computed(() => {
  const map: Record<string, string> = { clinician: '临床医生', researcher: '研究员', admin: '系统管理员' }
  return map[auth.user?.role ?? ''] ?? auth.user?.role ?? '用户'
})

const purposeOptions = computed(() => PURPOSES.filter((item) => auth.allowedPurposes().includes(item.value)))

const navigation = computed(() => [
  { name: 'dashboard', label: '总览', icon: LayoutDashboard },
  { name: 'patients', label: '测试工作区', icon: Activity },
  { name: 'full-data', label: '全量数据', icon: Database, show: auth.hasPermission('full_data:read') },
  { name: 'knowledge', label: '知识与测试', icon: BookOpen, show: auth.hasPermission('full_data:read') },
  {
    name: 'cohorts',
    label: '队列研究',
    icon: UsersRound,
    show: auth.hasAnyPermission('cohort:read', 'cohort:write', 'cohort:evaluate'),
  },
  { name: 'nlq', label: '智能问答', icon: MessageSquareText },
  {
    name: 'reviews',
    label: '证据审核',
    icon: ShieldCheck,
    show: auth.hasAnyPermission('review:read', 'review:write', 'claim:read', 'claim:review'),
  },
  { name: 'exports', label: '导出与审计', icon: Download },
].filter((item) => item.show !== false))

function closeMenus(event: MouseEvent) {
  const target = event.target as Node
  if (searchRoot.value && !searchRoot.value.contains(target)) searchOpen.value = false
  if (userRoot.value && !userRoot.value.contains(target)) userOpen.value = false
}

async function runSearch(query: string) {
  searchController?.abort()
  searchController = new AbortController()
  const seqController = searchController
  if (!query.trim()) {
    searchResults.value = patientStore.recentPatients
    searchError.value = ''
    searching.value = false
    return
  }
  searching.value = true
  searchError.value = ''
  try {
    searchResults.value = await patientStore.searchPatients(query.trim(), seqController.signal)
  } catch (error) {
    if (!patientStore.isStaleError(error)) {
      searchError.value = '患者检索失败，请稍后重试'
      searchResults.value = []
    }
  } finally {
    if (searchController === seqController) searching.value = false
  }
}

watch(searchQuery, (value) => {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void runSearch(value), 260)
})

watch(
  () => route.fullPath,
  () => {
    mobileOpen.value = false
    userOpen.value = false
    searchOpen.value = false
  },
)

watch(
  () => auth.purpose,
  () => {
    patientStore.selectEvent(null)
    searchQuery.value = ''
    searchResults.value = []
  },
)

function selectPatient(patient: PatientSummary) {
  patientStore.setCurrentPatient(patient)
  searchOpen.value = false
  searchQuery.value = ''
  void router.push({ name: 'patients', params: { patientId: patient.patient_id } })
}

function handleGlobalKeys(event: KeyboardEvent) {
  const target = event.target as HTMLElement
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    searchInput.value?.focus()
    searchOpen.value = true
  } else if (event.key === '/' && !typing) {
    event.preventDefault()
    searchInput.value?.focus()
  } else if (event.key === 'Escape') {
    searchOpen.value = false
    userOpen.value = false
  }
}

function logout() {
  auth.clearSession()
  patientStore.clearContext()
  void router.replace({ name: 'login' })
}

onMounted(() => {
  document.addEventListener('click', closeMenus)
  document.addEventListener('keydown', handleGlobalKeys)
  if (auth.token) {
    void auth.fetchMe().catch(() => undefined)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('click', closeMenus)
  document.removeEventListener('keydown', handleGlobalKeys)
  window.clearTimeout(searchTimer)
  searchController?.abort()
})
</script>

<template>
  <div class="app-shell">
    <div v-if="mobileOpen" class="sidebar-backdrop" @click="mobileOpen = false" />
    <aside class="sidebar" :class="{ open: mobileOpen }" aria-label="主导航">
      <div class="brand">
        <div class="brand-mark">
          <Activity :size="21" :stroke-width="1.8" />
        </div>
        <div>
          <div class="brand-cn">迹析</div>
          <div class="brand-en">MedTrace</div>
        </div>
        <button class="icon-btn" style="margin-left: auto; color: #8fb3a7" aria-label="关闭导航" @click="mobileOpen = false">
          <X :size="17" />
        </button>
      </div>

      <div class="nav-section-label">诊疗研究工作台</div>
      <nav class="nav-list">
        <RouterLink v-for="item in navigation" :key="item.name" :to="{ name: item.name }" class="nav-link">
          <component :is="item.icon" :size="17" :stroke-width="1.8" />
          <span>{{ item.label }}</span>
        </RouterLink>
      </nav>

      <div class="sidebar-foot">
        <div class="data-lineage-mini">
          <div class="lineage-title"><span class="lineage-dot" /> 数据血缘可追溯</div>
          <div class="lineage-flow">源表记录 → 统一事件<br />概念映射 → 证据与主张</div>
        </div>
        <div class="sidebar-version">MIMIC-IV 子集 · 合成病例明确标记<br />研究 / 演示用途</div>
      </div>
    </aside>

    <div class="main-shell">
      <header class="topbar">
        <button class="icon-btn mobile-menu" aria-label="打开导航" @click="mobileOpen = true">
          <Menu :size="20" />
        </button>

        <div ref="searchRoot" class="global-search">
          <div class="search-input-wrap">
            <Search :size="15" />
            <input
              ref="searchInput"
              v-model="searchQuery"
              class="search-input"
              placeholder="搜索患者 ID、姓名或诊断"
              aria-label="全局患者搜索"
              autocomplete="off"
              @focus="searchOpen = true; runSearch(searchQuery)"
              @keydown.down.prevent="searchOpen = true"
            />
            <span class="search-shortcut">⌘ K</span>
          </div>
          <div v-if="searchOpen" class="search-popover">
            <div v-if="!searchQuery.trim() && patientStore.recentPatients.length" class="nav-section-label" style="color: #718580; padding: 10px 14px 5px">
              最近访问
            </div>
            <div v-if="searching" class="loading-row"><span class="spinner">◌</span> 正在检索…</div>
            <div v-else-if="searchError" class="state-panel compact" style="min-height: 100px">
              <span class="state-description">{{ searchError }}</span>
            </div>
            <div v-else-if="!searchResults.length" class="state-panel compact" style="min-height: 110px">
              <span class="state-title">{{ searchQuery ? '未找到匹配患者' : '暂无最近访问患者' }}</span>
              <span class="state-description">{{ searchQuery ? '可尝试完整 patient_id 或更短的诊断关键词。' : '进入患者轨迹后，最近访问会显示在这里。' }}</span>
            </div>
            <template v-else>
              <button
                v-for="patient in searchResults"
                :key="patient.patient_id"
                class="search-result"
                @click="selectPatient(patient)"
              >
                <span class="search-avatar">{{ initials(patient.display_label) }}</span>
                <span class="search-result-main">
                  <span class="search-result-title">
                    {{ patient.display_label || patient.patient_id }}
                    <span v-if="patient.is_synthetic" class="badge synthetic-mark">合成</span>
                  </span>
                  <span class="search-result-sub">
                    {{ patient.patient_id }} · {{ genderLabel(patient.gender) }} · {{ patient.age ?? '年龄未知' }} 岁
                    <template v-if="patient.primary_diagnosis"> · {{ patient.primary_diagnosis }}</template>
                  </span>
                </span>
                <ChevronDown :size="14" style="transform: rotate(-90deg); color: #9aaba6" />
              </button>
            </template>
          </div>
        </div>

        <div class="topbar-spacer" />

        <label class="purpose-switch" title="用途决定数据权限与审计目的">
          <span class="purpose-label">当前用途</span>
          <select
            class="purpose-select"
            :value="auth.purpose"
            aria-label="数据使用目的"
            @change="auth.setPurpose(($event.target as HTMLSelectElement).value as typeof auth.purpose)"
          >
            <option v-for="item in purposeOptions" :key="item.value" :value="item.value">{{ item.label }}</option>
          </select>
        </label>

        <div class="topbar-divider" />

        <div ref="userRoot" class="user-menu-wrap">
          <button class="user-trigger" :aria-expanded="userOpen" @click.stop="userOpen = !userOpen">
            <span class="user-avatar">{{ initials(auth.user?.display_name ?? auth.user?.username) }}</span>
            <span class="user-meta">
              <span class="user-name">{{ auth.user?.display_name ?? auth.user?.username ?? '用户' }}</span>
              <span class="user-role">{{ roleLabel }}</span>
            </span>
            <ChevronDown :size="13" color="#718580" />
          </button>
          <div v-if="userOpen" class="user-dropdown">
            <div class="user-dropdown-head">
              <strong>{{ auth.user?.display_name ?? '未加载用户信息' }}</strong>
              <span>@{{ auth.user?.username }} · {{ roleLabel }}</span>
              <div class="mt-8"><span class="badge badge-teal">{{ purposeLabel(auth.purpose) }}</span></div>
            </div>
            <button class="dropdown-item" @click="router.push({ name: 'exports' }); userOpen = false">
              <ShieldCheck :size="15" /> 操作审计与数据导出
            </button>
            <button class="dropdown-item" style="color: #b91c1c" @click="logout">
              <LogOut :size="15" /> 退出登录
            </button>
          </div>
        </div>
      </header>

      <main class="page-content" :class="{ flush: route.name === 'patients' }">
        <RouterView v-slot="{ Component }">
          <component :is="Component" :key="`${String(route.name)}-${auth.purpose}`" />
        </RouterView>
      </main>
    </div>
    <ToastRegion />
  </div>
</template>
