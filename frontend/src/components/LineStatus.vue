<script setup>
import { computed } from 'vue'
import DataBadge from './DataBadge.vue'

// 교대 현황의 3라인 실시간 요약. Isaac Sim 화면과 같은 시뮬레이션 상태를 그대로 보여 준다.
const props = defineProps({ state: { type: Object, required: true }, active: Boolean })
const NAME = { ST00: '패널', ST10: '모듈', ST20: '스피커', ST30: '검사', ST40: '트림', ST50: '적재' }
const STATE = { busy: '작업 중', wait_part: '부품 대기', verdict: '판정 대기', blocked: '막힘' }
const fleet = computed(() => {
  const n = (t) => props.state.robots.filter((r) => r.type === t).length
  return `지그 AGV ${n('agv')}대 · 공급 AMR ${n('amr')}대 · 지게차 ${n('fork')}대`
})
</script>

<template>
  <section class="panel line-status">
    <div class="head">
      <div>
        <h2>라인 현황 <DataBadge kind="sim" /></h2>
        <p class="sub">{{ active ? fleet : '시뮬레이션이 켜지면 라인별 공정 상태가 여기에 나옵니다.' }}</p>
      </div>
      <span class="badge" :class="active ? 'ok' : 'neutral'">{{ active ? '시뮬레이션 연결됨' : '시뮬레이션 꺼짐' }}</span>
    </div>
    <RouterLink v-for="l in active ? state.lines : []" :key="l.k" to="/map" class="line">
      <b class="name">라인 {{ l.k }}</b>
      <ol>
        <li v-for="s in l.stations" :key="s.id" :class="[s.state, { web: s.ext }]" :title="`${s.id} ${NAME[s.id]} · ${STATE[s.state] || '비어 있음'}`">
          <span>{{ s.id }} {{ NAME[s.id] }}</span><strong>{{ s.vehicle || '-' }}</strong>
        </li>
      </ol>
      <span class="out"><b>{{ l.finished }}</b>대 완성<small :class="{ ng: l.ng_total }">불량 {{ l.ng_total }}대 · 출하 {{ l.shipped }}대</small></span>
    </RouterLink>
    <p v-if="active" class="key"><i class="busy"></i>작업 중<i class="wait_part"></i>부품 대기<i class="verdict"></i>판정 대기<i class="blocked"></i>막힘<span>파란 테두리는 웹 주문 차량, S로 시작하면 시뮬레이션 자체 차량</span></p>
  </section>
</template>

<style scoped>
.line-status { margin-top: 16px; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.head h2 { margin: 0 0 2px; }
.head p { margin: 0; }
.line { display: grid; grid-template-columns: 58px minmax(0, 1fr) 132px; gap: 14px; align-items: center; padding: 10px 0; border-top: 1px solid var(--line); color: var(--ink); text-decoration: none; }
.line:first-of-type { margin-top: 12px; }
.line:hover .name { color: var(--primary); }
ol { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 6px; }
li { border: 1px solid #d5dde6; border-radius: 8px; padding: 5px 9px; background: #f4f6f9; min-width: 0; }
li span { display: block; font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
li strong { font-size: 14px; font-variant-numeric: tabular-nums; }
li.busy, i.busy { background: #e5f5ec; border-color: #8fcfae; }
li.wait_part, i.wait_part { background: #fff4d6; border-color: #e0b75c; }
li.verdict, i.verdict { background: #e6efff; border-color: #8db4f5; }
li.blocked, i.blocked { background: #fdecea; border-color: #e2a19b; }
li.web { box-shadow: 0 0 0 2px var(--accent); }
.out { text-align: right; font-size: 13px; }
.out b { font-size: 20px; font-variant-numeric: tabular-nums; }
.out small { display: block; color: var(--muted); }
.out small.ng { color: var(--danger); }
.key { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin: 8px 0 0; font-size: 12px; color: var(--muted); }
.key i { width: 12px; height: 12px; border-width: 1px; border-style: solid; border-radius: 3px; margin-left: 8px; }
.key i:first-child { margin-left: 0; }
.key span { margin-left: auto; }
@media (max-width: 900px) {
  .line { grid-template-columns: 1fr auto; }
  ol { grid-column: 1 / -1; grid-row: 2; grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
</style>
