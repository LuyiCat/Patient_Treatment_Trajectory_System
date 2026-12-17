<script setup lang="ts">
import { AlertCircle, Inbox, LoaderCircle, SearchX } from 'lucide-vue-next'
import { getRequestId } from '@/api/client'

withDefaults(
  defineProps<{
    loading?: boolean
    error?: unknown
    empty?: boolean
    emptyTitle?: string
    emptyDescription?: string
    errorTitle?: string
    compact?: boolean
    minHeight?: number
  }>(),
  {
    loading: false,
    error: undefined,
    empty: false,
    emptyTitle: '暂无可显示的数据',
    emptyDescription: '当前条件下没有记录，可调整筛选条件后重试。',
    errorTitle: '数据加载失败',
    compact: false,
  },
)

defineEmits<{ retry: [] }>()

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return '请求未能完成，请稍后重试。'
}
</script>

<template>
  <div
    v-if="loading || error || empty"
    class="state-panel"
    :class="{ compact, error: Boolean(error) }"
    :style="minHeight ? { minHeight: `${minHeight}px` } : undefined"
  >
    <template v-if="loading">
      <LoaderCircle class="spinner" :size="25" color="#0f766e" />
      <span class="state-title">正在读取数据…</span>
      <span v-if="!compact" class="state-description">正在核验权限、数据版本与证据索引，请稍候。</span>
    </template>
    <template v-else-if="error">
      <div class="state-icon"><AlertCircle :size="22" /></div>
      <div class="state-title">{{ errorTitle }}</div>
      <div class="state-description">{{ errorMessage(error) }}</div>
      <div v-if="getRequestId(error)" class="state-request-id">request_id: {{ getRequestId(error) }}</div>
      <button class="btn btn-sm mt-8" @click="$emit('retry')">重新请求</button>
    </template>
    <template v-else>
      <div class="state-icon">
        <SearchX v-if="emptyTitle.includes('找到') || emptyTitle.includes('匹配')" :size="21" />
        <Inbox v-else :size="21" />
      </div>
      <div class="state-title">{{ emptyTitle }}</div>
      <div class="state-description">{{ emptyDescription }}</div>
      <slot name="empty-action" />
    </template>
  </div>
  <slot v-else />
</template>
