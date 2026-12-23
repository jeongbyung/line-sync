<script setup>
import { computed, ref } from 'vue'

// 3라인 지그 AGV 공장(시뮬레이션 kind: 'line3')의 2D 실시간 지도. 좌표는 미터, 위쪽이 +y.
const props = defineProps({ layout: { type: Object, required: true }, state: { type: Object, required: true } })
const selected = ref(null)

const TYPE = {
  agv: { label: '지그 AGV', color: '#1f6feb', w: 1.8, h: 1.0 },
  amr: { label: '공급 AMR', color: '#12806a', w: 1.5, h: 1.0 },
  fork: { label: '지게차', color: '#c77700', w: 2.2, h: 1.2 },
}
const PHASE = {
  PROCESS: '조립 중', RETURN: '복귀', NG: '불량 분기', IDLE: '대기', TO_PICKUP: '빈 랙 회수', LOADING: '랙 채우기', SWAP: '랙 교환', SERVICE: '정비',
  TO_DROPOFF: '랙 공급', UNLOADING: '랙 내려놓기', TO_PALLET: '완성품 랙으로', TO_FG: '창고로 운반', TO_EMPTY: '빈 랙 가지러',
  RETURN_EMPTY: '빈 랙 반납', TO_HOME: '복귀', SPARE: '예비', OUT: 'AS 대기',
}
const ST_STATE = { busy: 'busy', wait_part: 'wait', verdict: 'verdict', blocked: 'blocked' }

const b = computed(() => props.layout.bounds)
const viewBox = computed(() => `${b.value[0]} 0 ${b.value[2] - b.value[0]} ${b.value[3] - b.value[1]}`)
const Y = (y) => b.value[3] - y                 // SVG는 아래가 +y
const loop = (pts) => pts.map(([x, y]) => `${x},${Y(y)}`).join(' ')
const live = (k) => props.state.lines?.find((l) => l.k === k)

const lines = computed(() => props.layout.lines.map((l) => {
  const s = live(l.k)
  return {
    ...l, s,
    stations: l.stations.map((st) => ({ ...st, s: s?.stations.find((x) => x.id === st.id) })),
    racks: l.racks.map((r) => ({ ...r, s: s?.racks.find((x) => x.st === r.st && x.slot === r.slot) })),
  }
}))
const robots = computed(() => props.state.robots || [])
const sel = computed(() => robots.value.find((r) => r.id === selected.value))
const ngList = computed(() => (props.state.lines || []).flatMap((l) => l.ng.map((d) => ({ ...d, k: l.k }))))
const webUnits = computed(() => robots.value.filter((r) => r.type === 'agv' && r.ext))
const webRacks = computed(() => robots.value.filter((r) => r.type === 'amr' && r.exts?.length))
const webWaiting = computed(() => (props.state.lines || []).flatMap((l) => (l.waiting || []).map((u) => ({ ...u, k: l.k }))))
const recent = (i) => i && props.state.t - i.t < 12
const robotStyle = (r) => ({ transform: `translate(${r.x}px, ${Y(r.y)}px) rotate(${(-r.yaw * 180) / Math.PI}deg)` })
</script>

