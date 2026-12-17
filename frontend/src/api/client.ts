import axios, { AxiosError, type AxiosRequestConfig } from 'axios'
import type { ApiErrorEnvelope } from './types'

export const TOKEN_KEY = 'medtrace_access_token'

export const http = axios.create({
  baseURL: '/api/v1',
  timeout: 45_000,
  headers: { Accept: 'application/json' },
  paramsSerializer: {
    serialize(params) {
      const search = new URLSearchParams()
      if (!params || typeof params !== 'object') return search.toString()
      for (const [key, raw] of Object.entries(params as Record<string, unknown>)) {
        if (raw === undefined || raw === null || raw === '' || raw instanceof AbortSignal) continue
        const values = Array.isArray(raw) ? raw : [raw]
        for (const value of values) {
          if (value === undefined || value === null || value === '') continue
          search.append(key, String(value))
        }
      }
      return search.toString()
    },
  },
})

http.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) config.headers.Authorization = `Bearer ${token}`
  const purpose = localStorage.getItem('medtrace_purpose')
  if (purpose) config.headers['X-Purpose'] = purpose
  return config
})

http.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      localStorage.removeItem(TOKEN_KEY)
      window.dispatchEvent(new CustomEvent('medtrace:unauthorized'))
    }
    return Promise.reject(error)
  },
)

export function getErrorMessage(error: unknown, fallback = '请求未能完成，请稍后重试'): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as ApiErrorEnvelope | undefined
    if (data?.error?.message) return data.error.message
    if (error.code === 'ERR_CANCELED') return '请求已取消'
    if (error.code === 'ECONNABORTED') return '请求超时，请缩小查询范围后重试'
    if (!error.response) return '无法连接后端服务，请确认 API 已启动'
    const status = error.response.status
    if (status === 403) return '当前用途或角色无权执行此操作'
    if (status === 404) return '请求的资源不存在或已被移除'
    if (status === 409) return '数据已被其他操作更新，请刷新后重试'
    if (status >= 500) return '服务暂时异常，请稍后重试'
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

export function getErrorCode(error: unknown): string | undefined {
  if (!axios.isAxiosError(error)) return undefined
  return (error.response?.data as ApiErrorEnvelope | undefined)?.error?.code
}

export function getRequestId(error: unknown): string | undefined {
  if (!axios.isAxiosError(error)) return undefined
  return (error.response?.data as ApiErrorEnvelope | undefined)?.error?.request_id
}

export function isCanceled(error: unknown): boolean {
  return axios.isCancel(error) || (axios.isAxiosError(error) && error.code === 'ERR_CANCELED')
}

export type RequestOptions = Pick<AxiosRequestConfig, 'signal'>
export type { AxiosError }
