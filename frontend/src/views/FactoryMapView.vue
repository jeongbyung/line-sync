<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import api, { errorText } from '../api'
import DataBadge from '../components/DataBadge.vue'
import IncidentPanel from '../components/IncidentPanel.vue'
import LineMap from '../components/LineMap.vue'
import IsaacStream from '../components/IsaacStream.vue'

// 두 화면을 전환한다: Isaac Sim 실시간 영상(IsaacStream)과, 관제가 보내는 상태로 그리는 2D 지도.
// 2D 지도는 관제(시뮬레이션)가 보내는 레이아웃과 실시간 상태를 그린다. 좌표는 미터, 위쪽이 +y.
const layout = ref(null)
const state = ref({ online: false, robots: [], cells: [] })
const error = ref('')
const selected = ref(null)
const view = ref(useRoute().query.view === 'map' ? 'map' : 'stream')
const log = ref([])
let timer

const PHASE = {
  IDLE: 'idle', TO_PARK: 'idle',
  TO_PICKUP: 'pickup', LOADING: 'pickup',
  TO_DROPOFF: 'carry', DOCKED: 'carry', UNLOADING: 'carry',
  TO_CHARGE: 'charge', CHARGING: 'charge',
}
const GROUP = {
  idle: { label: '대기', color: '#8a94a3' },
  pickup: { label: '픽업 이동', color: '#1f6feb' },
  carry: { label: '운반 중', color: '#eb6834' },
  charge: { label: '충전', color: '#1baf7a' },
  broken: { label: '고장', color: '#c93a2f' },
}
const CELL_STATE = { busy: ['조립 중', 'ok'], starved: ['부품 대기', 'warn'], blocked: ['출구 막힘', 'danger'] }
const KIND_LABEL = { blank: '빈 도어', module: '도어 모듈', screws: '나사 상자', finished: '완성 도어', return: '빈 상자 회수', kit: '키트', hold: '보류 도어' }
const SCREW_LOW = 5            // 이 대수 이하로 남으면 '부족'

// 시뮬레이션이 꺼져 아직 어느 공장인지 모를 때도 지금 공장(3라인) 화면으로 본다
const isLine3 = computed(() => (layout.value?.kind || state.value.kind) === 'line3' || (!layout.value && !state.value.online))
const group = (r) => (r.broken ? 'broken' : PHASE[r.phase] || 'idle')

// 이벤트 로그: 0.5초마다 받은 상태를 직전 상태와 비교해 바뀐 것만 남긴다 (이 화면을 연 뒤부터)
const LOG_MAX = 40
let logId = 0
function track(prev, next) {
  if (!prev.online || !next.online || next.t < prev.t) return
  if ((prev.kind || 'cell') !== (next.kind || 'cell')) return
  const rows = []
  const add = (text, tone = '') => rows.push({ id: ++logId, at: new Date().toLocaleTimeString('ko-KR', { hour12: false }), text, tone })
  const lineBefore = Object.fromEntries((prev.lines || []).map((l) => [l.k, l]))
  for (const l of next.lines || []) {
    const p = lineBefore[l.k]
    if (!p) continue
    if (l.finished > p.finished) add(`라인 ${l.k} 도어 ${l.finished}대째 완성`)
    if (l.ng_total > p.ng_total) add(`라인 ${l.k} 불량 ${l.inspect?.vehicle || ''} ${l.inspect?.reason || ''}`, 'danger')
    if (l.shipped > p.shipped) add(`라인 ${l.k} 누적 ${l.shipped}대 출하`)
  }
  const before = Object.fromEntries(prev.robots.map((r) => [r.id, r]))
  for (const r of next.kind === 'line3' ? [] : next.robots) {
    const p = before[r.id]
    if (!p) continue
    const what = [KIND_LABEL[r.kind] || r.kind, r.ext].filter(Boolean).join(' ')
    if (r.broken && !p.broken) add(`${r.id} 고장`, 'danger')
    else if (!r.broken && p.broken) add(`${r.id} 복구`)
    else if (group(r) !== group(p)) {
      if (group(r) === 'pickup') add(`${r.id} ${what} 가지러 출발`)
      if (group(r) === 'carry') add(`${r.id} ${what} 운반 시작`)
      if (group(r) === 'charge') add(`${r.id} 충전소로 이동`)
      if (group(p) === 'carry') add(`${r.id} ${KIND_LABEL[p.kind] || p.kind || ''} 운반 완료`)
    }
  }
  const cellBefore = Object.fromEntries(prev.cells.map((c) => [c.k, c]))
  for (const c of next.cells) {
    const p = cellBefore[c.k]
    if (!p) continue
    if (c.made > p.made) add(`셀 ${c.k} 도어 ${c.made}대째 완성`)
    if (c.state !== p.state) add(`셀 ${c.k} ${CELL_STATE[c.state]?.[0] || c.state}`, c.state === 'blocked' ? 'danger' : '')
  }
  if (rows.length) log.value = [...rows.reverse(), ...log.value].slice(0, LOG_MAX)
}

