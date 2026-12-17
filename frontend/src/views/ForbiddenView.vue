<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ArrowLeft, ShieldX } from 'lucide-vue-next'

const router = useRouter()
</script>

<template>
  <div class="exception-page">
    <section class="card exception-card">
      <div class="state-icon" style="margin: 0 auto 18px; width: 54px; height: 54px"><ShieldX :size="26" /></div>
      <div class="exception-code">403</div>
      <h1 class="exception-title">当前角色无权访问此页面</h1>
      <p class="exception-description">数据用途、患者授权或功能权限不满足要求。请切换允许的用途，或联系管理员开通相应权限。访问尝试已按后端策略记录。</p>
      <div class="flex gap-8" style="justify-content: center">
        <button class="btn" @click="router.back()"><ArrowLeft :size="14" /> 返回上一页</button>
        <button class="btn btn-primary" @click="router.push({ name: 'dashboard' })">回到总览</button>
      </div>
    </section>
  </div>
</template>
