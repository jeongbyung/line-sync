<script setup>
// PyScrew 실측 체결 기록 (NF1303 실데이터 5,000건) — 불량 유형별 재검토 기준 성능과 목록
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import Pager from '../components/Pager.vue'

const route = useRoute()
const router = useRouter()
const classes = ref(null)
const list = ref(null)
const filter = ref({ defect_class: route.query.defect_class || '', condition: '', flagged: '' })
const error = ref('')

async function loadList(page = 1) {
  try {
    const params = { page }
    for (const [k, v] of Object.entries(filter.value)) if (v !== '') params[k] = v
    list.value = (await api.get('/screw-runs/', { params })).data
  } catch (e) { error.value = errorText(e) }
}
function pick(cls) { filter.value.defect_class = cls; loadList() }

onMounted(async () => {
  try { classes.value = (await api.get('/defect-classes/')).data } catch (e) { error.value = errorText(e) }
  loadList()
})
const pct = (v) => (v == null ? '-' : `${(v * 100).toFixed(1)}%`)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>체결 이력 <DataBadge kind="real" note="PyScrew" /></h1>
        <div class="sub">PyScrew s04 — 조립 조건 25종 × 정상/불량, 체결 5,000건 (West & Deuse, Zenodo, CC BY 4.0)</div>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <section class="panel mb-3" v-if="classes?.ml_metrics">
      <h2>머신러닝 검출 성능 · 독립 테스트 1,000건</h2>
      <p class="sub">부품 ID 단위 학습 3,000건 / 검증 1,000건 / 테스트 1,000건 · HistGradientBoosting</p>
      <table class="table mb-2"><thead><tr><th>지표</th><th>기존 최대 편차</th><th>ML 판정</th></tr></thead><tbody>
        <tr><th>불량 검출률</th><td>{{ pct(classes.ml_metrics.test_legacy.recall) }}</td><td><b>{{ pct(classes.ml_metrics.test_ml.recall) }}</b></td></tr>
        <tr><th>정상 오경보율</th><td>{{ (classes.ml_metrics.test_legacy.fpr * 100).toFixed(1) }}%</td><td><b>{{ (classes.ml_metrics.test_ml.fpr * 100).toFixed(1) }}%</b></td></tr>
        <tr><th>F1 Score</th><td>{{ classes.ml_metrics.test_legacy.f1.toFixed(3) }}</td><td><b>{{ classes.ml_metrics.test_ml.f1.toFixed(3) }}</b></td></tr>
      </tbody></table>
      <p class="sub mb-0">기존 기준 곡선은 분할 전에 만들어진 운영 기준입니다. 동일 테스트에서 비교했으며 별도 학습 데이터만 사용한 기준선도 저장했습니다. 실험실 데이터 성능으로 실제 양산 성능을 보장하지 않습니다.</p>
    </section>
    <p v-if="classes && !classes.model_available" class="notice">ML 모델 미설치: 재검토 목록은 기존 기준으로 대체됩니다.</p>
    <div class="grid screw-grid">
      <section class="panel" v-if="classes">
        <h2>불량 유형별 검출 비교 <span class="sub">독립 테스트의 불량 건 기준</span></h2>
        <table class="table table-hover align-middle mb-0">
          <thead><tr><th>불량 유형</th><th class="num">ML 재검토</th><th class="num">기존 편차</th><th class="num">표본</th><th class="num">체결기 NOK</th></tr></thead>
          <tbody>
            <tr v-for="c in classes.classes.filter((x) => x.defect_class !== '001_control-group')" :key="c.defect_class" class="clickable" @click="pick(c.defect_class)">
              <td>{{ c.class_label }}<div class="sub mono">{{ c.defect_class }}</div></td>
              <td class="num"><b>{{ pct(c.review_rate) }}</b></td><td class="num">{{ pct(c.legacy_rate) }}</td><td class="num">{{ c.test_faulty ?? '-' }}</td>
              <td class="num">{{ pct(c.controller_nok_rate) }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="panel">
        <div class="page-head" style="margin-bottom:10px">
          <h2 class="m-0">체결 기록</h2>
          <div class="btn-row">
            <select class="form-select" v-model="filter.condition" style="width:120px" @change="loadList()">
              <option value="">정상+불량</option><option value="normal">정상</option><option value="faulty">불량</option>
            </select>
            <select class="form-select" v-model="filter.flagged" style="width:130px" @change="loadList()">
              <option value="">전체</option><option value="true">재검토 대상</option>
            </select>
            <button v-if="filter.defect_class" class="btn btn-sm btn-outline-secondary" @click="pick('')">유형 해제</button>
          </div>
        </div>
        <p v-if="filter.defect_class" class="sub">유형: {{ filter.defect_class }}</p>
        <table v-if="list" class="table table-hover align-middle mb-0">
          <thead><tr><th>유형</th><th>조건</th><th>체결기</th><th class="num">최종 토크</th><th class="num">최대 편차</th><th>ML 판정</th></tr></thead>
          <tbody>
            <tr v-for="r in list.results" :key="r.id" class="clickable" @click="router.push(`/screw-runs/${r.id}`)">
              <td>{{ r.class_label }}</td>
              <td><span class="badge" :class="r.condition === 'faulty' ? 'warn' : 'neutral'">{{ r.condition === 'faulty' ? '불량' : '정상' }}</span></td>
              <td><span class="badge" :class="r.controller_result === 'NOK' ? 'danger' : 'neutral'">{{ r.controller_result }}</span></td>
              <td class="num">{{ r.final_torque }}</td>
              <td class="num" :style="{ color: r.max_deviation > (classes?.review_threshold || 99) ? 'var(--danger)' : '' }">{{ r.max_deviation }}</td><td><span v-if="r.quality_ai" class="badge" :class="r.quality_ai.flagged ? 'warn' : 'ok'">{{ r.quality_ai.flagged ? '재검토' : '정상 범위' }}</span><span v-else>-</span></td>
            </tr>
          </tbody>
        </table>
        <Pager v-if="list" :page="list.page" :pages="list.pages" :count="list.count" @go="loadList" />
      </section>
    </div>
  </div>
</template>