<template>
  <div class="map-grid">
    <section class="panel map-panel">
      <svg :viewBox="viewBox" class="map" :class="{ stale: !state.online }" role="img" aria-label="3라인 공장 2D 지도">
        <g v-for="l in lines" :key="l.k">
          <rect :x="l.fork_zone[0]" :y="Y(l.fork_zone[3])" :width="l.fork_zone[2] - l.fork_zone[0]" :height="l.fork_zone[3] - l.fork_zone[1]" class="fork-zone" />
          <polygon :points="loop(l.amr_loop)" class="lane amr" />
          <polygon :points="loop(l.agv_loop)" class="lane agv" />
          <text :x="-6.9" :y="Y(l.stations[0].y - 2.1)" class="line-name">L{{ l.k }}</text>

          <g v-for="(v, i) in l.service || []" :key="'v' + i">
            <rect :x="v.x - 1.1" :y="Y(v.y + 0.9)" width="2.2" height="1.8" rx="0.2" class="service" />
            <text :x="v.x" :y="Y(v.y - 1.75)" class="tiny">{{ v.name || '정비' }}</text>
          </g>
          <g v-for="m in l.market" :key="m.kind">
            <rect :x="m.x - 2" :y="Y(m.y + 0.5)" width="4" height="1" rx="0.15" class="market" />
            <text :x="m.x" :y="Y(m.y) + 0.28" class="tiny">{{ m.name }}</text>
          </g>

          <g v-for="s in l.stations" :key="s.id">
            <rect :x="s.x - 1.9" :y="Y(s.y + 1.5)" width="3.9" height="2.3" rx="0.25" :class="['station', ST_STATE[s.s?.state] || 'idle', { web: s.s?.ext }]">
              <title>{{ s.id }} {{ s.name }} · {{ s.s?.done ?? 0 }}대 처리</title>
            </rect>
            <text :x="s.x" :y="Y(s.y - 1.75)" class="st-name">{{ s.id }}<tspan v-if="s.s?.vehicle" dx="0.35" :class="{ ext: s.s.ext }">{{ s.s.vehicle }}</tspan></text>
          </g>

          <g v-for="r in l.racks" :key="r.st + r.slot">
            <rect :x="r.x - 0.55" :y="Y(r.y + 0.5)" width="1.1" height="1" rx="0.12" :class="['rack', { gone: r.s && !r.s.present }]"><title>{{ r.name }} 랙 {{ r.s?.level ?? '-' }}/{{ r.cap }}</title></rect>
            <rect v-if="r.s?.present && r.s.level" :x="r.x - 0.45" :y="Y(r.y + 0.4) + 0.8 * (1 - r.s.level / r.cap)" width="0.9" :height="(0.8 * r.s.level) / r.cap" class="rack-fill" />
          </g>

          <rect :x="l.ng.x - 0.8" :y="Y(l.ng.y + 0.3)" width="4.4" height="1.55" rx="0.2" class="ng-zone" />
          <text :x="l.ng.x + 2.1" :y="Y(l.ng.y - 0.48) + 0.32" class="ng-text">불량 {{ l.s?.ng.length ?? 0 }}</text>
          <g v-if="recent(l.s?.inspect)">
            <rect :x="l.ng.x - 1.1" :y="Y(l.stations[3].y + 3.05)" width="2.2" height="1.05" rx="0.2" :class="['result', l.s.inspect.result === 'OK' ? 'good' : 'bad']" />
            <text :x="l.ng.x" :y="Y(l.stations[3].y + 2.27)" class="result-text">{{ l.s.inspect.result }}</text>
          </g>

          <g v-for="(p, i) in l.pallets" :key="'p' + i">
            <rect :x="p.x - 0.85" :y="Y(p.y + 0.6)" width="1.8" height="1.2" rx="0.12" :class="['pallet', { gone: l.s?.pallets[i] == null }]" />
            <text :x="p.x + 0.05" :y="Y(p.y) + 0.3" class="tiny dark">{{ l.s?.pallets[i] ?? '-' }}/{{ p.cap }}</text>
          </g>
          <g v-for="(p, i) in l.fg" :key="'f' + i">
            <rect :x="p.x - 0.95" :y="Y(p.y + 0.65)" width="1.9" height="1.3" rx="0.12" :class="['pallet', { gone: !l.s?.fg[i] }]" />
            <text v-if="l.s?.fg[i]" :x="p.x" :y="Y(p.y) + 0.3" class="tiny dark">{{ l.s.fg[i] }}</text>
          </g>
          <text :x="l.fork_zone[2] - 0.6" :y="Y(l.fork_zone[3]) + 1.3" class="zone-name">완성품 창고</text>
        </g>

        <g v-for="l in state.lines || []" :key="'w' + l.k">
          <g v-if="l.worker" class="worker" :style="{ transform: `translate(${l.worker.x}px, ${Y(l.worker.y)}px)` }">
            <circle v-if="l.worker.out" r="1.3" class="worker-ring" />
            <circle r="0.48" class="worker-body" />
            <title>라인 {{ l.k }} 작업자{{ l.worker.out ? ' · 통로 안 (주변 AMR 서행)' : ' · 대기' }}</title>
          </g>
        </g>

        <g v-for="r in robots" :key="r.id" class="veh" :style="robotStyle(r)" @click="selected = r.id">
          <circle v-if="r.broken" r="1.9" class="fault-ring" />
          <circle v-if="r.ext" r="1.25" class="ext-ring" />
          <circle v-if="selected === r.id" r="1.5" class="sel-ring" />
          <rect :x="-TYPE[r.type].w / 2" :y="-TYPE[r.type].h / 2" :width="TYPE[r.type].w" :height="TYPE[r.type].h" rx="0.2"
                :fill="r.broken || ['NG', 'OUT'].includes(r.phase) ? '#c93a2f' : TYPE[r.type].color" :opacity="(r.type === 'agv' && !r.loaded) || ['SPARE', 'OUT'].includes(r.phase) ? 0.45 : 1" class="body" />
          <path :d="`M${TYPE[r.type].w / 2} 0 l-0.5 -0.3 l0 0.6 Z`" class="nose" />
          <rect v-if="r.loaded" x="-0.5" y="-0.3" width="0.75" height="0.6" rx="0.08" class="load" />
          <title>{{ r.id }} {{ r.broken ? '고장 · ' : '' }}{{ PHASE[r.phase] || r.phase }}{{ r.vehicle ? ` · ${r.vehicle}` : '' }}</title>
        </g>
      </svg>
      <div class="legend">
        <span v-for="(t, k) in TYPE" :key="k"><i :style="{ background: t.color }"></i>{{ t.label }} {{ robots.filter((r) => r.type === k).length }}</span>
        <span><i class="man"></i>작업자</span>
        <span><i class="ring"></i>웹 주문 차량</span>
        <span><i style="background: #fdecea; border: 1px solid #c93a2f"></i>불량 구역</span>
      </div>

      <h2 class="title">라인 현황 <span class="sub">S로 시작하는 차량은 웹에 없는 시뮬레이션 자체 차량</span></h2>
      <table class="table table-sm align-middle mb-0">
        <thead><tr><th>라인</th><th class="num">완성</th><th class="num">불량</th><th>최근 검사</th><th>다음 투입</th><th class="num">완성품 랙</th><th class="num">출하</th><th class="num">나사</th></tr></thead>
        <tbody>
          <tr v-for="l in state.lines || []" :key="l.k">
            <td>라인 {{ l.k }}</td>
            <td class="num">{{ l.finished }}대</td>
            <td class="num">{{ l.ng_total }}대</td>
            <td>
              <template v-if="l.inspect"><span class="badge" :class="l.inspect.result === 'NG' ? 'danger' : l.inspect.result === 'OK' ? 'ok' : 'neutral'">{{ l.inspect.result === 'NG' ? '불량' : l.inspect.result === 'OK' ? '정상' : l.inspect.result }}</span>
                {{ l.inspect.vehicle }} <span class="sub">{{ l.inspect.reason }}</span></template>
              <span v-else class="sub">-</span>
            </td>
            <td class="sub">{{ l.next.slice(0, 4).join(' · ') || '-' }}</td>
            <td class="num">{{ l.pallets.map((p) => p ?? '-').join(' / ') }}</td>
            <td class="num">{{ l.shipped }}대</td>
            <td class="num sub">{{ l.screws.units }}대분</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="panel side">
      <h2>검사 불량 {{ ngList.length }}대 <span class="sub">적치대에 있는 것</span></h2>
      <p v-if="!ngList.length" class="sub">불량 구역이 비어 있습니다.</p>
      <table v-else class="table table-sm">
        <tbody>
          <tr v-for="d in ngList" :key="d.vehicle"><td>L{{ d.k }}</td><td>{{ d.vehicle }}</td><td class="sub">{{ d.reason }}</td></tr>
        </tbody>
      </table>
      <p class="sub note">검사 공정은 카메라 영상을 분석하지 않습니다. 웹 주문 차량은 체결 판정(실측 데이터 학습 모델)과 품번 확인 결과를, 자체 차량은 미리 넣은 불량 데이터를 표시합니다.</p>

      <h2>웹 주문 진행</h2>
      <p v-if="!webUnits.length && !webRacks.length && !webWaiting.length" class="sub">진행 중인 웹 주문이 없습니다.</p>
      <table v-else class="table table-sm">
        <tbody>
          <tr v-for="r in webRacks" :key="r.id" @click="selected = r.id"><td><span class="badge info">{{ r.exts.join(', ') }}</span></td><td>{{ r.id }}</td><td class="sub">{{ PHASE[r.phase] }}</td></tr>
          <tr v-for="r in webUnits" :key="r.id" @click="selected = r.id"><td><span class="badge info">{{ r.ext }}</span></td><td>{{ r.vehicle }}</td><td class="sub">L{{ r.line }} {{ r.at === 'NG' ? '불량 구역' : r.at || '이동 중' }}</td></tr>
          <tr v-for="u in webWaiting" :key="u.ext"><td><span class="badge info">{{ u.ext }}</span></td><td>{{ u.vehicle }}</td><td class="sub">L{{ u.k }} 투입 대기</td></tr>
        </tbody>
      </table>

      <div v-if="sel" class="detail">
        <b>{{ sel.id }}</b> <span class="sub">{{ TYPE[sel.type].label }} · 라인 {{ sel.line }}</span>
        <div class="sub">{{ sel.broken ? `${sel.fault.title} · ` : '' }}{{ PHASE[sel.phase] || sel.phase }}{{ sel.vehicle ? ` · ${sel.vehicle} ${sel.car_type}차종` : '' }}{{ sel.at ? ` · ${sel.at}` : '' }}</div>
      </div>
      <p v-else class="sub">지도에서 차량을 누르면 상태가 나옵니다.</p>
    </section>
  </div>
