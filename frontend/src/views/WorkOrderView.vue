<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import api, { errorText } from '../api'
import { partImage } from '../assets'
import DataBadge from '../components/DataBadge.vue'
import CurveChart from '../components/CurveChart.vue'
import RiskBadge from '../components/RiskBadge.vue'
import VideoList from '../components/VideoList.vue'
import { EVENT_LABEL, dt, hms, min } from '../fmt'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const wo = ref(null)
const error = ref('')
const note = ref({ category: auth.can('quality') ? 'action' : 'memo', content: '' })
const cmp = ref(null)        // 기준 곡선 비교 + DTW 유사 사례
const picked = ref(null)     // 차트에 겹쳐 볼 유사 사례

async function load() {
  try {
    wo.value = (await api.get(`/work-orders/${route.params.code}/`)).data
    cmp.value = null
    if (wo.value.fastening) {
      try { cmp.value = { available: true, ...(await api.get(`/work-orders/${wo.value.code}/similar-fastenings/`)).data } } catch (e) { cmp.value = { available: false, detail: errorText(e) } }
    }
    picked.value = null
  } catch (e) { error.value = errorText(e) }
}

async function addNote() {
  if (!note.value.content.trim()) return
  try {
    await api.post(`/work-orders/${wo.value.code}/notes/`, note.value)
    note.value.content = ''
    await load()
  } catch (e) { error.value = errorText(e) }
}

// 5초마다 상태·타임라인만 다시 읽는다. 체결 결과가 새로 생기거나 판정이 바뀐 때만 비교 자료까지 다시 읽어
// 보고 있던 차트 선택과 입력 중인 메모가 지워지지 않게 한다.
let timer
async function refresh() {
  const code = route.params.code
  try {
    const { data } = await api.get(`/work-orders/${code}/`)
    if (code !== route.params.code || !wo.value) return
    if (data.fastening?.judgement !== wo.value.fastening?.judgement) await load()
    else wo.value = data
  } catch { /* 다음 주기에 다시 시도 */ }
}

onMounted(() => { load(); timer = setInterval(refresh, 5000) })
onUnmounted(() => clearInterval(timer))
watch(() => route.params.code, load)
</script>

