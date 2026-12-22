<script setup>
import FactoryTour from '../components/FactoryTour.vue'
function pan(e) {
  if (e.pointerType !== 'mouse') return
  const box = e.currentTarget.getBoundingClientRect()
  e.currentTarget.style.setProperty('--pan', ((e.clientX-box.left)/box.width-.5)*-3+'%')
}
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
  <div class="page cockpit">
    <header class="factory-hero" @pointermove="pan" @pointerleave="$event.currentTarget.style.removeProperty('--pan')"><div class="hero-photo"></div>
      <div class="cell-name">CELL-01　/　도어 모듈 조립</div>
      <h1>교대 현황</h1>
      <div v-if="d" class="hero-meta">{{ hms(d.now) }} 기준 · 5초마다 갱신</div>
      <div class="hero-actions"><FactoryTour/><RouterLink class="btn btn-light" to="/map">공장 지도 ↗</RouterLink>
      </div>
      <div class="mode" v-if="d">{{ d.rmf_mode === 'mock' ? 'MOCK · 시연용 가상 데이터' : 'RMF 모드 · 시연용 가상 데이터' }}</div>
    </header>
    <p v-if="error" class="error">{{ error }}</p>

    <template v-if="d">
      <div class="grid grid-4">
        <div class="panel kpi"><span class="ico">↗</span><span class="label">진행 중 작업지시</span><span class="value">{{ d.work_orders_in_progress }}</span><span class="sub">공급부터 체결까지</span></div>
        <div class="panel kpi danger"><span class="ico">!</span><span class="label">공급 지연 위험</span><span class="value">{{ d.supply_danger }}</span><span class="sub">주의 {{ d.supply_warn }}건 · 진행 {{ d.supply_open }}건</span></div>
        <div class="panel kpi warn"><span class="ico">?</span><span class="label">체결 재검토 대기</span><span class="value">{{ d.review_pending }}</span><span class="sub">AI가 검토를 추천한 차량</span></div>
        <div class="panel kpi danger"><span class="ico">!</span><span class="label">품번 불일치 대기</span><span class="value">{{ d.holds }}</span><span class="sub">체결 전 보류</span></div>
      </div>

      <div class="dash-main"><section class="panel">
        <div class="card-head">
          <div><h2>우선 확인 작업</h2><p class="sub">추천 점수 순 · <RouterLink :to="`/users/${auth.user?.username}`">내 관심 항목</RouterLink> 반영</p></div>
          <RouterLink class="btn btn-outline-secondary btn-sm" to="/handovers/new">인계서 쓰기</RouterLink>
        </div>
        <table class="table table-hover align-middle mb-0" v-if="d.next_checks.length">
          <thead><tr><th>#</th><th>작업</th><th>대상</th><th>위험</th><th class="num">점수</th></tr></thead>
          <tbody>
            <tr v-for="(c, i) in d.next_checks" :key="c.kind + c.id" class="clickable" @click="open(c)">
              <td>{{ i + 1 }}</td>
              <td><RouterLink class="mono fw-bold" :to="c.kind === 'supply' ? '/supply/' + c.id : '/work-orders/' + c.work_order" @click.stop>{{ c.code }}</RouterLink><div class="sub">{{ KIND_LABEL[c.kind] }}</div></td>
              <td><div class="item"><img v-if="thumb(c)" :src="thumb(c)" alt="" class="part-mini" /><span>{{ c.title }} <span v-if="c.personal" class="badge info">내 관심</span><div class="sub">{{ c.part_no || c.work_order }}</div></span></div><details v-if="c.reasons?.length" @click.stop><summary>{{ c.reasons[0] }}</summary><div class="reasons"><span v-for="r in c.reasons.slice(1)" :key="r" class="reason">{{r}}</span></div></details></td>
              
              <td><RiskBadge :risk="c.risk" /></td>
              <td class="num">{{ c.score }}</td>
            </tr>
          </tbody>
        </table>
        <EmptyState v-else kind="events" text="지금 개입할 작업이 없습니다." />
      </section><section class="panel">
          <div class="card-head"><div><h2>AMR 상태　<RouterLink class="sub" to="/supply">공급 관리 ↗</RouterLink></h2><div class="sub">{{ d.rmf_mode === 'rmf' ? '운반 중인 AMR만 표시' : '전체 ' + d.amrs.length + '대 · 운반 중 ' + d.amrs.filter(a => a.busy).length + '대' }}</div></div></div>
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

      <details class="layout-plan"><summary>셀 배치와 이벤트 흐름</summary><section class="panel map-card">
          <div class="card-head">
            <div><h2>셀 배치와 이벤트 흐름</h2><p class="sub">창고 → 공용 통로 → 단일 차선 → 컨베이어 → 체결. 시뮬레이션과 같은 이벤트 이름을 씁니다.</p></div>
          </div>
          <div class="map-wrap"><img :src="CELL_DIAGRAM" alt="단일 셀 배치도. 창고 A(DM-A01)와 창고 B(DM-B01)에서 AMR-01, AMR-02가 공용 통로와 단일 차선을 지나 CELL-01 컨베이어로 인계한다. 이벤트는 DISPATCHED, AMR_ARRIVED, HANDOVER_DONE, AT_STATION, FASTENED 순서." /></div>
          <div class="map-foot"><span><i class="dot" style="background:var(--part-a)"></i>A차종 공급 (DM-A01)</span><span><i class="dot" style="background:var(--part-b)"></i>B차종 공급 (DM-B01)</span></div>
        </section>

        </details>
    </template>
  </div>
</template>

<style scoped>
.dash-main { display: grid; grid-template-columns: minmax(0, 2.25fr) minmax(260px, 1fr); gap: 16px; margin-top: 16px; align-items: start; }
@media (max-width: 1070px) { .dash-main { grid-template-columns: 1fr; } }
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

