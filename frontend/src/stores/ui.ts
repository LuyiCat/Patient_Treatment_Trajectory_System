import { ref } from 'vue'
import { defineStore } from 'pinia'

export interface ToastItem {
  id: number
  type: 'success' | 'error' | 'info'
  message: string
}

export const useUiStore = defineStore('ui', () => {
  const toasts = ref<ToastItem[]>([])
  let sequence = 0
  const timers = new Map<number, number>()

  function dismiss(id: number) {
    const timer = timers.get(id)
    if (timer) window.clearTimeout(timer)
    timers.delete(id)
    toasts.value = toasts.value.filter((item) => item.id !== id)
  }

  function notify(message: string, type: ToastItem['type'] = 'info', duration = 3800) {
    const id = ++sequence
    toasts.value.push({ id, message, type })
    if (duration > 0) {
      const timer = window.setTimeout(() => dismiss(id), duration)
      timers.set(id, timer)
    }
    return id
  }

  function success(message: string) {
    return notify(message, 'success')
  }

  function error(message: string) {
    return notify(message, 'error', 6000)
  }

  return { toasts, notify, success, error, dismiss }
})
