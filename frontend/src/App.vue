<script setup>
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BRAND_MARK, NAV_ICON } from './assets'
import UserAvatar from './components/UserAvatar.vue'
import { useAuthStore } from './stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

// 사이드바 메뉴. section은 상단 경로 표시에 쓰는 이름
const NAV = [
  { group: '운영 관리', items: [
    { to: '/', label: '교대 현황', icon: NAV_ICON.overview, exact: true },
    { to: '/work-orders', label: '투입 계획', icon: NAV_ICON.plan },
    { to: '/supply', label: 'AMR 공급', icon: NAV_ICON.supply },
    { to: '/map', label: '공장 지도', icon: NAV_ICON.map },
    { to: '/incidents', label: 'AMR 고장 대응', icon: NAV_ICON.incident },
    { to: '/kit-jobs', label: '공급 이력', icon: NAV_ICON.kitJobs },
    { to: '/screw-runs', label: '체결 이력', icon: NAV_ICON.quality },
    { to: '/trace', label: '차량·로트 추적', icon: NAV_ICON.trace },
  ] },
  { group: '작업 공간', items: [
    { to: '/handovers', label: '교대 인계', icon: NAV_ICON.handover },
  ] },
]
const SECTION = [
  ['/supply', 'AMR 공급'], ['/incidents', 'AMR 고장 대응'], ['/kit-jobs', '공급 이력'], ['/screw-runs', '체결 이력'], ['/trace', '차량·로트 추적'],
  ['/handovers', '교대 인계'], ['/map', '공장 지도'], ['/work-orders', '투입 계획'], ['/users', '프로필'],
]
const crumb = computed(() => SECTION.find(([p]) => route.path.startsWith(p))?.[1] || '교대 현황')
const isActive = (item) => (item.exact ? route.path === item.to : route.path.startsWith(item.to))
onMounted(auth.refresh)

async function logout() {
  await auth.logout()
  router.push('/login')
}
</script>

<template>
  <div v-if="auth.isLoggedIn" class="shell">
    <aside class="sidebar">
      <RouterLink to="/" class="side-logo"><img :src="BRAND_MARK" alt="" />LineSync</RouterLink>
      <div v-for="g in NAV" :key="g.group">
        <div class="side-label">{{ g.group }}</div>
        <nav class="side-nav">
          <RouterLink v-for="it in g.items" :key="it.to" :to="it.to" :class="{ active: isActive(it) }">
            <img :src="it.icon" alt="" />{{ it.label }}
          </RouterLink>
        </nav>
      </div>
      <div class="side-footer">
        <RouterLink class="side-user" :to="`/users/${auth.user?.username}`">
          <UserAvatar :username="auth.user?.username" :name="auth.user?.display_name" :size="38" />
          <div><strong>{{ auth.user?.display_name }}</strong><small>{{ auth.user?.role_label || '역할 선택 필요' }}</small></div>
        </RouterLink>
        <button class="side-logout" @click="logout">로그아웃</button>
      </div>
    </aside>
    <div class="workspace">
      <header class="topbar">
        <div class="crumb">LineSync <span>/</span> <b>{{ crumb }}</b></div>
        <RouterLink class="quick-trace" to="/trace">차량 · 로트 검색 ↗</RouterLink>
        <nav class="mobile-nav">
          <RouterLink v-for="it in NAV.flatMap((g) => g.items)" :key="it.to" :to="it.to" :class="{ active: isActive(it) }">{{ it.label }}</RouterLink>
        </nav>
      </header>
      <RouterView />
    </div>
  </div>
  <RouterView v-else />
</template>

<style scoped>
.shell { display: grid; grid-template-columns: 220px minmax(0, 1fr); min-height: 100vh; }
.sidebar { background: var(--navy); color: #b0c6d1; padding: 22px 14px; display: flex; flex-direction: column; gap: 26px;
  position: sticky; top: 0; height: 100vh; }
.side-logo img { width: 168px; padding: 0 4px; display: block; }
.side-label { font-size: 11px; letter-spacing: .08em; color: #7996a5; margin: 0 12px 8px; font-weight: 700; }
.side-nav { display: flex; flex-direction: column; gap: 4px; }
.side-nav a { display: flex; align-items: center; gap: 10px; color: #b4c9d3; padding: 10px 12px; border-radius: 8px; font-weight: 600; font-size: 14px; text-decoration: none; }
.side-nav a img { width: 24px; height: 24px; border-radius: 6px; }
.side-nav a:hover { background: #173247; text-decoration: none; }
.side-nav a.active { background: #17423f; color: #c2fff0; box-shadow: inset 3px 0 var(--mint); }
.side-footer { margin-top: auto; border-top: 1px solid #264155; padding: 16px 6px 0; display: grid; gap: 10px; }
.side-user { display: flex; gap: 10px; align-items: center; text-decoration: none; }
.side-user:hover { text-decoration: none; }
.side-user strong { display: block; color: #f1f8fa; font-size: 14px; }
.side-user small { color: #8ca7b4; font-size: 12px; }
.side-logout { border: 1px solid #264155; background: transparent; color: #b4c9d3; border-radius: 7px; padding: 6px 0; font-size: 13px; }
.side-logout:hover { background: #173247; }
.workspace { min-width: 0; }
.topbar { background: #fff; border-bottom: 1px solid var(--line); height: 60px; display: flex; align-items: center; justify-content: space-between; padding: 0 28px; }
.crumb { font-weight: 700; font-size: 14px; }
.crumb span { color: #97aebb; font-weight: 400; margin: 0 2px; }
.mobile-nav { display: none; }
@media (max-width: 860px) {
  .shell { display: block; }
  .sidebar { display: none; }
  .topbar { height: auto; padding: 10px 14px; flex-direction: column; align-items: flex-start; gap: 8px; }
  .mobile-nav { display: flex; gap: 6px; overflow-x: auto; max-width: 100%; }
  .mobile-nav a { white-space: nowrap; border: 1px solid var(--line); border-radius: 7px; padding: 5px 10px; font-size: 13px; color: var(--ink); }
  .mobile-nav a.active { background: var(--primary); color: #fff; border-color: var(--primary); }
}
</style>
