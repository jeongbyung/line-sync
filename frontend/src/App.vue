<script setup>
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from './stores/auth'

const auth = useAuthStore()
const router = useRouter()

onMounted(auth.refresh)

async function logout() {
  await auth.logout()
  router.push('/login')
}
</script>

<template>
  <nav v-if="auth.isLoggedIn" class="navbar navbar-expand-lg navbar-dark topbar">
    <div class="container-xl">
      <RouterLink to="/" class="navbar-brand brand">CellSync <span>의장 셀 교대 관제</span></RouterLink>
      <ul class="navbar-nav me-auto">
        <li class="nav-item"><RouterLink class="nav-link" to="/" exact-active-class="active">교대 현황</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/work-orders" active-class="active">투입 계획</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/supply" active-class="active">AMR 공급</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/map" active-class="active">공장 지도</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/kit-jobs" active-class="active">공급 이력</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/screw-runs" active-class="active">체결 이력</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/trace" active-class="active">차량·로트 추적</RouterLink></li>
        <li class="nav-item"><RouterLink class="nav-link" to="/handovers" active-class="active">교대 인계</RouterLink></li>
      </ul>
      <div class="d-flex align-items-center gap-2">
        <RouterLink class="me-link" :to="`/users/${auth.user?.username}`">{{ auth.user?.display_name }} <span class="role">{{ auth.user?.role_label || '역할 선택 필요' }}</span></RouterLink>
        <button class="btn btn-sm btn-outline-light" @click="logout">로그아웃</button>
      </div>
    </div>
  </nav>
  <RouterView />
</template>

<style scoped>
.topbar { background: var(--navy); }
.brand { font-weight: 800; font-size: 17px; }
.brand span { font-weight: 500; font-size: 13px; color: #a9b8cf; margin-left: 6px; }
.nav-link { font-size: 14px; border-radius: 7px; padding: 6px 11px !important; }
.nav-link.active { background: var(--navy-2); font-weight: 600; }
.role { font-size: 12px; color: #a9b8cf; }
.me-link { color: #c8d3e3; font-size: 14px; }
</style>
