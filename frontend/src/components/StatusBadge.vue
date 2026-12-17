<script setup lang="ts">
import { computed } from 'vue'
import { claimStatusLabel } from '@/utils/labels'

const props = withDefaults(defineProps<{ status: string; label?: string; tone?: string; dot?: boolean }>(), {
  dot: false,
})

const claimTones: Record<string, string> = {
  pending: 'warning',
  approved: 'success',
  rejected: 'danger',
  needs_change: 'info',
  succeeded: 'success',
  completed: 'success',
  failed: 'danger',
  running: 'info',
  planned: 'neutral',
  clarification_required: 'warning',
}

const tone = computed(() => props.tone ?? claimTones[props.status] ?? 'neutral')
const text = computed(() => props.label ?? claimStatusLabel(props.status))
</script>

<template>
  <span class="badge" :class="[`badge-${tone}`, { 'badge-dot': dot }]">{{ text }}</span>
</template>
