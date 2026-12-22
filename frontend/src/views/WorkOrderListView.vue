<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import { dt } from '../fmt'
import { useAuthStore } from '../stores/auth'

// 차량 투입 계획 (F02): 작업지시 목록과 등록. 등록하면 '공급 요청 자동 생성'의 대상이 된다.
const auth = useAuthStore()
const router = useRouter()
const rows = ref([])
const error = ref('')
const message = ref('')
const fieldErrors = ref({})
const saving = ref(false)
const showDone = ref(false)
let timer

function defaultPlanned() {
  const d = new Date(Date.now() + 15 * 60 * 1000)
  d.setSeconds(0, 0)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const form = ref({ vehicle_no: '', car_type: 'A', planned_at: defaultPlanned(), sequence: '' })

async function load() {
  try { rows.value = (await api.get('/work-orders/')).data } catch (e) { error.value = errorText(e) }
}

const shown = computed(() => (showDone.value ? rows.value : rows.value.filter((r) => r.status !== 'FASTENED')))
const nextSeq = computed(() => Math.max(0, ...rows.value.map((r) => r.sequence)) + 1)

async function submit() {
  error.value = ''
  message.value = ''
  fieldErrors.value = {}
  saving.value = true
  try {
    const body = { vehicle_no: form.value.vehicle_no, car_type: form.value.car_type,
                   planned_at: new Date(form.value.planned_at).toISOString() }
    if (form.value.sequence) body.sequence = Number(form.value.sequence)
    const { data } = await api.post('/work-orders/', body)
    message.value = `${data.code} · ${data.vehicle_no} 등록 (투입 순서 ${data.sequence}). '공급 요청 생성'을 누르면 부족 부품 공급 요청이 만들어집니다.`
    form.value = { vehicle_no: '', car_type: form.value.car_type, planned_at: defaultPlanned(), sequence: '' }
    await load()
  } catch (e) {
    if (e.response?.status === 400 && typeof e.response.data === 'object') fieldErrors.value = e.response.data
    else error.value = errorText(e)
  } finally { saving.value = false }
}

async function generate() {
  error.value = ''
  try {
    const { data } = await api.post('/supply-tasks/')
    message.value = data.length ? `공급 요청 ${data.length}건 생성: ${data.map((t) => t.code).join(', ')}` : '새로 만들 공급 요청이 없습니다. (부품표·공정 앞 재고 기준)'
  } catch (e) { error.value = errorText(e) }
}

const badge = (s) => ({ FASTENED: 'done', HOLD: 'danger', REVIEW: 'danger', REQUESTED: 'neutral' }[s] || 'info')
const fe = (k) => (fieldErrors.value[k] || []).join(' ')

onMounted(() => { load(); timer = setInterval(load, 5000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>차량 투입 계획 <DataBadge kind="demo" /></h1>
        <div class="sub">작업지시는 투입 순서대로 라인에 들어갑니다 · 진행 중 {{ rows.filter((r) => r.status !== 'FASTENED').length }}대 · 완료 {{ rows.filter((r) => r.status === 'FASTENED').length }}대</div>
      </div>
      <div class="btn-row">
        <button class="btn btn-outline-secondary" :disabled="!auth.can('production')" @click="generate">공급 요청 생성</button>
        <RouterLink class="btn btn-outline-secondary" to="/supply">AMR 공급 보기</RouterLink>
      </div>
    </div>
    <p v-if="message" class="notice">{{ message }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid plan-grid">
      <form class="panel" @submit.prevent="submit">
        <h2>투입 계획 등록</h2>
        <p v-if="!auth.can('production')" class="sub">등록은 생산 관리자만 할 수 있습니다.</p>
        <label for="vn">차량 번호</label>
        <input id="vn" class="form-control" v-model="form.vehicle_no" placeholder="예: V043" maxlength="10" required />
        <p v-if="fe('vehicle_no')" class="error">{{ fe('vehicle_no') }}</p>
        <label for="ct">차종</label>
        <select id="ct" class="form-select" v-model="form.car_type">
          <option value="A">A차종</option>
          <option value="B">B차종</option>
        </select>
        <p v-if="fe('car_type')" class="error">{{ fe('car_type') }}</p>
        <label for="pa">라인 도착 예정 시각</label>
        <input id="pa" class="form-control" type="datetime-local" v-model="form.planned_at" required />
        <p v-if="fe('planned_at')" class="error">{{ fe('planned_at') }}</p>
        <label for="sq">투입 순서 <span class="sub">(비우면 {{ nextSeq }}번)</span></label>
        <input id="sq" class="form-control" type="number" min="1" v-model="form.sequence" :placeholder="String(nextSeq)" />
        <p v-if="fe('sequence')" class="error">{{ fe('sequence') }}</p>
        <button class="btn btn-primary w-100 mt-3" :disabled="saving || !auth.can('production')">{{ saving ? '등록 중…' : '등록' }}</button>
        <p class="sub" style="margin-top:10px">작업지시 번호는 자동으로 붙습니다. 등록 후 '공급 요청 생성'을 누르면 차종 부품표와 공정 앞 재고를 비교해 부족한 부품의 공급 요청이 만들어집니다.</p>
      </form>

      <section class="panel">
        <div class="list-head">
          <h2>작업지시</h2>
          <label class="check"><input type="checkbox" v-model="showDone" /> 체결 완료 포함</label>
        </div>
        <table class="table table-hover align-middle mb-0" v-if="shown.length">
          <thead><tr><th class="num">순서</th><th>작업지시</th><th>차량</th><th>차종</th><th>라인 도착 예정</th><th>상태</th></tr></thead>
          <tbody>
            <tr v-for="r in shown" :key="r.id" class="clickable" @click="router.push(`/work-orders/${r.code}`)">
              <td class="num">{{ r.sequence }}</td>
              <td class="mono">{{ r.code }}</td>
              <td>{{ r.vehicle_no }}</td>
              <td>{{ r.car_type }}차종</td>
              <td>{{ dt(r.planned_at) }}</td>
              <td><span class="badge" :class="badge(r.status)">{{ r.status_label }}</span></td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty">진행 중인 작업지시가 없습니다.</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.plan-grid { grid-template-columns: 320px minmax(0, 1fr); align-items: start; }
h2 { font-size: 16px; margin: 0 0 6px; }
.list-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.check { display: flex; align-items: center; gap: 6px; margin: 0; }
@media (max-width: 900px) { .plan-grid { grid-template-columns: 1fr; } }
</style>
