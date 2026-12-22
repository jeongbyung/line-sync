<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import AiReport from '../components/AiReport.vue'

const router = useRouter()
const form = ref({ shift: new Date().getHours() < 17 ? 'DAY' : 'NIGHT', title: '', memo: '' })
const result = ref(null)      // { before, after, meta, context }
const view = ref('after')     // 'before' | 'after' : AI 사용 전/후 비교 토글
const loading = ref(false)
const error = ref('')

async function generate() {
  loading.value = true
  error.value = ''
  try {
    result.value = (await api.post('/ai-reports/', { memo: form.value.memo })).data
    view.value = 'after'
  } catch (e) { error.value = errorText(e) } finally { loading.value = false }
}

async function save() {
  error.value = ''
  if (!form.value.title.trim()) { error.value = '제목을 입력하세요.'; return }
  try {
    const { data } = await api.post('/handovers/', {
      ...form.value,
      ai_report: result.value?.after || null,
      ai_meta: result.value?.meta || {},
    })
    router.push(`/handovers/${data.id}`)
  } catch (e) { error.value = errorText(e) }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div><div class="sub"><RouterLink to="/handovers">교대 인계</RouterLink> / 새 인계서</div><h1>교대 인계서 쓰기</h1></div>
    </div>

    <div class="grid grid-2">
      <section class="panel">
        <label>교대</label>
        <select class="form-select" v-model="form.shift"><option value="DAY">주간 → 야간</option><option value="NIGHT">야간 → 주간</option></select>
        <label>제목</label>
        <input class="form-control" v-model="form.title" placeholder="예: 12/20 주간 → 야간 인계" />
        <label>작성자 메모 (AI 리포트에도 반영)</label>
        <textarea class="form-control" v-model="form.memo" placeholder="DB에 없는 현장 상황을 적으세요. 예: AMR-2 배터리 잔량 낮음"></textarea>
        <div class="btn-row" style="margin-top:14px">
          <button class="btn btn-outline-secondary" :disabled="loading" @click="generate">{{ loading ? 'AI가 정리하는 중…' : 'AI 인계 리포트 만들기' }}</button>
          <button class="btn btn-primary" @click="save">인계서 저장</button>
        </div>
        <p v-if="error" class="error">{{ error }}</p>
        <p class="sub" style="margin-top:14px">AI는 DB에 있는 공급 위험·재검토·대기·AMR 고장만 정리합니다. 입력에 없는 작업지시·로트를 쓴 항목은 서버에서 지웁니다.</p>
      </section>

      <section class="panel">
        <div class="page-head" style="margin-bottom:10px">
          <h2 style="margin:0">인계 리포트</h2>
          <div class="tabs" v-if="result">
            <button :class="{ on: view === 'before' }" @click="view = 'before'">AI 사용 전</button>
            <button :class="{ on: view === 'after' }" @click="view = 'after'">AI 사용 후</button>
          </div>
        </div>
        <p v-if="!result" class="empty">'AI 인계 리포트 만들기'를 누르면 여기에 나옵니다.</p>
        <template v-else>
          <pre v-if="view === 'before'" class="raw">{{ result.before }}</pre>
          <AiReport v-else :report="result.after" />
          <p class="sub" style="margin-top:12px">
            {{ result.meta.source === 'gms' ? `GMS ${result.meta.model}` : '규칙 기반 대체' }} · 프롬프트 {{ result.meta.prompt_version }}
            · {{ result.meta.latency_sec }}초<span v-if="result.meta.dropped_items"> · 근거 없는 항목 {{ result.meta.dropped_items }}개 제거</span>
            <span v-if="result.meta.error"> · {{ result.meta.error }}</span>
          </p>
        </template>
      </section>
    </div>
  </div>
</template>
