const EMPTY = '—'

function parts(value?: string | null): { date: string; time: string; seconds: string } | null {
  if (!value) return null
  const match = String(value).match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?/)
  if (!match) return null
  return { date: match[1], time: match[2], seconds: match[3] ?? '00' }
}

export function formatDateTime(value?: string | null, withSeconds = false): string {
  const p = parts(value)
  if (!p) return value || EMPTY
  return `${p.date} ${p.time}${withSeconds ? `:${p.seconds}` : ''}`
}

export function formatDate(value?: string | null): string {
  return parts(value)?.date ?? (value ? String(value).slice(0, 10) : EMPTY)
}

export function formatShortDateTime(value?: string | null): string {
  const p = parts(value)
  return p ? `${p.date.slice(5)} ${p.time}` : formatDateTime(value)
}

export function formatTime(value?: string | null): string {
  return parts(value)?.time ?? EMPTY
}

export function toInputDateTime(value?: string | null): string {
  const p = parts(value)
  return p ? `${p.date}T${p.time}:${p.seconds}` : ''
}

export function fromInputDateTime(value: string): string | undefined {
  if (!value) return undefined
  return value.length === 16 ? `${value}:00` : value
}

export function formatNumber(value?: number | null, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return EMPTY
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(Number(value))
}

export function compactNumber(value?: number | null): string {
  if (value === null || value === undefined) return EMPTY
  return new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

export function formatPercent(value?: number | null, digits = 1): string {
  if (value === null || value === undefined) return EMPTY
  return `${(value * 100).toFixed(digits)}%`
}

export function formatConfidence(value?: number | null): string {
  if (value === null || value === undefined) return '未提供'
  return `${Math.round(value <= 1 ? value * 100 : value)}%`
}

export function genderLabel(value?: string | null): string {
  const map: Record<string, string> = { M: '男', F: '女', male: '男', female: '女', 男: '男', 女: '女' }
  return value ? map[value] ?? value : '性别未知'
}

export function patientTitle(patient: { display_label?: string; patient_id?: string; is_synthetic?: boolean }): string {
  return patient.display_label || patient.patient_id || '未命名患者'
}

export function initials(name?: string | null): string {
  if (!name) return 'MT'
  const trimmed = name.trim()
  if (/[\u4e00-\u9fff]/.test(trimmed)) return trimmed.slice(-2)
  return trimmed.split(/\s+/).map((word) => word[0]).join('').slice(0, 2).toUpperCase()
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function safeJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

export function formatBytes(bytes?: number | null): string {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