async function loadLayout() {
  try {
    layout.value = (await api.get('/sim/layout/')).data
  } catch (e) {
    if (e.response?.status !== 404) error.value = errorText(e)
  }
}

async function loadState() {
  try {
    const { data } = await api.get('/sim/state/')
    const next = { robots: [], cells: [], ...data }
    track(state.value, next)
    state.value = next
    error.value = ''
    // 처음 연결됐거나 시뮬레이션이 다른 공장(셀 ↔ 3라인)으로 바뀌면 지도를 다시 받는다
    if (data.online && (!layout.value || (layout.value.kind || 'cell') !== (data.kind || 'cell'))) await loadLayout()
  } catch (e) { error.value = errorText(e) }
}

const nodes = computed(() => Object.fromEntries((layout.value?.nodes || []).map((n) => [n.id, n])))
const box = computed(() => {
  const ns = layout.value?.nodes || []
  if (!ns.length) return { x0: 0, x1: 1, y0: 0, y1: 1 }
  const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y)
  return { x0: Math.min(...xs) - 3, x1: Math.max(...xs) + 3, y0: Math.min(...ys) - 4.5, y1: Math.max(...ys) + 4 }
})
const viewBox = computed(() => `${box.value.x0} 0 ${box.value.x1 - box.value.x0} ${box.value.y1 - box.value.y0}`)
const Y = (y) => box.value.y1 - y           // SVG는 아래가 +y

const links = computed(() => (layout.value?.links || [])
  .map(([a, b]) => [nodes.value[a], nodes.value[b]]).filter(([a, b]) => a && b))
const docks = computed(() => (layout.value?.nodes || []).filter((n) => n.kind !== 'lane'))

const cellBoxes = computed(() => (layout.value?.cells || []).map((c) => {
  const i = nodes.value[c.in], o = nodes.value[c.out]
  if (!i || !o) return null
  const s = state.value.cells.find((x) => x.k === c.k)
  return { k: c.k, x: i.x - 3.5, y: Y(i.y - 1.5), w: 7, h: (i.y - 1.5) - (o.y + 1.5), s,
           web: !!s?.ext }
}).filter(Boolean))

const areas = computed(() => {
  const out = []
  const group = (ids, label, cls) => {
    const ps = ids.map((id) => nodes.value[id]).filter(Boolean)
    if (!ps.length) return
    const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y)
    // 위쪽 끝(창고)은 도크 위로, 아래쪽 끝(완성품)은 도크 아래로 영역을 그리고 이름도 바깥쪽에 단다
    const top = Math.max(...ys) > (box.value.y0 + box.value.y1) / 2
    const y = top ? Y(Math.max(...ys) + 2.6) : Y(Math.min(...ys) + 0.6)
    out.push({ label, cls, x: Math.min(...xs) - 1.6, y, w: Math.max(...xs) - Math.min(...xs) + 3.2, h: 3.2,
               ly: top ? y - 0.5 : y + 3.2 + 1.2 })
  }
  for (const [k, ids] of Object.entries(layout.value?.warehouses || {})) group(ids, layout.value.labels?.[k] || `창고 ${k}`, 'wh')
  group(layout.value?.fg || [], layout.value?.labels?.fg || '완성품 창고', 'fg')
  return out
})

const cells = computed(() => state.value.cells || [])
// 나사는 공용 소모품이라 평소엔 숫자만 두고, 부족할 때만 눈에 띄게 표시한다
const screwLow = (c) => !!c?.screws && c.screws.units <= SCREW_LOW
const screwTip = (s) => `${s.count}개 · ${s.boxes}상자${s.coming ? ' · 새 상자 오는 중' : ''} (한 상자 ${s.box_units}대분)`

const robots = computed(() => state.value.robots || [])
const counts = computed(() => {
  const c = Object.fromEntries(Object.keys(GROUP).map((k) => [k, 0]))
  for (const r of robots.value) c[group(r)] += 1
  return c
})
const sel = computed(() => robots.value.find((r) => r.id === selected.value))

