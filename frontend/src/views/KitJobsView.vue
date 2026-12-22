<script setup>
// MoRoOp 실측 공급 이력 (NF1303 실데이터 1,038건) — 리드타임 예측 모델의 근거를 보여주는 화면
import { onMounted, ref } from 'vue'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import Pager from '../components/Pager.vue'
import { dt, min } from '../fmt'

const summary = ref(null)
const list = ref(null)
const filter = ref({ shift: '', late: '', min_queue: '' })
const error = ref('')

async function loadList(page = 1) {
  try {
    const params = { page }
    for (const [k, v] of Object.entries(filter.value)) if (v !== '') params[k] = v
    list.value = (await api.get('/kit-jobs/', { params })).data
  } catch (e) { error.value = errorText(e) }
}

onMounted(async () => {
  try { summary.value = (await api.get('/kit-jobs/summary/')).data } catch (e) { error.value = errorText(e) }
  loadList()
})
const pct = (v) => (v == null ? '-' : `${(v * 100).toFixed(1)}%`)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>공급 이력 <DataBadge kind="real" note="MoRoOp" /></h1>
        <div class="sub">MoRoOp v1.1.0 — KTH IPU Lab AMR 실측 키트 공급 job (CC BY 4.0). 리드타임 예측 모델의 학습 데이터예요.</div>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <div v-if="summary" class="grid grid-2">
      <section class="panel">
        <h2>요청 시점 대기열과 납기 지연</h2>
        <div v-for="q in summary.by_queue" :key="q.queue" class="bar-row">
          <span>대기열 {{ q.queue }}건</span>
          <div class="bar" :class="{ danger: q.late_rate >= 0.5 }"><i :style="{ width: (q.late_rate || 0) * 100 + '%' }"></i></div>
          <span class="num">{{ pct(q.late_rate) }}</span>
        </div>
        <p class="sub mt-2">앞에 쌓인 작업이 있으면 지연이 급격히 늘어요. 그래서 예측 모델은 '요청 → 도착 리드타임'을 대기열로 예측해요.</p>
      </section>
      <section class="panel" v-if="summary.metrics">
        <h2>리드타임 예측 모델 검증 <span class="sub">{{ summary.metrics.validation }}</span></h2>
        <table class="table align-middle mb-0">
          <thead><tr><th>지표</th><th class="num">기준선(중앙값)</th><th class="num">학습 모델</th></tr></thead>
          <tbody>
            <tr><td>리드타임 MAE</td><td class="num">{{ summary.metrics.mae_baseline_sec }}초</td><td class="num"><b>{{ summary.metrics.mae_model_sec }}초</b> (−{{ summary.metrics.mae_improvement_pct }}%)</td></tr>
            <tr><td>납기 지연 재현율</td><td class="num">{{ pct(summary.metrics.late_recall_baseline) }}</td><td class="num"><b>{{ pct(summary.metrics.late_recall_model) }}</b></td></tr>
            <tr><td>납기 지연 F1</td><td class="num">{{ summary.metrics.late_f1_baseline }}</td><td class="num"><b>{{ summary.metrics.late_f1_model }}</b></td></tr>
          </tbody>
        </table>
        <p class="sub mt-2">학습 {{ summary.metrics.rows_used }}건 · 특징 {{ summary.metrics.features.join(', ') }} · 웹 적용 {{ summary.model_loaded ? '중' : '안 됨(대체값)' }}</p>
      </section>
    </div>

    <section class="panel mt-3">
      <div class="page-head" style="margin-bottom:10px">
        <h2 class="m-0">job 목록</h2>
        <div class="btn-row">
          <select class="form-select" v-model="filter.shift" style="width:200px" @change="loadList()">
            <option value="">전체 교대</option>
            <option v-for="s in summary?.by_shift || []" :key="s.shift" :value="s.shift">{{ s.shift }} ({{ s.jobs }})</option>
          </select>
          <select class="form-select" v-model="filter.late" style="width:140px" @change="loadList()">
            <option value="">지연 전체</option><option value="true">지연만</option><option value="false">정시만</option>
          </select>
          <select class="form-select" v-model="filter.min_queue" style="width:150px" @change="loadList()">
            <option value="">대기열 전체</option><option value="1">대기열 1건 이상</option><option value="2">대기열 2건 이상</option>
          </select>
        </div>
      </div>
      <table v-if="list" class="table table-hover align-middle mb-0">
        <thead><tr><th>교대</th><th>키트</th><th>요청</th><th class="num">대기열</th><th class="num">리드타임</th><th class="num">실행 시간</th><th>납기</th></tr></thead>
        <tbody>
          <tr v-for="j in list.results" :key="j.id">
            <td class="mono">{{ j.shift }}</td>
            <td>{{ j.kit_id }} <span class="sub">구성품 {{ j.payload_qty }}</span></td>
            <td>{{ dt(j.released_at) }}</td>
            <td class="num">{{ j.queue_len }}</td>
            <td class="num">{{ min(j.lead_sec) }}</td>
            <td class="num">{{ min(j.duration_sec) }}</td>
            <td><span class="badge" :class="j.late ? 'danger' : 'ok'">{{ j.late ? '지연' : '정시' }}</span></td>
          </tr>
        </tbody>
      </table>
      <Pager v-if="list" :page="list.page" :pages="list.pages" :count="list.count" @go="loadList" />
    </section>
  </div>
</template>
