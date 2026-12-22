import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const routes = [
  { path: '/login', component: () => import('../views/LoginView.vue'), meta: { public: true } },
  { path: '/signup', component: () => import('../views/SignupView.vue'), meta: { public: true } },
  { path: '/', component: () => import('../views/DashboardView.vue') },
  { path: '/map', component: () => import('../views/FactoryMapView.vue') },
  { path: '/supply', component: () => import('../views/SupplyListView.vue') },
  { path: '/supply/:id', component: () => import('../views/SupplyDetailView.vue') },
  { path: '/work-orders', component: () => import('../views/WorkOrderListView.vue') },
  { path: '/work-orders/:code', component: () => import('../views/WorkOrderView.vue') },
  { path: '/trace', component: () => import('../views/TraceView.vue') },
  { path: '/incidents', component: () => import('../views/IncidentsView.vue') },
  { path: '/kit-jobs', component: () => import('../views/KitJobsView.vue') },
  { path: '/screw-runs', component: () => import('../views/ScrewRunsView.vue') },
  { path: '/screw-runs/:id', component: () => import('../views/ScrewRunDetailView.vue') },
  { path: '/users/:username', component: () => import('../views/ProfileView.vue') },
  { path: '/handovers', component: () => import('../views/HandoverListView.vue') },
  { path: '/handovers/new', component: () => import('../views/HandoverNewView.vue') },
  { path: '/handovers/:id', component: () => import('../views/HandoverDetailView.vue') },
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach((to) => {
  const auth = useAuthStore()
  if (!to.meta.public && !auth.isLoggedIn) return '/login'
  if (to.meta.public && auth.isLoggedIn) return '/'
})

export default router
