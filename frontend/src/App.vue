<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { usePatientStore } from '@/stores/patient'

const router = useRouter()
const auth = useAuthStore()
const patientStore = usePatientStore()

function handleUnauthorized() {
  auth.clearSession()
  patientStore.clearContext()
  const current = router.currentRoute.value
  if (current.name !== 'login') {
    void router.replace({ name: 'login', query: { redirect: current.fullPath, expired: '1' } })
  }
}

onMounted(() => window.addEventListener('medtrace:unauthorized', handleUnauthorized))
onBeforeUnmount(() => window.removeEventListener('medtrace:unauthorized', handleUnauthorized))
</script>

<template>
  <RouterView />
</template>
