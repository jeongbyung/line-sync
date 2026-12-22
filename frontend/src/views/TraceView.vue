<script setup>
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import { dt } from '../fmt'

const route = useRoute()
const router = useRouter()
const q = ref(route.query.q || '')
const result = ref(null)
const error = ref('')

async function search() {
  error.value = ''
  if (!q.value.trim()) return
  router.replace({ query: { q: q.value.trim().toUpperCase() } })
  try { result.value = (await api.get('/trace/', { params: { q: q.value } })).data } catch (e) {
    result.value = null
    error.value = errorText(e)
  }
}

onMounted(() => { if (q.value) search() })
watch(() => route.query.q, (v) => { if (v && v !== q.value) { q.value = v; search() } })
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>차량 · 로트 추적 <DataBadge kind="demo" /></h1>
        <div class="sub">차량 번호(V024) 또는 로트 번호(L017)로 공급 → 인계 → 체결 이력을 찾습니다.</div>
      </div>
    </div>
    <form class="panel btn-row" @submit.prevent="search">
      <input class="form-control" v-model="q" placeholder="예: L017 또는 V024" style="flex:1; text-transform:uppercase" />
      <button class="btn btn-primary" type="submit">검색</button>
    </form>
    <p v-if="error" class="error">{{ error }}</p>

    <section v-if="result" class="panel" style="margin-top:16px">
      <template v-if="result.type === 'lot'">
        <h2>로트 {{ result.lot.lot_no }} <span class="sub">{{ result.lot.part_no }} {{ result.lot.part_name }} · 입고 {{ dt(result.lot.received_at) }}</span></h2>
        <p class="sub">이 로트가 공급된 차량 {{ result.rows.length }}대</p>
      </template>
      <template v-else-if="result.type === 'vehicle'">
        <h2>차량 {{ result.work_order.vehicle_no }} <span class="sub">{{ result.work_order.code }} · {{ result.work_order.car_type }}차종 · {{ result.work_order.status_label }}</span></h2>
      </template>
      <p v-else class="empty">찾는 차량이나 로트가 없습니다.</p>

      <table class="table table-hover align-middle mb-0" v-if="result.rows.length">
        <thead><tr><th>차량</th><th>작업지시</th><th>부품</th><th>로트</th><th>AMR</th><th>인계</th><th>체결</th><th>판정</th><th>상태</th></tr></thead>
        <tbody>
          <tr v-for="r in result.rows" :key="r.work_order + r.part_no">
            <td><b>{{ r.vehicle_no }}</b></td>
            <td><RouterLink :to="`/work-orders/${r.work_order}`">{{ r.work_order }}</RouterLink></td>
            <td>{{ r.part_name }}</td>
            <td><RouterLink v-if="r.lot_no" :to="`/trace?q=${r.lot_no}`">{{ r.lot_no }}</RouterLink></td>
            <td>{{ r.amr_id || '-' }}</td>
            <td>{{ dt(r.handed_over_at) }}</td>
            <td>{{ dt(r.fastened_at) }}</td>
            <td><span v-if="r.judgement" class="badge" :class="r.judgement === '정상' ? 'ok' : 'warn'">{{ r.judgement }}</span><span v-else>-</span></td>
            <td>{{ r.status_label }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
