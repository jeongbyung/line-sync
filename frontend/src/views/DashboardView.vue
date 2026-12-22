<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import { CELL_DIAGRAM, amrIcon, partImage } from '../assets'
import EmptyState from '../components/EmptyState.vue'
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

const KIND_LABEL = { supply: '공급 요청', fastening: '체결 재검토', hold: '체결 대기' }
const thumb = (c) => (c.kind === 'supply' ? partImage(c.part_no) : null)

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
        <div class="sub" v-if="d">CELL-01 · AMR {{ d.amrs.length }}대 · {{ hms(d.now) }} 기준, 5초마다 갱신
          <span class="badge" :class="d.rmf_mode === 'mock' ? 'warn' : 'ok'" style="margin-left:6px">
            {{ d.rmf_mode === 'mock' ? 'MOCK 모드' : '시뮬레이션 연동' }}
          </span>
        </div>
      </div>
      <RouterLink class="btn btn-primary" to="/handovers/new">교대 인계서 쓰기</RouterLink>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <template v-if="d">
      <div class="grid grid-4">
        <div class="panel kpi"><span class="ico">↗</span><span class="label">진행 중 작업지시</span><span class="value">{{ d.work_orders_in_progress }}</span><span class="sub">공급부터 체결까지 진행 중</span></div>
        <div class="panel kpi danger"><span class="ico">!</span><span class="label">공급 지연 위험</span><span class="value">{{ d.supply_danger }}</span><span class="sub">주의 {{ d.supply_warn }}건 · 진행 {{ d.supply_open }}건</span></div>
        <div class="panel kpi warn"><span class="ico">✓</span><span class="label">체결 재검토 대기</span><span class="value">{{ d.review_pending }}</span><span class="sub">학습 모델이 다시 볼 차량으로 분류</span></div>
        <div class="panel kpi danger"><span class="ico">!</span><span class="label">품번 불일치 대기</span><span class="value">{{ d.holds }}</span><span class="sub">체결 전에 멈춘 차량</span></div>
      </div>

      <div class="dash-main">
        <section class="panel map-card">
          <div class="card-head">
            <div><h2>셀 배치와 이벤트 흐름</h2><p class="sub">창고 → 공용 통로 → 단일 차선 → 컨베이어 → 체결. 시뮬레이션과 같은 이벤트 이름을 씁니다.</p></div>
          </div>
          <div class="map-wrap"><img :src="CELL_DIAGRAM" alt="단일 셀 배치도. 창고 A(DM-A01)와 창고 B(DM-B01)에서 AMR-01, AMR-02가 공용 통로와 단일 차선을 지나 CELL-01 컨베이어로 인계한다. 이벤트는 DISPATCHED, AMR_ARRIVED, HANDOVER_DONE, AT_STATION, FASTENED 순서." /></div>
          <div class="map-foot"><span><i class="dot" style="background:var(--part-a)"></i>A차종 공급 (DM-A01)</span><span><i class="dot" style="background:var(--part-b)"></i>B차종 공급 (DM-B01)</span></div>
        </section>

        <section class="panel">
          <div class="card-head"><div><h2>AMR 상태</h2><p class="sub">{{ d.rmf_mode === 'rmf' ? '시뮬레이션 관제가 배차 대기 1순위부터 가져갑니다. 지금 운반 중인 AMR만 표시합니다.' : 'AMR이 비면 납기 여유가 가장 작은 요청 1건만 시뮬레이션 관제로 보냅니다.' }}</p></div></div>
          <div class="amr-grid">
            <div v-for="a in d.amrs" :key="a.amr_id" class="amr-card" :class="{ busy: a.busy }">
              <img :src="amrIcon(a.status_label)" :alt="a.status_label" />
              <div>
                <b>{{ a.amr_id }}</b>
                <span class="badge" :class="a.busy ? 'info' : 'neutral'">{{ a.status_label }}</span>
                <div class="sub" v-if="a.task"><RouterLink :to="`/supply/${a.task_id}`">{{ a.task }}</RouterLink> · {{ a.vehicle_no }}</div>
                <div class="sub" v-else>배차 대기</div>
              </div>
            </div>
          </div>
          <p v-if="!d.amrs.length" class="empty">운반 중인 AMR이 없습니다.</p>
          <h2 class="mt-4">참고 데이터 <DataBadge kind="real" /></h2>
          <RouterLink to="/kit-jobs" class="data-link"><span>MoRoOp 공급 이력</span><b>{{ d.data_counts.kit_jobs.toLocaleString() }}건</b></RouterLink>
          <RouterLink to="/screw-runs" class="data-link"><span>PyScrew 체결 기록</span><b>{{ d.data_counts.screw_runs.toLocaleString() }}건</b></RouterLink>
        </section>
      </div>

      <section class="panel" style="margin-top:16px">
        <div class="card-head">
          <div><h2>지금 먼저 확인할 작업</h2><p class="sub">추천 점수 순 · <RouterLink :to="`/users/${auth.user?.username}`">내 관심 항목</RouterLink> 반영 · 행을 누르면 상세로 이동</p></div>
          <RouterLink class="btn btn-outline-secondary btn-sm" to="/supply">공급 목록</RouterLink>
        </div>
        <table class="table table-hover align-middle mb-0" v-if="d.next_checks.length">
          <thead><tr><th>#</th><th>작업</th><th>대상</th><th>근거</th><th>위험</th><th class="num">점수</th></tr></thead>
          <tbody>
            <tr v-for="(c, i) in d.next_checks" :key="c.kind + c.id" class="clickable" @click="open(c)">
              <td>{{ i + 1 }}</td>
              <td><b class="mono">{{ c.code }}</b><div class="sub">{{ KIND_LABEL[c.kind] }}</div></td>
              <td><div class="item"><img v-if="thumb(c)" :src="thumb(c)" alt="" class="part-mini" /><span>{{ c.title }} <span v-if="c.personal" class="badge info">내 관심</span><div class="sub">{{ c.part_no || c.work_order }}</div></span></div></td>
              <td><div class="reasons"><span v-for="r in c.reasons" :key="r" class="reason">{{ r }}</span></div></td>
              <td><RiskBadge :risk="c.risk" /></td>
              <td class="num">{{ c.score }}</td>
            </tr>
          </tbody>
        </table>
        <EmptyState v-else kind="events" text="지금 개입할 작업이 없습니다." />
      </section>
    </template>
  </div>
</template>

<style scoped>
.dash-main { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(280px, 1fr); gap: 16px; margin-top: 16px; align-items: start; }
@media (max-width: 1100px) { .dash-main { grid-template-columns: 1fr; } }
.card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
.card-head h2 { margin: 0 0 2px; }
.map-wrap { background: var(--navy); border-radius: 9px; overflow: hidden; }
.map-wrap img { width: 100%; display: block; }
.map-foot { display: flex; gap: 16px; flex-wrap: wrap; color: var(--muted); font-size: 12px; margin-top: 10px; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 5px; }
.amr-grid { display: grid; gap: 10px; }
.amr-card { display: flex; gap: 12px; align-items: center; border: 1px solid #dae5eb; border-radius: 9px; padding: 10px 12px; background: #f8fbfc; }
.amr-card.busy { border-color: #9fd9cc; background: #eef8f5; }
.amr-card img { width: 46px; height: 46px; flex: none; }
.amr-card b { margin-right: 8px; }
.data-link { display: flex; justify-content: space-between; padding: 9px 0; border-bottom: 1px solid var(--line); color: var(--ink); }
.data-link:last-child { border-bottom: none; }
.data-link b { color: var(--primary); }
</style>
