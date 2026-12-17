<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Activity,
  ArrowRight,
  Database,
  Eye,
  EyeOff,
  FileSearch,
  LoaderCircle,
  LockKeyhole,
  ShieldCheck,
} from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'
import { getErrorMessage } from '@/api/client'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const username = ref('clinician')
const password = ref('clinician123')
const showPassword = ref(false)
const errorMessage = ref('')
const expired = ref(route.query.expired === '1')

const accounts = [
  { role: '医生', username: 'clinician', password: 'clinician123', name: '林医生' },
  { role: '研究员', username: 'researcher', password: 'research123', name: '周研究员' },
  { role: '管理员', username: 'admin', password: 'admin123', name: '系统管理员' },
]

function fillAccount(account: (typeof accounts)[number]) {
  username.value = account.username
  password.value = account.password
  errorMessage.value = ''
}

async function submit() {
  errorMessage.value = ''
  if (!username.value.trim() || !password.value) {
    errorMessage.value = '请输入用户名和密码'
    return
  }
  try {
    await auth.login({ username: username.value.trim(), password: password.value })
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    await router.replace(redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : '/dashboard')
  } catch (error) {
    errorMessage.value = getErrorMessage(error, '登录失败，请检查账号或后端服务')
  }
}

onMounted(() => {
  if (expired.value) window.history.replaceState({}, '', '/login')
})
</script>

<template>
  <div class="login-page">
    <section class="login-story" aria-label="平台介绍">
      <div class="login-brand">
        <div class="brand-mark"><Activity :size="23" :stroke-width="1.7" /></div>
        <div>
          <div class="login-brand-cn">迹析</div>
          <div class="login-brand-en">MEDTRACE</div>
        </div>
      </div>

      <div class="story-main">
        <div class="story-eyebrow"><ShieldCheck :size="13" /> 可追溯的患者诊疗轨迹分析</div>
        <h1 class="story-title">从分散事件，<br />到<span>可核验的诊疗脉络。</span></h1>
        <p class="story-description">
          连接就诊、检验、用药、操作与诊断，以统一时间轴组织临床事件。<br />
          每一个判断都能回到源表记录、原始证据与数据版本。
        </p>

        <div class="trace-preview" aria-hidden="true">
          <div class="trace-preview-head">
            <span class="trace-preview-title">患者轨迹 · 证据链预览</span>
            <span>ENC-20481</span>
          </div>
          <div class="trace-line">
            <span class="trace-line-label">检验</span>
            <div class="trace-track">
              <i class="trace-event" style="left: 8%" /><i class="trace-event orange" style="left: 34%" />
              <i class="trace-event orange" style="left: 58%" /><i class="trace-event" style="left: 83%" />
            </div>
          </div>
          <div class="trace-line">
            <span class="trace-line-label">用药</span>
            <div class="trace-track">
              <i class="trace-event blue" style="left: 16%" /><i class="trace-event blue" style="left: 28%" />
              <i class="trace-event blue" style="left: 48%" /><i class="trace-event blue" style="left: 69%" />
            </div>
          </div>
          <div class="trace-line">
            <span class="trace-line-label">诊断</span>
            <div class="trace-track">
              <i class="trace-event" style="left: 22%" /><i class="trace-event orange" style="left: 62%" />
            </div>
          </div>
        </div>
      </div>

      <div class="story-foot">
        <span><Database :size="13" /> MIMIC-IV 本地授权子集</span>
        <span><FileSearch :size="13" /> 源记录级证据定位</span>
        <span>合成病例明确标记</span>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-card-wrap">
        <div class="login-mobile-brand">
          <div class="brand-mark"><Activity :size="21" /></div>
          迹析 · MedTrace
        </div>
        <h2 class="login-heading">进入工作台</h2>
        <p class="login-subheading">使用分配给您的账号，按用途访问授权数据。</p>

        <div v-if="expired" class="alert alert-warning mt-16">
          <LockKeyhole :size="15" />
          <span>登录状态已失效，请重新登录后继续。</span>
        </div>

        <div class="login-card">
          <form class="login-form" @submit.prevent="submit">
            <div class="field">
              <label class="field-label" for="username">用户名</label>
              <input
                id="username"
                v-model="username"
                class="input"
                autocomplete="username"
                placeholder="请输入用户名"
                :disabled="auth.loading"
                autofocus
              />
            </div>
            <div class="field">
              <label class="field-label" for="password">密码</label>
              <div class="password-wrap">
                <input
                  id="password"
                  v-model="password"
                  class="input"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  placeholder="请输入密码"
                  :disabled="auth.loading"
                />
                <button
                  type="button"
                  class="password-toggle"
                  :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                  @click="showPassword = !showPassword"
                >
                  <EyeOff v-if="showPassword" :size="16" />
                  <Eye v-else :size="16" />
                </button>
              </div>
            </div>

            <div v-if="errorMessage" class="alert alert-danger mt-16" role="alert">
              <LockKeyhole :size="15" />
              <span>{{ errorMessage }}</span>
            </div>

            <button class="btn btn-primary btn-lg btn-block login-submit" :disabled="auth.loading" type="submit">
              <LoaderCircle v-if="auth.loading" class="spinner" :size="16" />
              <span>{{ auth.loading ? '正在验证身份…' : '登录' }}</span>
              <ArrowRight v-if="!auth.loading" :size="16" />
            </button>
          </form>

          <div class="demo-accounts">
            <div class="demo-title">开发账号 · 点击填入</div>
            <div class="account-list">
              <button
                v-for="account in accounts"
                :key="account.username"
                type="button"
                class="account-button"
                :disabled="auth.loading"
                @click="fillAccount(account)"
              >
                <span class="account-role">{{ account.role }}</span>
                <span class="account-name">{{ account.name }} · {{ account.username }}</span>
                <span class="account-password mono">{{ account.password }}</span>
              </button>
            </div>
          </div>
        </div>

        <p class="login-disclaimer">
          本平台用于临床数据研究、教学与系统演示，不构成诊断或治疗建议。<br />
          请勿在未获授权的情况下导出或传播患者数据。
        </p>
        <div class="login-copyright">MedTrace · 患者诊疗轨迹分析平台 · 2026</div>
      </div>
    </section>
  </div>
</template>
