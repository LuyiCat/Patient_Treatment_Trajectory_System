<script setup lang="ts">
import { CheckCircle2, Info, X, XCircle } from 'lucide-vue-next'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
</script>

<template>
  <div class="toast-region" aria-live="polite" aria-atomic="false">
    <div v-for="toast in ui.toasts" :key="toast.id" class="toast" :class="toast.type" role="status">
      <CheckCircle2 v-if="toast.type === 'success'" :size="16" color="#0f766e" />
      <XCircle v-else-if="toast.type === 'error'" :size="16" color="#c2410c" />
      <Info v-else :size="16" color="#2563eb" />
      <span class="toast-message">{{ toast.message }}</span>
      <button class="icon-btn" style="width: 20px; height: 20px" aria-label="关闭提示" @click="ui.dismiss(toast.id)">
        <X :size="13" />
      </button>
    </div>
  </div>
</template>