function robotStyle(r) {
  return { transform: `translate(${r.x}px, ${Y(r.y)}px) rotate(${(-r.yaw * 180) / Math.PI}deg)` }
}

onMounted(async () => { await loadLayout(); await loadState(); timer = setInterval(loadState, 500) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="page wide">
    <div class="page-head">
      <div>
        <h1>공장 지도 <DataBadge kind="sim" /></h1>
        <div class="sub">
          관제 데이터
          <span v-if="state.online" class="badge ok">연결됨</span>
          <span v-else class="badge neutral">시뮬레이션 꺼짐</span>
          <template v-if="state.online"> · 시뮬 시각 {{ Math.floor(state.t / 60) }}분 {{ Math.floor(state.t % 60) }}초<template v-if="state.kind !== 'line3'"> · 교착 {{ state.deadlocks }}회</template></template>
        </div>
      </div>
      <div class="tabs" role="group" aria-label="공장 화면 전환">
        <button type="button" :class="{ on: view === 'stream' }" :aria-pressed="view === 'stream'" @click="view = 'stream'">Isaac Sim 영상</button>
        <button type="button" :class="{ on: view === 'map' }" :aria-pressed="view === 'map'" @click="view = 'map'">2D 지도</button>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>
    <IncidentPanel :state="state" />

    <div v-if="view === 'map' && !layout" class="panel empty offline-map">
      <h2>실시간 위치 수신 대기 중</h2>시뮬레이션 PC에서 <code>isaac_line.py --web</code>을 실행하면 지도가 나타납니다. Isaac Sim이 없는 PC에서는 <code>run_line.py --web --rate 2</code>로 같은 공장을 돌릴 수 있습니다.
    </div>

    <LineMap v-else-if="view === 'map' && isLine3" :layout="layout" :state="state" />

    <div v-else class="map-grid" :class="{ single: isLine3 }">
      <section v-if="view === 'stream'" class="panel map-panel"><IsaacStream /></section>
      <section v-else class="panel map-panel">
        <svg :viewBox="viewBox" class="map" :class="{ stale: !state.online }" role="img" aria-label="공장 2D 지도">
          <rect v-for="a in areas" :key="a.label" :x="a.x" :y="a.y" :width="a.w" :height="a.h" :class="['area', a.cls]" rx="0.4" />
          <text v-for="a in areas" :key="a.label + 't'" :x="a.x + a.w / 2" :y="a.ly" class="area-label">{{ a.label }}</text>

          <g v-for="c in cellBoxes" :key="c.k">
            <rect :x="c.x" :y="c.y" :width="c.w" :height="c.h" rx="0.5" :class="['cell', c.s?.state || 'none', { web: c.web }]" />
            <text :x="c.x + c.w / 2" :y="c.y + c.h / 2 - 0.6" class="cell-title">셀 {{ c.k }}</text>
            <text v-if="c.s" :x="c.x + c.w / 2" :y="c.y + c.h / 2 + 0.9" class="cell-sub">{{ CELL_STATE[c.s.state]?.[0] }} · {{ c.s.made }}대</text>
            <text v-if="c.s?.vehicle" :x="c.x + c.w / 2" :y="c.y + c.h / 2 + 2.3" class="cell-web">{{ c.s.vehicle }} · {{ c.s.car_type }}차종</text>
            <text v-if="screwLow(c.s)" :x="c.x + c.w / 2" :y="c.y + c.h / 2 + 3.9" class="cell-sub low">나사 부족 · {{ c.s.screws.units }}대분</text>
          </g>

          <line v-for="([a, b], i) in links" :key="'l' + i" :x1="a.x" :y1="Y(a.y)" :x2="b.x" :y2="Y(b.y)" class="lane" />
          <rect v-for="d in docks" :key="d.id" :x="d.x - 0.55" :y="Y(d.y) - 0.55" width="1.1" height="1.1" rx="0.2" :class="['dock', d.kind]">
            <title>{{ d.id }}</title>
          </rect>

          <g v-for="r in robots" :key="r.id" class="amr" :style="robotStyle(r)" @click="selected = r.id">
            <circle v-if="r.ext" r="1.25" class="ext-ring" />
            <circle v-if="selected === r.id" r="1.45" class="sel-ring" />
            <rect x="-0.75" y="-0.5" width="1.5" height="1" rx="0.25" :fill="GROUP[group(r)].color" class="body" />
            <path d="M0.75 0 L0.2 -0.32 L0.2 0.32 Z" class="nose" />
            <rect v-if="r.loaded" x="-0.4" y="-0.3" width="0.6" height="0.6" rx="0.1" class="load" />
          </g>
          <text v-for="r in robots" :key="r.id + 't'" :x="r.x" :y="Y(r.y) - 1.1" class="amr-label" :style="{ transition: 'x .5s linear, y .5s linear' }">{{ r.id.replace('AMR', '') }}</text>
        </svg>
        <div class="legend">
          <span v-for="(g, k) in GROUP" :key="k"><i :style="{ background: g.color }"></i>{{ g.label }} {{ counts[k] }}</span>
          <span><i class="ring"></i>웹 공급 작업 운반</span>
          <span><i class="sq"></i>적재물</span>
        </div>

        <template v-if="cells.length">
          <h2 class="cells-title">셀 현황 <span class="sub">S로 시작하는 차량은 웹에 없는 시뮬레이션 자체 차량</span></h2>
          <table class="table table-sm align-middle mb-0">
            <thead><tr><th>셀</th><th>상태</th><th>만드는 차량</th><th class="num">조립</th><th class="num">보류</th><th class="num">나사 잔량</th></tr></thead>
            <tbody>
              <tr v-for="c in cells" :key="c.k">
                <td>셀 {{ c.k }}</td>
                <td><span class="badge" :class="CELL_STATE[c.state]?.[1]">{{ CELL_STATE[c.state]?.[0] }}</span></td>
                <td><template v-if="c.vehicle">{{ c.vehicle }} <span class="sub">{{ c.car_type }}차종</span> <span v-if="c.ext" class="badge info">{{ c.ext }}</span></template><span v-else class="sub">-</span></td>
                <td class="num">{{ c.made }}대</td>
                <td class="num">{{ c.held ?? 0 }}대</td>
                <td class="num">
                  <span v-if="c.screws" :title="screwTip(c.screws)"><span v-if="screwLow(c)" class="badge danger">부족</span> <span :class="{ sub: !screwLow(c) }">{{ c.screws.units }}대분</span></span>
                  <span v-else class="sub">-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>

      <section v-if="!isLine3" class="panel side">
        <h2>AMR {{ robots.length }}대</h2>
        <div v-if="sel" class="detail">
          <div class="amr-id">{{ sel.id }} <span class="badge" :style="{ background: GROUP[group(sel)].color, color: '#fff' }">{{ GROUP[group(sel)].label }}</span></div>
          <div class="sub">단계 {{ sel.phase }} · 배터리 {{ sel.battery }}% · 목적지 {{ sel.goal || '-' }}</div>
          <div v-if="sel.task" class="sub">작업 {{ sel.task }} ({{ KIND_LABEL[sel.kind] || sel.kind }}){{ sel.vehicle ? ` · ${sel.vehicle} ${sel.car_type}차종` : '' }}{{ sel.ext ? ` · 웹 ${sel.ext}` : '' }}</div>
        </div>
        <table class="table table-sm">
          <thead><tr><th>AMR</th><th>상태</th><th>작업</th><th class="num">배터리</th></tr></thead>
          <tbody>
            <tr v-for="r in robots" :key="r.id" :class="{ on: selected === r.id }" @click="selected = r.id">
              <td>{{ r.id }}</td>
              <td><i class="dot" :style="{ background: GROUP[group(r)].color }"></i>{{ GROUP[group(r)].label }}</td>
              <td>
                <span v-if="r.ext" class="badge info">{{ r.ext }}</span>
                <span v-else-if="r.task" class="sub">{{ KIND_LABEL[r.kind] || r.kind }}{{ r.vehicle ? ` ${r.vehicle}` : '' }}</span>
              </td>
              <td class="num">{{ r.battery }}%</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!robots.length" class="sub">관제 데이터가 들어오면 AMR별 작업이 표시됩니다.</p>
      </section>
    </div>

    <div v-if="state.online || log.length" class="live-grid">
      <section class="panel">
        <h2>{{ isLine3 ? '라인 진행 상황' : '조립 셀 진행 상황' }}</h2>
        <div class="cells">
          <div v-for="l in state.lines || []" :key="'l' + l.k" class="cell-card">
            <strong>라인 {{ l.k }}</strong>
            <span class="made">{{ l.finished }}대 완성 · 불량 {{ l.ng_total }}대</span>
          </div>
          <div v-for="c in state.cells" :key="c.k" class="cell-card">
            <strong>셀 {{ c.k }}</strong>
            <span class="badge" :class="CELL_STATE[c.state]?.[1]">{{ CELL_STATE[c.state]?.[0] || c.state }}</span>
            <span class="made">{{ c.made }}대 완성</span>
          </div>
        </div>
      </section>
      <section class="panel">
        <h2>실시간 이벤트</h2>
        <ul v-if="log.length" class="log">
          <li v-for="e in log" :key="e.id" :class="e.tone"><time>{{ e.at }}</time>{{ e.text }}</li>
        </ul>
        <p v-else class="sub">이 화면을 연 뒤 바뀐 공정 상태가 여기에 쌓입니다.</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.wide { max-width: 1600px; }
.empty { color: var(--muted); }
.map-grid { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; align-items: start; }
.map-panel { padding: 12px; }
.map { width: 100%; height: auto; display: block; background: #f7f8fa; border-radius: 8px; }
.map.stale { opacity: 0.5; }
.lane { stroke: #c9d1db; stroke-width: 0.35; stroke-linecap: round; }
.dock { fill: #fff; stroke: #8a94a3; stroke-width: 0.12; }
.dock.wh { stroke: #5d6b7e; }
.dock.cell_in, .dock.cell_out { stroke: #1f3557; }
.dock.fg { stroke: #1d7a4b; }
.dock.charger { fill: #e5f5ec; stroke: #1d7a4b; }
.dock.park { fill: #eef1f5; stroke: #c9d1db; }
.area { fill: #eef1f5; stroke: #c9d1db; stroke-width: 0.1; }
.area.fg { fill: #e5f5ec; }
.area-label { font-size: 1.1px; fill: var(--muted); text-anchor: middle; }
.cell { stroke-width: 0.15; }
.cell.busy { fill: #e5f5ec; stroke: #1d7a4b; }
.cell.starved { fill: #fff4d6; stroke: #a96a00; }
.cell.blocked { fill: #fdecea; stroke: #c93a2f; }
.cell.none { fill: #fff; stroke: #c9d1db; }
.cell.web { stroke-dasharray: 0.5 0.3; stroke-width: 0.22; }
.cell-title { font-size: 1.3px; font-weight: 700; fill: var(--ink); text-anchor: middle; }
.cell-sub { font-size: 1px; fill: var(--muted); text-anchor: middle; }
.cell-sub.low { fill: var(--danger); font-weight: 700; }
.cells-title { font-size: 16px; margin: 18px 0 6px; }
.cell-web { font-size: 0.9px; fill: var(--accent); text-anchor: middle; font-weight: 600; }
.amr { transition: transform 0.5s linear; cursor: pointer; }
.amr .body { stroke: #fff; stroke-width: 0.12; }
.amr .nose { fill: #fff; }
.amr .load { fill: #14233c; opacity: 0.75; }
.ext-ring { fill: none; stroke: var(--accent); stroke-width: 0.2; }
.sel-ring { fill: none; stroke: var(--ink); stroke-width: 0.15; stroke-dasharray: 0.3 0.2; }
.amr-label { font-size: 0.85px; fill: var(--ink); text-anchor: middle; pointer-events: none; font-variant-numeric: tabular-nums; }
.legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; color: var(--muted); margin-top: 10px; }
.legend i { display: inline-block; width: 12px; height: 8px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
.legend i.ring { width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--accent); background: none; }
.legend i.sq { width: 8px; height: 8px; background: #14233c; opacity: 0.75; }
.side { max-height: calc(100vh - 160px); overflow: auto; }
.side h2 { font-size: 16px; margin: 0 0 10px; }
.detail { background: var(--bg); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
.detail .amr-id { font-weight: 700; margin-bottom: 4px; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; }
tr { cursor: pointer; }
tr.on td { background: #e6efff; }
.map-grid.single { grid-template-columns: minmax(0, 1fr); }
.live-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; margin-top: 16px; align-items: start; }
.cells { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 10px; }
.cell-card { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; background: var(--bg); border-radius: 8px; padding: 10px 12px; }
.cell-card .made { font-size: 13px; font-variant-numeric: tabular-nums; }
.log { list-style: none; margin: 0; padding: 0; max-height: 220px; overflow: auto; font-size: 13.5px; }
.log li { padding: 5px 0; border-bottom: 1px solid var(--line); }
.log li.danger { color: var(--danger); font-weight: 600; }
.log time { color: var(--muted); margin-right: 10px; font-variant-numeric: tabular-nums; }
@media (max-width: 1100px) { .map-grid, .live-grid { grid-template-columns: 1fr; } }
</style>
