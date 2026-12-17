import type { Purpose } from '@/api/types'

export const PURPOSES: Array<{ value: Purpose; label: string; short: string; description: string }> = [
  { value: 'clinical_care', label: '临床诊疗', short: '诊疗', description: '用于授权患者的临床轨迹查看' },
  { value: 'research', label: '临床研究', short: '研究', description: '用于队列与回顾性研究分析' },
  { value: 'quality_review', label: '质控复核', short: '质控', description: '用于数据质量与证据复核' },
]

export function purposeLabel(value?: string | null): string {
  return PURPOSES.find((item) => item.value === value)?.label ?? value ?? '未指定用途'
}

export const EVENT_TYPES: Array<{ value: string; label: string; color: string }> = [
  { value: 'encounter', label: '就诊住院', color: '#64748b' },
  { value: 'lab', label: '检验', color: '#0f766e' },
  { value: 'medication', label: '用药', color: '#2563eb' },
  { value: 'procedure', label: '操作', color: '#7c3aed' },
  { value: 'diagnosis', label: '诊断', color: '#b45309' },
  { value: 'note', label: '病历文书', color: '#0891b2' },
  { value: 'vital', label: '监护体征', color: '#0d9488' },
  { value: 'intake_output', label: '出入量', color: '#65a30d' },
  { value: 'icu', label: 'ICU', color: '#be123c' },
]

export function eventTypeLabel(value?: string | null): string {
  return EVENT_TYPES.find((item) => item.value === value)?.label ?? value ?? '其他事件'
}

export function eventTypeColor(value?: string | null): string {
  return EVENT_TYPES.find((item) => item.value === value)?.color ?? '#64748b'
}

export const CLAIM_STATUS: Record<string, { label: string; tone: string }> = {
  pending: { label: '待审核', tone: 'warning' },
  approved: { label: '已通过', tone: 'success' },
  rejected: { label: '已驳回', tone: 'danger' },
  needs_change: { label: '需修改', tone: 'info' },
  changes_requested: { label: '需修改', tone: 'info' },
  draft: { label: '草稿', tone: 'neutral' },
}

export function claimStatusLabel(status: string): string {
  return CLAIM_STATUS[status]?.label ?? status
}

export const EXPORT_STATUS: Record<string, string> = {
  succeeded: '已完成',
  completed: '已完成',
  ready: '可下载',
  pending: '排队中',
  running: '生成中',
  failed: '失败',
}

export function auditActionLabel(action: string): string {
  const map: Record<string, string> = {
    'auth.login': '登录系统',
    'patient.view': '查看患者',
    'timeline.view': '查看诊疗轨迹',
    'cohort.evaluate': '运行队列',
    'claim.review': '审核医学主张',
    'export.create': '创建导出',
    'export.download': '下载导出',
    'nlq.query': '智能问答',
  }
  return map[action] ?? action
}

export type RuleFieldConfig = {
  value: string
  label: string
  kind: 'number' | 'text' | 'select'
  placeholder?: string
  unit?: string
  options?: Array<{ label: string; value: string }>
}

export const RULE_FIELDS: RuleFieldConfig[] = [
  { value: 'age_min', label: '最小年龄', kind: 'number', placeholder: '例如 18', unit: '岁' },
  { value: 'age_max', label: '最大年龄', kind: 'number', placeholder: '例如 89', unit: '岁' },
  { value: 'gender', label: '生理性别', kind: 'select', options: [{ label: '男', value: 'M' }, { label: '女', value: 'F' }] },
  { value: 'diagnosis', label: '诊断包含', kind: 'text', placeholder: '例如 脓毒症' },
  { value: 'has_lab', label: '具备检验项目', kind: 'text', placeholder: 'LOINC 或名称，如 肌酐' },
  { value: 'lab_flag', label: '检验异常标记', kind: 'select', options: [{ label: '异常标记（任意方向）', value: 'abnormal' }] },
  { value: 'icu', label: 'ICU 入住记录', kind: 'select', options: [{ label: '有 ICU 入住记录', value: 'yes' }] },
]

export function ruleLabel(field: string): string {
  return RULE_FIELDS.find((item) => item.value === field)?.label ?? field
}

export function ruleSummary(rule: { field: string; value: string | number; operator?: string }): string {
  const field = ruleLabel(rule.field)
  if (rule.field === 'icu') return '有 ICU 入住记录'
  if (rule.field === 'lab_flag') return `${field}：异常标记`
  if (rule.field === 'gender') return `${field}：${rule.value === 'M' ? '男' : rule.value === 'F' ? '女' : rule.value}`
  return `${field}：${rule.value}`
}
