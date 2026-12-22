<script setup>
// AI 인계 리포트 표시. ref(근거 ID)는 링크로 바꿔서 원본 데이터로 바로 이동할 수 있게 한다.
const props = defineProps({ report: Object })

const SECTIONS = [
  { key: 'supply_risks', title: '공급 지연 위험' },
  { key: 'fastening_reviews', title: '체결 재검토' },
  { key: 'holds', title: '체결 대기' },
  { key: 'equipment_incidents', title: 'AMR 고장' },
]

function link(ref) {
  if (ref.startsWith('ST-')) return `/supply/${ref.slice(3)}`
  if (ref.startsWith('IN-') || ref.startsWith('AMR')) return '/incidents'
  if (ref.startsWith('WO-')) return `/work-orders/${ref}`
  return `/trace?q=${ref}`
}
</script>

<template>
  <div class="ai">
    <p class="summary">{{ props.report.summary }}</p>
    <div v-for="s in SECTIONS" :key="s.key">
      <template v-if="props.report[s.key]?.length">
        <h3>{{ s.title }}</h3>
        <ul>
          <li v-for="(it, i) in props.report[s.key]" :key="i">
            <div>{{ it.issue }}</div>
            <div class="action">→ {{ it.action }}</div>
            <div class="refs"><RouterLink v-for="r in it.ref" :key="r" :to="link(r)" class="badge info">{{ r }}</RouterLink></div>
          </li>
        </ul>
      </template>
    </div>
    <template v-if="props.report.next_shift_checklist?.length">
      <h3>다음 교대 확인 사항</h3>
      <ul class="check"><li v-for="c in props.report.next_shift_checklist" :key="c">☐ {{ c }}</li></ul>
    </template>
  </div>
</template>

<style scoped>
.summary { background: #f1f6ff; border-left: 3px solid var(--accent); padding: 10px 14px; border-radius: 6px; margin: 0 0 14px; }
h3 { margin-top: 14px; }
ul { list-style: none; padding: 0; margin: 0; }
li { padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.action { color: var(--ok); font-weight: 600; margin-top: 2px; }
.refs { display: flex; gap: 4px; margin-top: 4px; flex-wrap: wrap; }
.refs a:hover { text-decoration: none; filter: brightness(.95); }
.check li { border: none; padding: 3px 0; }
</style>
