<script setup lang="ts">
import { useRouter } from 'vue-router'
import { Compass } from 'lucide-vue-next'

const router = useRouter()
</script>

<template>
  <div class="exception-page">
    <section class="card exception-card">
      <div class="state-icon" style="margin: 0 auto 18px; width: 54px; height: 54px"><Compass :size="26" /></div>
      <div class="exception-code">404</div>
      <h1 class="exception-title">页面不存在</h1>
      <p class="exception-description">链接可能已失效，或资源地址输入有误。请返回工作台，通过左侧导航继续分析。</p>
      <button class="btn btn-primary" @click="router.push({ name: 'dashboard' })">返回工作台</button>
    </section>
  </div>
</template>
