<script setup>
// 체결 기록 상세 — 현재 체결과 비슷한 과거 불량(DTW)과 영상 추천 = '현재 페이지 연관 추천'(F1301)
import { onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import CurveChart from '../components/CurveChart.vue'
import VideoList from '../components/VideoList.vue'

const route = useRoute()
const run = ref(null)
const picked = ref(null)
const error = ref('')
const message = ref('')

async function load() {
  run.value = null
  picked.value = null
  try { run.value = (await api.get(`/screw-runs/${route.params.id}/`)).data } catch (e) { error.value = errorText(e) }
}
async function addInterest() {
  try {
    await api.post('/me/interests/', { kind: 'defect', value: run.value.defect_class })
    message.value = `'${run.value.class_label}'을(를) 관심 불량 유형에 추가했어요. 교대 현황 추천에 반영돼요.`
  } catch (e) { error.value = errorText(e) }
}
onMounted(load)
watch(() => route.params.id, load)
</script>

<template>
  <div class="page" v-if="run">
    <div class="page-head">
      <div>
        <div class="sub"><RouterLink to="/screw-runs">체결 이력</RouterLink> / #{{ run.id }}</div>
        <h1>{{ run.class_label }} <span class="badge" :class="run.condition === 'faulty' ? 'warn' : 'neutral'">{{ run.condition === 'faulty' ? '불량 조건' : '정상 조건' }}</span> <DataBadge kind="real" note="PyScrew" /></h1>
        <div class="sub mono">{{ run.run_id }}</div>
      </div>
      <button class="btn btn-outline-secondary" @click="addInterest">관심 불량 유형으로 등록</button>
    </div>
    <p v-if="message" class="notice">{{ message }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid grid-2">
      <section class="panel">
        <h2>기준 곡선 비교</h2>
        <CurveChart :curve="run.compare.curve" :reference="run.compare.reference_curve" :compare="picked?.curve" :worst-pct="run.compare.worst_position_pct" />
        <table class="table align-middle mt-2 mb-0"><tbody>
          <tr v-if="run.quality_ai"><th>ML 재검토 판정</th><td><span class="badge" :class="run.quality_ai.flagged ? 'warn' : 'ok'">{{ run.quality_ai.flagged ? '재검토 필요' : '정상 범위' }}</span> 위험 점수 {{ run.quality_ai.score.toFixed(3) }} / 기준 {{ run.quality_ai.threshold.toFixed(3) }}</td></tr>
          <tr><th>체결기 판정</th><td><span class="badge" :class="run.controller_result === 'NOK' ? 'danger' : 'neutral'">{{ run.controller_result }}</span></td></tr>
          <tr><th>최종 체결 토크 / 총 회전각</th><td>{{ run.final_torque }} Nm / {{ run.total_angle }}°</td></tr>
          <tr><th>기준 곡선 최대 편차</th><td :style="{ color: run.max_deviation > run.compare.review_threshold ? 'var(--danger)' : '' }">{{ run.max_deviation }} Nm (기존 비교 기준 {{ run.compare.review_threshold }})</td></tr>
        </tbody></table>
      </section>
      <section class="panel">
        <h2>이 체결과 비슷한 과거 불량 <span class="sub">DTW 거리 순</span></h2>
        <table class="table table-hover align-middle mb-0">
          <thead><tr><th>불량 유형</th><th class="num">DTW</th><th>체결기</th><th></th></tr></thead>
          <tbody>
            <tr v-for="s in run.compare.similar" :key="s.id">
              <td><RouterLink :to="`/screw-runs/${s.id}`">{{ s.class_label }}</RouterLink></td>
              <td class="num">{{ s.dtw }}</td>
              <td><span class="badge" :class="s.controller === 'NOK' ? 'danger' : 'neutral'">{{ s.controller }}</span></td>
              <td><button class="btn btn-sm btn-outline-secondary" @click="picked = picked === s ? null : s">{{ picked === s ? '숨기기' : '겹쳐 보기' }}</button></td>
            </tr>
          </tbody>
        </table>
        <p class="sub mt-2">유클리드 거리로 후보 40건을 고른 뒤 DTW(창 10)로 다시 순위를 매겨요.</p>
      </section>
    </div>
    <section class="panel mt-3">
      <VideoList :defect-class="run.defect_class" />
    </section>
  </div>
</template>
