<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import EmptyState from '../components/EmptyState.vue'
import IncidentPanel from '../components/IncidentPanel.vue'
import SafetyVideos from '../components/SafetyVideos.vue'
import { dt } from '../fmt'
import { useAuthStore } from '../stores/auth'
import { useSimState } from '../useSimState'

// AMR 고장 이력과 평균 정지 시간. 시간(초)은 모두 공장(시뮬레이션) 시간이다.
const auth = useAuthStore()
const { state } = useSimState()
const rows = ref([])
const sum = ref(null)
const error = ref('')
const demo = ref({ line: 2, code: 'path' })
const notice = ref('')
const usedUp = computed(() => demo.value.code === 'drive' && state.value.lines?.find((l) => l.k === demo.value.line)?.drive_down)
const lastCode = computed(() => (rows.value.find((r) => ['OPEN', 'ACTING'].includes(r.status)) || rows.value[0])?.code)
let timer

const sec = (s) => (s == null ? '-' : s >= 60 ? `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초` : `${Math.round(s)}초`)
const byWay = computed(() => (sum.value?.by_resolution || []).filter((r) => r.resolution))
const TONE = { OPEN: 'danger', ACTING: 'warn', RESOLVED: 'ok', CLOSED: 'neutral' }

async function load() {
  try {
    const [a, b] = await Promise.all([api.get('/incidents/'), api.get('/incidents/summary/')])
    rows.value = a.data
    sum.value = b.data
    error.value = ''
  } catch (e) { error.value = errorText(e) }
}
async function breakOne() {
  notice.value = ''
  try {
    await api.post('/sim/faults/', demo.value)
    notice.value = `라인 ${demo.value.line}에 고장을 요청했습니다.`
  } catch (e) { error.value = errorText(e) }
}
onMounted(() => { load(); timer = setInterval(load, 2000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>AMR 고장 대응 <DataBadge kind="sim" /></h1>
        <div class="sub">고장을 알리고, 원격 재시도나 현장 출동을 지시하고, 멈춘 시간을 기록합니다. 시간은 공장(시뮬레이션) 시간입니다.</div>
      </div>
      <form class="demo" @submit.prevent="breakOne">
        <span class="sub">시연용 고장 내기</span>
        <select v-model.number="demo.line" class="form-select form-select-sm" aria-label="라인"><option v-for="k in 3" :key="k" :value="k">라인 {{ k }}</option></select>
        <select v-model="demo.code" class="form-select form-select-sm" aria-label="고장 종류"><option value="path">주행 경로 이탈</option><option value="drive">구동부 이상</option></select>
        <button class="btn btn-sm btn-outline-secondary" :disabled="!auth.can('production') || !state.online || usedUp">발생</button>
        <span v-if="usedUp" class="sub">이 라인은 예비 AMR을 이미 썼습니다.</span>
      </form>
    </div>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="notice" class="sub">{{ notice }}</p>
    <p v-if="!auth.can('production')" class="sub">조치와 시연용 고장은 생산 관리자만 할 수 있습니다.</p>
    <IncidentPanel :state="state" />

    <div v-if="sum" class="grid grid-4 mb-3">
      <div class="panel kpi" :class="{ danger: sum.active }"><span class="label">지금 고장</span><span class="value">{{ sum.active }}</span><span class="sub">복구된 고장 {{ sum.count }}건</span></div>
      <div class="panel kpi"><span class="label">평균 정지 시간</span><span class="value">{{ sec(sum.stop_avg) }}</span><span class="sub">고장 난 자리에 서 있던 시간 · 최대 {{ sec(sum.stop_max) }}</span></div>
      <div class="panel kpi"><span class="label">첫 조치까지</span><span class="value">{{ sec(sum.response_avg) }}</span><span class="sub">고장부터 관제자가 누르기까지 평균</span></div>
      <div class="panel kpi" :class="{ warn: sum.unattended }"><span class="label">조치 없이 지나간 고장</span><span class="value">{{ sum.unattended }}</span><span class="sub">현장에서 뒤늦게 발견</span></div>
    </div>

    <SafetyVideos :code="lastCode" />

    <section class="panel">
      <h2>고장 이력</h2>
      <p v-if="byWay.length" class="ways"><span v-for="w in byWay" :key="w.resolution" class="sub"><b>{{ w.resolution }}</b> {{ w.count }}건 · 평균 정지 {{ sec(w.stop_avg) }}</span></p>
      <div v-if="rows.length" class="table-responsive">
        <table class="table align-middle mb-0">
          <thead><tr><th>번호</th><th>발생</th><th>AMR</th><th>고장</th><th>상태</th><th>조치</th><th class="num">첫 조치</th><th class="num">정지 시간</th><th class="num">막힌 AMR</th><th>복구 방법</th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.id">
              <td class="text-nowrap">{{ r.ref }}</td>
              <td class="sub">{{ dt(r.occurred_at) }}</td>
              <td class="text-nowrap">{{ r.amr_id }} <span class="sub">라인 {{ r.line }}</span></td>
              <td>{{ r.title }} <span class="badge" :class="r.level === 'FATAL' ? 'danger' : 'warn'">{{ r.level_label }}</span></td>
              <td><span class="badge" :class="TONE[r.status]">{{ r.status_label }}</span></td>
              <td class="sub"><div v-for="a in r.actions" :key="a.id">{{ a.kind_label }} {{ a.status_label }}{{ a.requested_by ? ` · ${a.requested_by}` : '' }}</div><span v-if="!r.actions.length">없음</span></td>
              <td class="num">{{ sec(r.response_sec) }}</td>
              <td class="num">{{ sec(r.stop_sec) }}</td>
              <td class="num">{{ r.max_blocked }}대</td>
              <td class="sub">{{ r.resolution || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState v-else kind="events" text="아직 고장 기록이 없습니다." />
    </section>
  </div>
</template>

<style scoped>
.demo { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.demo .form-select { width: auto; }
.ways { display: flex; gap: 6px 20px; flex-wrap: wrap; margin: 0 0 12px; }
.ways b { color: var(--ink); }
</style>
