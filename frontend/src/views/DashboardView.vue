<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import RiskBadge from '../components/RiskBadge.vue'
import { hms, min } from '../fmt'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()

const router = useRouter()
const d = ref(null)
const error = ref('')
let timer

async function load() {
  try {
    d.value = (await api.get('/dashboard/')).data
    error.value = ''
  } catch (e) {
    error.value = errorText(e)
  }
}

function open(item) {
  if (item.kind === 'supply') router.push(`/supply/${item.id}`)
  else router.push(`/work-orders/${item.work_order}`)
}

onMounted(() => { load(); timer = setInterval(load, 5000) })   // 5초마다 갱신
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>교대 현황 <DataBadge kind="demo" /></h1>
        <div class="sub" v-if="d">{{ hms(d.now) }} 기준 · 5초마다 갱신
          <span class="badge" :class="d.rmf_mode === 'mock' ? 'warn' : 'info'" style="margin-left:6px">
            {{ d.rmf_mode === 'mock' ? 'MOCK 모드' : '시뮬레이션 연동' }}
          </span>
        </div>
      </div>
      <RouterLink class="btn btn-outline-secondary" to="/handovers/new">교대 인계서 쓰기</RouterLink>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <template v-if="d">
      <div class="grid grid-4">
        <div class="panel kpi"><span class="label">진행 중 작업지시</span><span class="value">{{ d.work_orders_in_progress }}</span></div>
        <div class="panel kpi danger"><span class="label">공급 지연 위험</span><span class="value">{{ d.supply_danger }}</span><span class="sub">주의 {{ d.supply_warn }}건 · 진행 {{ d.supply_open }}건</span></div>
        <div class="panel kpi warn"><span class="label">체결 재검토 대기</span><span class="value">{{ d.review_pending }}</span></div>
        <div class="panel kpi danger"><span class="label">체결 대기(품번 불일치)</span><span class="value">{{ d.holds }}</span></div>
      </div>

      <div class="grid grid-2" style="margin-top:16px">
        <section class="panel">
          <h2>지금 먼저 확인할 작업 <span class="sub">추천 점수 순 · <RouterLink :to="`/users/${auth.user?.username}`">내 관심 항목</RouterLink> 반영</span></h2>
          <table class="table table-hover align-middle mb-0" v-if="d.next_checks.length">
            <thead><tr><th>#</th><th>작업</th><th>근거</th><th class="num">점수</th></tr></thead>
            <tbody>
              <tr v-for="(c, i) in d.next_checks" :key="c.kind + c.id" class="clickable" @click="open(c)">
                <td>{{ i + 1 }}</td>
                <td><RiskBadge :risk="c.risk" /> {{ c.title }} <span v-if="c.personal" class="badge info">내 관심</span><div class="sub mono">{{ c.code }}</div></td>
                <td><div class="reasons"><span v-for="r in c.reasons" :key="r" class="reason">{{ r }}</span></div></td>
                <td class="num">{{ c.score }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty">지금 개입할 작업이 없습니다.</p>
        </section>

        <section class="panel">
          <h2>AMR 상태</h2>
          <div v-for="a in d.amrs" :key="a.amr_id" class="amr">
            <div class="amr-id">{{ a.amr_id }}</div>
            <div>
              <span class="badge" :class="a.busy ? 'info' : 'neutral'">{{ a.status_label }}</span>
              <span v-if="a.task" class="sub"> {{ a.task }} · {{ a.vehicle_no }}</span>
            </div>
          </div>
          <p v-if="!d.amrs.length" class="empty">운반 중인 AMR이 없습니다.</p>
          <p v-if="d.rmf_mode === 'rmf'" class="sub" style="margin-top:12px">시뮬레이션 관제가 배차 대기 1순위부터 가져가 운반합니다. 지금 운반 중인 AMR만 표시합니다.</p>
          <p v-else class="sub" style="margin-top:12px">AMR이 비면 납기 여유가 가장 작은 요청 1건만 시뮬레이션 관제로 보냅니다.</p>
          <h2 class="mt-4">참고 데이터 <DataBadge kind="real" /></h2>
          <p class="m-0"><RouterLink to="/kit-jobs">MoRoOp 공급 이력 {{ d.data_counts.kit_jobs.toLocaleString() }}건</RouterLink></p>
          <p class="m-0"><RouterLink to="/screw-runs">PyScrew 체결 기록 {{ d.data_counts.screw_runs.toLocaleString() }}건</RouterLink></p>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.amr { display: flex; align-items: center; gap: 14px; padding: 12px 0; border-bottom: 1px solid var(--line); }
.amr:last-of-type { border-bottom: none; }
.amr-id { font-weight: 700; width: 64px; }
</style>
