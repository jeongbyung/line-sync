<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import api, { errorText } from '../api'
import { useAuthStore } from '../stores/auth'

// AMR 고장 알림과 조치. 고장 기록은 /incidents/, 실시간 값(막힌 대수·남은 부품)은 시뮬레이션 상태(state)에서 가져온다.
const props = defineProps({ state: { type: Object, required: true } })
const auth = useAuthStore()
const list = ref([])
const finished = ref([])          // 방금 끝난 고장 (잠깐 보여 주고 지운다)
const error = ref('')
const sending = ref(null)
let timer
let closed = false

const KIND = { panel: '도어 패널', module: '도어 모듈', speaker: '스피커', screw: '나사', trim: '도어 트림' }
const live = (i) => props.state.robots?.find((r) => r.fault?.id === i.id)?.fault
const online = computed(() => !!props.state.online)
const failedRetry = (i) => i.actions.some((a) => a.kind === 'retry' && a.status === 'FAILED')
const pending = (i) => i.actions.find((a) => ['PENDING', 'RUNNING'].includes(a.status))
const canAct = (i) => online.value && auth.can('production') && i.state === 'down' && !pending(i) && sending.value !== i.id
// 먼저 권하는 조치: 원격으로 풀 수 있는 등급이고 아직 실패한 적이 없으면 재시도, 아니면 현장 출동
const advice = (i) => (i.level === 'CRITICAL' && !failedRetry(i) ? 'retry' : 'dispatch')
const reason = (i) => (failedRetry(i) ? '재시도가 실패했습니다. 사람이 가서 통로를 비워야 합니다.'
  : i.level === 'CRITICAL' ? '원격으로 풀 수 있는 고장입니다.' : '구동부 고장은 원격으로 풀리지 않습니다. 작업자가 빼내고 예비 AMR을 넣습니다.')
const line = (i) => props.state.lines?.find((l) => l.k === i.line)
const sec = (s) => (s >= 60 ? `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초` : `${Math.round(s)}초`)

async function load() {
  try {
    const { data } = await api.get('/incidents/', { params: { status: 'active' } })
    const gone = list.value.filter((i) => !data.some((d) => d.id === i.id))
    list.value = data
    error.value = ''
    for (const g of gone) {
      const { data: d } = await api.get(`/incidents/${g.id}/`)
      if (d.status !== 'RESOLVED') continue
      finished.value.push(d)
      setTimeout(() => { finished.value = finished.value.filter((x) => x.id !== d.id) }, 12000)
    }
  } catch (e) { error.value = errorText(e) }
}
async function loop() {
  await load()
  if (!closed) timer = setTimeout(loop, 1000)
}
async function act(i, kind) {
  sending.value = i.id
  try {
    await api.post(`/incidents/${i.id}/actions/`, { kind })
    await load()
  } catch (e) { error.value = errorText(e) } finally { sending.value = null }
}
onMounted(loop)
onUnmounted(() => { closed = true; clearTimeout(timer) })
</script>

<template>
  <div v-if="list.length || finished.length || error" class="incidents" aria-live="polite">
    <section v-for="i in list" :key="i.id" class="panel incident" :class="{ moving: !['down', 'retry', 'called'].includes(i.state) }">
      <div class="what">
        <div class="head">
          <b>라인 {{ i.line }} · {{ i.amr_id }} {{ i.title }}</b>
          <span class="badge" :class="i.level === 'FATAL' ? 'danger' : 'warn'" :title="`VDA 5050 등급 ${i.level}`">{{ i.level_label }}</span>
          <span class="badge neutral">{{ i.state_label }}</span>
        </div>
        <ul v-if="live(i)" class="facts">
          <li>{{ live(i).stopped ? '멈춘 지' : '고장 난 지' }} <b>{{ sec(live(i).sec) }}</b></li>
          <li :class="{ bad: live(i).blocked }">뒤에 막힌 AMR <b>{{ live(i).blocked }}대</b></li>
          <li :class="{ bad: live(i).shortage.sec < 60 }">
            {{ live(i).shortage.st }} {{ KIND[live(i).shortage.kind] }}
            <b>{{ live(i).shortage.units ? `${live(i).shortage.units}대분 · 약 ${sec(live(i).shortage.sec)} 뒤 바닥` : '바닥남' }}</b>
          </li>
        </ul>
        <p v-else class="sub">시뮬레이션이 꺼져 있어 실시간 값을 받지 못합니다.</p>
        <p v-if="line(i)?.worker?.out" class="sub">작업자가 통로에 있어 가까운 AMR이 서행합니다.</p>
        <ul v-if="i.actions.length" class="acts">
          <li v-for="a in i.actions" :key="a.id">
            <span class="badge" :class="{ FAILED: 'danger', SUCCEEDED: 'ok' }[a.status] || 'info'">{{ a.status_label }}</span>
            {{ a.kind_label }} <span class="sub">{{ a.requested_by }}{{ a.detail ? ` · ${a.detail}` : '' }}</span>
          </li>
        </ul>
      </div>
      <div v-if="i.state === 'down'" class="do">
        <p class="sub">{{ reason(i) }}</p>
        <div class="btn-row">
          <button type="button" class="btn" :class="advice(i) === 'retry' ? 'btn-primary' : 'btn-outline-secondary'" :disabled="!canAct(i)" @click="act(i, 'retry')">원격 재시도</button>
          <button type="button" class="btn" :class="advice(i) === 'dispatch' ? 'btn-primary' : 'btn-outline-secondary'" :disabled="!canAct(i)" @click="act(i, 'dispatch')">배차 제외 + 현장 출동</button>
        </div>
        <p v-if="!auth.can('production')" class="sub">조치는 생산 관리자만 할 수 있습니다.</p>
        <p v-else-if="live(i)" class="sub">조치하지 않으면 약 {{ sec(live(i).auto_sec) }} 뒤 현장에서 {{ i.level === 'FATAL' ? '발견해 작업자를 부릅니다' : '발견됩니다' }}.</p>
      </div>
    </section>
    <section v-for="i in finished" :key="'f' + i.id" class="panel incident good">
      <div class="what"><b>라인 {{ i.line }} · {{ i.amr_id }} 복구 완료</b>
        <span class="sub">{{ i.resolution }} · 멈춰 있던 시간 {{ sec(i.stop_sec || 0) }}</span></div>
      <RouterLink to="/incidents" class="sub">이력 보기 →</RouterLink>
    </section>
    <p v-if="error" class="error">{{ error }}</p>
  </div>
</template>

<style scoped>
.incidents { display: grid; gap: 10px; margin-bottom: 16px; }
.incident { display: flex; justify-content: space-between; gap: 20px; flex-wrap: wrap; border-left: 5px solid var(--danger); background: #fff6f6; }
.incident.moving { border-left-color: var(--warn); background: #fffaf0; }
.incident.good { border-left-color: var(--ok); background: #f3fbf8; align-items: center; padding-block: 12px; }
.incident.good .what { display: flex; gap: 12px; flex-wrap: wrap; align-items: baseline; }
.what { flex: 1 1 380px; min-width: 0; }
.head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 16px; }
ul { list-style: none; padding: 0; margin: 10px 0 0; }
.facts { display: flex; gap: 8px 22px; flex-wrap: wrap; font-size: 14px; color: var(--muted); }
.facts b { color: var(--ink); font-variant-numeric: tabular-nums; }
.facts .bad b { color: var(--danger); }
.acts { display: grid; gap: 5px; font-size: 14px; }
.do { flex: 0 1 auto; }
.do p { margin: 0 0 8px; }
.do .btn-row + p { margin: 8px 0 0; }
</style>