</template>

<style scoped>
.map-grid { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; align-items: start; }
.map-panel { padding: 12px; }
.map { width: 100%; height: auto; display: block; background: #f7f8fa; border-radius: 8px; }
.map.stale { opacity: 0.5; }
.lane { fill: none; stroke-width: 0.9; stroke-linejoin: round; }
.lane.agv { stroke: #dbe7fb; }
.lane.amr { stroke: #d5eee6; }
.fork-zone { fill: #fbf3e2; }
.line-name { font-size: 1.7px; font-weight: 700; fill: var(--ink); }
.market { fill: #e7ebf0; stroke: #b9c3cf; stroke-width: 0.08; }
.tiny { font-size: 0.72px; fill: var(--muted); text-anchor: middle; }
.tiny.dark { fill: var(--ink); font-weight: 600; }
.zone-name { font-size: 0.9px; fill: #8a6414; text-anchor: end; }
.station { fill: #eef1f5; stroke: #b9c3cf; stroke-width: 0.1; }
.station.busy { fill: #e5f5ec; stroke: #1d7a4b; }
.station.wait { fill: #fff4d6; stroke: #a96a00; }
.station.verdict { fill: #e6efff; stroke: #1f6feb; }
.station.blocked { fill: #fdecea; stroke: #c93a2f; }
.station.web { stroke-width: 0.22; }
.st-name { font-size: 0.85px; fill: var(--muted); text-anchor: middle; }
.st-name tspan { fill: var(--ink); font-weight: 600; }
.st-name .ext { fill: var(--accent); }
.rack { fill: #fff; stroke: #8a94a3; stroke-width: 0.07; }
.rack.gone { fill: none; stroke-dasharray: 0.2 0.15; opacity: 0.6; }
.rack-fill { fill: #7fbfae; }
.service { fill: #fff4d6; stroke: #c77700; stroke-width: 0.08; stroke-dasharray: 0.3 0.2; }
.worker { transition: transform 0.5s linear; }
.worker-body { fill: #e8590c; stroke: #fff; stroke-width: 0.14; }
.worker-ring { fill: #e8590c22; stroke: #e8590c; stroke-width: 0.1; }
.legend .man { background: #e8590c; border-radius: 50%; }
.fault-ring { fill: #c93a2f22; stroke: #c93a2f; stroke-width: 0.16; animation: pulse 1s ease-in-out infinite alternate; }
@keyframes pulse { to { opacity: 0.35; } }
@media (prefers-reduced-motion: reduce) { .fault-ring { animation: none; } }
.ng-zone { fill: #fdecea; stroke: #e2a19b; stroke-width: 0.08; }
.ng-text { font-size: 0.8px; fill: #a22c22; text-anchor: middle; font-weight: 600; }
.result.good { fill: #1d7a4b; }
.result.bad { fill: #c93a2f; }
.result-text { font-size: 0.8px; fill: #fff; font-weight: 700; text-anchor: middle; }
.pallet { fill: #fff; stroke: #c77700; stroke-width: 0.1; }
.pallet.gone { stroke-dasharray: 0.25 0.2; fill: none; opacity: 0.5; }
.veh { transition: transform 0.5s linear; cursor: pointer; }
.body { stroke: #fff; stroke-width: 0.1; }
.nose { fill: #fff; }
.load { fill: #14233c; opacity: 0.8; }
.ext-ring { fill: none; stroke: var(--accent); stroke-width: 0.2; }
.sel-ring { fill: none; stroke: var(--ink); stroke-width: 0.15; stroke-dasharray: 0.3 0.2; }
.legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; color: var(--muted); margin-top: 10px; }
.legend i { display: inline-block; width: 12px; height: 8px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
.legend i.ring { width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--accent); }
.title, .side h2 { font-size: 16px; margin: 18px 0 6px; }
.side h2:first-child { margin-top: 0; }
.side { max-height: calc(100vh - 160px); overflow: auto; }
.note { font-size: 12px; margin: 8px 0 0; }
.detail { background: var(--bg); border-radius: 8px; padding: 10px 12px; margin-top: 12px; }
@media (max-width: 1100px) { .map-grid { grid-template-columns: 1fr; } }
</style>
