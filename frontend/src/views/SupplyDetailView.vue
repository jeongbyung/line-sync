<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import api, { errorText } from '../api'
import { partImage } from '../assets'
import DataBadge from '../components/DataBadge.vue'
import RiskBadge from '../components/RiskBadge.vue'
import { EVENT_LABEL, SOURCE_LABEL, hm, hms, min } from '../fmt'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const t = ref(null)
const error = ref('')
const reason = ref('')

async function load() {
  try { t.value = (await api.get(`/supply-tasks/${route.params.id}/`)).data } catch (e) { error.value = errorText(e) }
}

async function boost() {
  error.value = ''
  try {
    await api.patch(`/supply-tasks/${t.value.id}/`, { priority_boost: t.value.priority_boost + 1, reason: reason.value || '지연 위험' })
    reason.value = ''
    await load()
  } catch (e) { error.value = errorText(e) }
}

async function advance() {
  error.value = ''
  try { await api.post(`/supply-tasks/${t.value.id}/events/`); await load() } catch (e) { error.value = errorText(e) }
}

let timer
onMounted(() => { load(); timer = setInterval(load, 5000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page" v-if="t">
    <div class="page-head">
      <div class="who">
        <img v-if="partImage(t.part_no)" :src="partImage(t.part_no)" :alt="t.part_no" class="part-thumb" />
        <div>
        <div class="sub"><RouterLink to="/supply">AMR 공급</RouterLink> / {{ t.code }}</div>
        <h1>{{ t.vehicle_no }} {{ t.part_name }} 공급 <RiskBadge :risk="t.risk" /> <DataBadge kind="demo" /></h1>
        <div class="sub">작업지시 <RouterLink :to="`/work-orders/${t.work_order}`">{{ t.work_order }}</RouterLink> · {{ t.car_type }}차종 · {{ t.part_no }}</div>
        </div>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid grid-2">
      <section class="panel">
        <h2>납기 여유 계산</h2>
        <table class="table table-hover align-middle mb-0">
          <tbody>
            <tr><th>부품 필요 시각</th><td>{{ hms(t.required_at) }}</td></tr>
            <tr><th>{{ t.status === 'PENDING' ? '예상 리드타임 (요청→도착)' : '예상 운반 시간 (출발→도착)' }}</th><td>{{ min(t.predicted_travel_sec) }} <span class="sub">({{ SOURCE_LABEL[t.prediction_source] }})</span></td></tr>
            <tr><th>{{ t.arrived_at ? '실제 도착' : '예상 도착' }}</th><td>{{ hms(t.expected_arrival) }}</td></tr>
            <tr><th>납기 여유</th><td :style="{ color: t.slack_sec < 0 ? 'var(--danger)' : '', fontWeight: 700 }">{{ min(t.slack_sec) }}</td></tr>
            <tr><th>픽업 → 하역</th><td>{{ t.pickup }} → {{ t.dropoff }}</td></tr>
            <tr><th>로트</th><td><RouterLink v-if="t.lot_no" :to="`/trace?q=${t.lot_no}`">{{ t.lot_no }}</RouterLink><span v-else>-</span></td></tr>
            <tr><th>배정 AMR</th><td>{{ t.amr_id || '배차 대기' }}</td></tr>
            <tr><th>상태</th><td>{{ t.status_label }}</td></tr>
          </tbody>
        </table>

        <div v-if="t.status === 'PENDING'" style="margin-top:16px">
          <h3>조치: 우선순위 올리기</h3>
          <p class="sub">다음 배차 때 납기 여유와 관계없이 먼저 보냅니다.<template v-if="!auth.can('production')"> 생산 관리자만 할 수 있습니다.</template></p>
          <div class="btn-row"><input class="form-control" v-model="reason" placeholder="사유 (예: 라인 정지 임박)" style="flex:1" /><button class="btn btn-primary" :disabled="!auth.can('production')" @click="boost">우선순위 올리기</button></div>
        </div>
        <div v-if="['DISPATCHED', 'ARRIVED'].includes(t.status)" style="margin-top:16px">
          <button class="btn btn-outline-secondary" @click="advance">MOCK: 다음 단계로 진행</button>
          <span class="sub"> 시뮬레이션 없이 시연할 때 사용</span>
        </div>
      </section>

      <section class="panel">
        <h2>상태 타임라인</h2>
        <ul class="timeline">
          <li v-for="e in t.events" :key="e.id">
            <div><b>{{ EVENT_LABEL[e.event_type] || e.event_type }}</b> <span class="badge neutral">{{ e.source }}</span></div>
            <div class="t">{{ hms(e.occurred_at) }}<span v-if="e.amr_id"> · {{ e.amr_id }}</span></div>
          </li>
        </ul>
      </section>
    </div>
  </div>
</template>
