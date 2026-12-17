import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { authApi } from '@/api'
import { TOKEN_KEY } from '@/api/client'
import type { LoginPayload, Purpose, User } from '@/api/types'

const USER_KEY = 'medtrace_user'
const PURPOSE_KEY = 'medtrace_purpose'

function readCachedUser(): User | null {
  const raw = localStorage.getItem(USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) as User
  } catch {
    localStorage.removeItem(USER_KEY)
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem(TOKEN_KEY) ?? '')
  const user = ref<User | null>(readCachedUser())
  const loading = ref(false)
  const purpose = ref<Purpose>(selectInitialPurpose(user.value))

  const isAuthenticated = computed(() => Boolean(token.value))
  const permissions = computed(() => user.value?.permissions ?? [])
  const isAdmin = computed(() => user.value?.role === 'admin' || permissions.value.includes('*'))

  function hasPermission(permission: string): boolean {
    if (isAdmin.value) return true
    return permissions.value.includes(permission)
  }

  function hasAnyPermission(...required: string[]): boolean {
    return required.some((item) => hasPermission(item))
  }

  function allowedPurposes(): Purpose[] {
    return user.value?.purposes?.length ? user.value.purposes : ['clinical_care', 'research', 'quality_review']
  }

  function selectInitialPurpose(current: User | null): Purpose {
    const allowed: Purpose[] = current?.purposes?.length ? current.purposes : ['clinical_care']
    const saved = localStorage.getItem(PURPOSE_KEY) as Purpose | null
    return saved && allowed.includes(saved) ? saved : allowed[0] ?? 'clinical_care'
  }

  function setPurpose(value: Purpose) {
    if (!allowedPurposes().includes(value)) return
    purpose.value = value
    localStorage.setItem(PURPOSE_KEY, value)
  }

  function setSession(accessToken: string, nextUser: User) {
    token.value = accessToken
    user.value = nextUser
    localStorage.setItem(TOKEN_KEY, accessToken)
    localStorage.setItem(USER_KEY, JSON.stringify(nextUser))
    purpose.value = selectInitialPurpose(nextUser)
    localStorage.setItem(PURPOSE_KEY, purpose.value)
  }

  async function login(payload: LoginPayload) {
    loading.value = true
    try {
      const result = await authApi.login(payload)
      setSession(result.access_token, result.user)
      return result.user
    } finally {
      loading.value = false
    }
  }

  async function fetchMe(signal?: AbortSignal) {
    const nextUser = await authApi.me({ signal })
    user.value = nextUser
    localStorage.setItem(USER_KEY, JSON.stringify(nextUser))
    purpose.value = selectInitialPurpose(nextUser)
    return nextUser
  }

  function clearSession() {
    token.value = ''
    user.value = null
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
  }

  return {
    token,
    user,
    loading,
    purpose,
    isAuthenticated,
    permissions,
    isAdmin,
    hasPermission,
    hasAnyPermission,
    allowedPurposes,
    setPurpose,
    setSession,
    login,
    fetchMe,
    clearSession,
  }
})
