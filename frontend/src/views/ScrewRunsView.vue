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
const pct = (v) => (v == null ? '-' : `${Math.round(v * 100)}%`)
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

    <div class="grid grid-2">
      <section class="panel" v-if="classes">
        <h2>불량 유형별 검출 비교 <span class="sub">재검토 기준 최대 편차 &gt; {{ classes.review_threshold }} Nm</span></h2>
        <table class="table table-hover align-middle mb-0">
          <thead><tr><th>불량 유형</th><th class="num">곡선 재검토</th><th class="num">체결기 NOK</th></tr></thead>
          <tbody>
            <tr v-for="c in classes.classes.filter((x) => x.defect_class !== '001_control-group')" :key="c.defect_class" class="clickable" @click="pick(c.defect_class)">
              <td>{{ c.class_label }}<div class="sub mono">{{ c.defect_class }}</div></td>
              <td class="num"><b>{{ pct(c.review_rate) }}</b></td>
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
          <thead><tr><th>유형</th><th>조건</th><th>체결기</th><th class="num">최종 토크</th><th class="num">최대 편차</th></tr></thead>
          <tbody>
            <tr v-for="r in list.results" :key="r.id" class="clickable" @click="router.push(`/screw-runs/${r.id}`)">
              <td>{{ r.class_label }}</td>
              <td><span class="badge" :class="r.condition === 'faulty' ? 'warn' : 'neutral'">{{ r.condition === 'faulty' ? '불량' : '정상' }}</span></td>
              <td><span class="badge" :class="r.controller_result === 'NOK' ? 'danger' : 'neutral'">{{ r.controller_result }}</span></td>
              <td class="num">{{ r.final_torque }}</td>
              <td class="num" :style="{ color: r.max_deviation > (classes?.review_threshold || 99) ? 'var(--danger)' : '' }">{{ r.max_deviation }}</td>
            </tr>
          </tbody>
        </table>
        <Pager v-if="list" :page="list.page" :pages="list.pages" :count="list.count" @go="loadList" />
      </section>
    </div>
  </div>
</template>
