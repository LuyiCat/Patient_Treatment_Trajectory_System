import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    path: '/',
    component: () => import('@/layouts/AppShell.vue'),
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { title: '总览' },
      },
      {
        path: 'full-data',
        name: 'full-data',
        component: () => import('@/views/FullDataView.vue'),
        meta: { title: '全量数据', permissions: ['full_data:read'] },
      },
      {
        path: 'knowledge',
        name: 'knowledge',
        component: () => import('@/views/KnowledgeTestView.vue'),
        meta: { title: '知识与测试', permissions: ['full_data:read'] },
      },
      {
        path: 'patients/:patientId?',
        name: 'patients',
        component: () => import('@/views/TimelineView.vue'),
        meta: { title: '患者轨迹' },
      },
      {
        path: 'cohorts',
        name: 'cohorts',
        component: () => import('@/views/CohortView.vue'),
        meta: { title: '队列研究', permissions: ['cohort:read', 'cohort:evaluate'] },
      },
      {
        path: 'nlq',
        name: 'nlq',
        component: () => import('@/views/NLQView.vue'),
        meta: { title: '智能问答' },
      },
      {
        path: 'reviews',
        name: 'reviews',
        component: () => import('@/views/ReviewView.vue'),
        meta: { title: '证据审核', permissions: ['claim:review', 'review:read', 'claim:read'] },
      },
      {
        path: 'exports',
        name: 'exports',
        component: () => import('@/views/ExportAuditView.vue'),
        meta: { title: '导出与审计' },
      },
      {
        path: '403',
        name: 'forbidden',
        component: () => import('@/views/ForbiddenView.vue'),
        meta: { title: '无权访问' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFoundView.vue'),
    meta: { public: true, title: '页面不存在' },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  document.title = `${String(to.meta.title ?? '工作台')} · 迹析 MedTrace`
  if (to.meta.public) {
    if (to.name === 'login' && auth.isAuthenticated) return { name: 'dashboard' }
    return true
  }
  if (!auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  const required = to.meta.permissions as string[] | undefined
  if (required?.length && !auth.hasAnyPermission(...required) && !auth.isAdmin) {
    return { name: 'forbidden', query: { from: to.fullPath } }
  }
  return true
})

export default router