<template>
  <div class="page" v-if="wo">
    <div class="page-head">
      <div>
        <div class="sub">작업지시</div>
        <h1>{{ wo.code }} · {{ wo.vehicle_no }} <span class="badge" :class="wo.status === 'HOLD' || wo.status === 'REVIEW' ? 'danger' : 'info'">{{ wo.status_label }}</span> <DataBadge kind="demo" /></h1>
        <div class="sub">{{ wo.car_type }}차종 · 투입 순서 {{ wo.sequence }} · 라인 도착 예정 {{ dt(wo.planned_at) }}</div>
      </div>
    </div>
    <p v-if="wo.hold_reason" class="notice" style="background:var(--danger-bg);color:var(--danger)">체결 대기 사유: {{ wo.hold_reason }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid grid-2" style="margin-top:12px">
      <div class="grid">
        <section class="panel">
          <h2>공급 작업</h2>
          <table class="table table-hover align-middle mb-0">
            <thead><tr><th>요청</th><th>부품</th><th>로트</th><th class="num">납기 여유</th><th>상태</th></tr></thead>
            <tbody>
              <tr v-for="t in wo.supply_tasks" :key="t.id">
                <td><RouterLink :to="`/supply/${t.id}`" class="mono">{{ t.code }}</RouterLink> <RiskBadge :risk="t.risk" /></td>
                <td class="text-nowrap"><img v-if="partImage(t.part_no)" :src="partImage(t.part_no)" alt="" class="part-mini" /> {{ t.part_name }}</td>
                <td><RouterLink v-if="t.lot_no" :to="`/trace?q=${t.lot_no}`">{{ t.lot_no }}</RouterLink></td>
                <td class="num">{{ min(t.slack_sec) }}</td>
                <td>{{ t.status_label }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="panel" v-if="wo.fastening">
          <h2>체결 결과 <DataBadge v-if="cmp?.screw_run_id" kind="real" note="PyScrew 파형" /></h2>
          <table class="table table-hover align-middle mb-0"><tbody>
            <tr v-if="wo.fastening.quality_ai"><th>ML 불량 위험 점수</th><td>{{ wo.fastening.quality_ai.score.toFixed(3) }} / 기준 {{ wo.fastening.quality_ai.threshold.toFixed(3) }} · {{ wo.fastening.quality_ai.flagged ? '재검토 필요' : '정상 범위' }}</td></tr>
            <tr v-else><th>판정 출처</th><td>ML 미적용 시연 기록</td></tr>
            <tr><th>판정</th><td><span class="badge" :class="wo.fastening.judgement === 'OK' ? 'ok' : 'warn'">{{ wo.fastening.judgement_label }}</span></td></tr>
            <tr><th>최종 토크 / 각도</th><td>{{ wo.fastening.final_torque }} Nm / {{ wo.fastening.final_angle }}°</td></tr>
            <tr><th>기준 곡선 최대 편차</th><td>{{ wo.fastening.max_deviation }}</td></tr>
            <tr><th>로트</th><td>{{ wo.fastening.lot_no }}</td></tr>
          </tbody></table>
          <p v-if="cmp?.screw_run_id" class="sub" style="margin-top:8px">파형은 PyScrew 실측 <RouterLink :to="`/screw-runs/${cmp.screw_run_id}`">체결 기록 #{{ cmp.screw_run_id }}</RouterLink>이고, 이 차량과의 연결은 시연용입니다.</p>
          <template v-if="cmp?.available">
            <h3 style="margin-top:16px">기준 곡선 비교</h3>
            <CurveChart :curve="cmp.curve" :reference="cmp.reference_curve" :compare="picked?.curve" :worst-pct="cmp.worst_position_pct" />
            <p class="sub">최대 편차 {{ cmp.max_deviation }} Nm (회전 {{ cmp.worst_position_pct }}% 지점) · 기존 비교 기준 {{ cmp.review_threshold }} Nm</p>
            <template v-if="wo.fastening.judgement !== 'OK'">
              <h3 style="margin-top:12px">DTW 유사 과거 불량 사례</h3>
              <table class="table table-hover align-middle mb-0">
                <thead><tr><th>불량 유형</th><th class="num">DTW 거리</th><th>체결기 판정</th><th></th></tr></thead>
                <tbody>
                  <tr v-for="(s, i) in cmp.similar" :key="i">
                    <td><RouterLink :to="`/screw-runs/${s.id}`">{{ s.class_label }}</RouterLink></td>
                    <td class="num">{{ s.dtw }}</td>
                    <td><span class="badge" :class="s.controller === 'NOK' ? 'danger' : 'neutral'">{{ s.controller }}</span></td>
                    <td><button class="btn btn-sm btn-outline-secondary" @click="picked = picked === s ? null : s">{{ picked === s ? '숨기기' : '겹쳐 보기' }}</button></td>
                  </tr>
                </tbody>
              </table>
              <p class="sub">과거 사례: {{ cmp.source }}<span v-if="cmp.screw_run_id"> · 이 체결 원본: <RouterLink :to="`/screw-runs/${cmp.screw_run_id}`">체결 기록 #{{ cmp.screw_run_id }}</RouterLink></span></p>
              <h3 style="margin-top:16px">비슷한 차량의 당시 조치</h3>
              <ul v-if="cmp.past_actions.length" class="notes cases">
                <li v-for="c in cmp.past_actions" :key="c.work_order">
                  <div>
                    <RouterLink :to="`/work-orders/${c.work_order}`"><b>{{ c.vehicle_no }}</b> <span class="mono">{{ c.work_order }}</span></RouterLink>
                    <span class="badge neutral">{{ c.judgement_label }}</span>
                    <span class="sub"> {{ c.defect_label ? `${c.defect_label} · ` : '' }}DTW 거리 {{ c.dtw }}</span>
                  </div>
                  <div v-for="(n, i) in c.notes" :key="i" class="case-note"><b>{{ n.category_label }}</b> {{ n.content }} <span class="sub">{{ n.author }} · {{ dt(n.created_at) }}</span></div>
                </li>
              </ul>
              <p v-else class="sub">비슷한 차량에 남은 조치 기록이 아직 없습니다. 아래에 조치를 남기면 다음 재검토 때 여기에 추천됩니다.</p>
              <VideoList v-if="cmp.similar.length" class="mt-3" :defect-class="cmp.similar[0].class" title="유사 불량 관련 작업 표준·교육 영상" />
            </template>
          </template>
          <p v-else-if="cmp" class="sub">{{ cmp.detail }}</p>
        </section>

        <section class="panel">
          <h2>조치 · 재검토 기록</h2>
          <div class="btn-row">
            <select class="form-select" v-model="note.category" style="width:130px">
              <option value="action" :disabled="!auth.can('quality')">조치</option><option value="review" :disabled="!auth.can('quality')">재검토 사유</option><option value="memo">메모</option>
            </select>
            <input class="form-control" v-model="note.content" placeholder="내용을 입력하세요" style="flex:1" @keyup.enter="addNote" />
            <button class="btn btn-primary" @click="addNote">기록</button>
          </div>
          <p v-if="!auth.can('quality')" class="sub" style="margin-top:8px">조치와 재검토 사유는 품질 담당자만 남길 수 있습니다. 메모는 누구나 남길 수 있습니다.</p>
          <ul class="notes">
            <li v-for="n in wo.notes" :key="n.id"><span class="badge neutral">{{ n.category_label }}</span> {{ n.content }}<div class="sub">{{ n.author }} · {{ dt(n.created_at) }}</div></li>
          </ul>
          <p v-if="!wo.notes.length" class="empty">기록이 없습니다.</p>
        </section>
      </div>

      <section class="panel">
        <h2>이벤트 타임라인</h2>
        <ul class="timeline">
          <li v-for="e in wo.events" :key="e.id">
            <div><b>{{ EVENT_LABEL[e.event_type] || e.event_type }}</b> <span class="badge neutral">{{ e.source }}</span></div>
            <div class="t">{{ hms(e.occurred_at) }}<span v-if="e.supply_task"> · {{ e.supply_task }}</span><span v-if="e.amr_id"> · {{ e.amr_id }}</span></div>
            <div v-if="e.payload?.hold_reason" class="t" style="color:var(--danger)">{{ e.payload.hold_reason }}</div>
          </li>
        </ul>
      </section>
    </div>
  </div>
</template>

<style scoped>
.notes { list-style: none; padding: 0; margin: 12px 0 0; }
.case-note { margin-top: 4px; }
.notes li { padding: 10px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
</style>
