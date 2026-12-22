<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import { partImage } from '../assets'
import EmptyState from '../components/EmptyState.vue'
import DataBadge from '../components/DataBadge.vue'
import RiskBadge from '../components/RiskBadge.vue'
import { SOURCE_LABEL, hm, min } from '../fmt'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const rows = ref([])
const filter = ref('open')
const message = ref('')
const error = ref('')
let timer

async function load() {
  try {
    const params = filter.value === 'all' ? { sort: 'slack' } : { status: 'open', sort: 'slack' }
    rows.value = (await api.get('/supply-tasks/', { params })).data
  } catch (e) { error.value = errorText(e) }
}

async function act(path, done) {
  error.value = ''
  try {
    const { data } = await api.post(path)
    message.value = done(data)
    await load()
  } catch (e) { error.value = errorText(e) }
}

const generate = () => act('/supply-tasks/', (d) => (d.length ? `공급 요청 ${d.length}건 생성: ${d.map((t) => t.code).join(', ')}` : '새로 만들 공급 요청이 없습니다. (부품표·공정 앞 재고 기준)'))
const dispatch = () => act('/dispatches/', (d) => d.sent.map((s) => `${s.task} → ${s.amr_id}`).join(', ') + ' 배차')

const counts = computed(() => ({
  danger: rows.value.filter((r) => r.risk === 'danger').length,
  warn: rows.value.filter((r) => r.risk === 'warn').length,
}))

onMounted(() => { load(); timer = setInterval(load, 5000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>AMR 공급 요청 <DataBadge kind="demo" /></h1>
        <div class="sub">납기 여유 = 부품 필요 시각 − 예상 도착 시각 (배차 대기: 요청→도착 리드타임 예측, 운반 중: 남은 운반 시간) · 위험 {{ counts.danger }}건 · 주의 {{ counts.warn }}건</div>
      </div>
      <div class="btn-row">
        <div class="tabs">
          <button :class="{ on: filter === 'open' }" @click="filter = 'open'; load()">진행 중</button>
          <button :class="{ on: filter === 'all' }" @click="filter = 'all'; load()">전체</button>
        </div>
        <button class="btn btn-outline-secondary" :disabled="!auth.can('production')" @click="generate">공급 요청 자동 생성</button>
        <button class="btn btn-primary" :disabled="!auth.can('production')" @click="dispatch">빈 AMR에 배차</button>
      </div>
    </div>
    <p v-if="!auth.can('production')" class="sub">공급 요청 생성과 배차는 생산 관리자만 할 수 있습니다.</p>
    <p v-if="message" class="notice">{{ message }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="panel" style="margin-top:12px">
      <table class="table table-hover align-middle mb-0" v-if="rows.length">
        <thead>
          <tr><th>위험</th><th>요청</th><th>차량</th><th>부품 · 로트</th><th>필요 시각</th><th class="num">예상 소요</th><th class="num">납기 여유</th><th>AMR</th><th>상태</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="clickable" @click="router.push(`/supply/${r.id}`)">
            <td><RiskBadge :risk="r.risk" /></td>
            <td class="mono">{{ r.code }}<span v-if="r.priority_boost" class="badge info" style="margin-left:4px">우선</span></td>
            <td>{{ r.vehicle_no }} <span class="sub">{{ r.car_type }}차종</span></td>
            <td><div class="item"><img v-if="partImage(r.part_no)" :src="partImage(r.part_no)" alt="" class="part-mini" /><span>{{ r.part_name }}<div class="sub">{{ r.part_no }} · {{ r.lot_no || '-' }}</div></span></div></td>
            <td>{{ hm(r.required_at) }}</td>
            <td class="num">{{ min(r.predicted_travel_sec) }}<div class="sub">{{ SOURCE_LABEL[r.prediction_source] }}</div></td>
            <td class="num" :style="{ color: r.slack_sec < 0 ? 'var(--danger)' : '' }">{{ min(r.slack_sec) }}</td>
            <td>{{ r.amr_id || '-' }}</td>
            <td>{{ r.status_label }}</td>
          </tr>
        </tbody>
      </table>
      <EmptyState v-else kind="supply" text="공급 요청이 없습니다." />
    </div>
  </div>
</template>
