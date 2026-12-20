<script setup>
// 체결 토크 곡선(100점) vs 기준 곡선. 편차가 가장 큰 지점을 세로선으로 표시한다.
import { computed } from 'vue'

const props = defineProps({
  curve: Array,          // 이 체결 토크
  reference: Array,      // 기준 곡선 토크
  compare: Array,        // (선택) 유사 사례 토크
  worstPct: Number,
})
const W = 560, H = 220, P = 30

const maxT = computed(() => Math.max(...props.curve, ...props.reference, ...(props.compare || []), 0.1) * 1.08)
const path = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${(P + (i / (arr.length - 1)) * (W - P * 2)).toFixed(1)},${(H - P - (v / maxT.value) * (H - P * 2)).toFixed(1)}`).join(' ')
const worstX = computed(() => P + (props.worstPct / 100) * (W - P * 2))
</script>

<template>
  <svg :viewBox="`0 0 ${W} ${H}`" class="chart" role="img" aria-label="체결 토크 곡선">
    <line :x1="P" :y1="H - P" :x2="W - P" :y2="H - P" stroke="#c9d2dd" />
    <line :x1="P" :y1="P" :x2="P" :y2="H - P" stroke="#c9d2dd" />
    <text :x="P" :y="P - 10" class="ax">토크(Nm) 최대 {{ maxT.toFixed(2) }}</text>
    <text :x="W - P" :y="H - 8" class="ax" text-anchor="end">회전각 (정규화) →</text>
    <line v-if="worstPct != null" :x1="worstX" :y1="P" :x2="worstX" :y2="H - P" stroke="#c93a2f" stroke-dasharray="4 4" />
    <path :d="path(reference)" fill="none" stroke="#8a97a8" stroke-width="2" stroke-dasharray="6 4" />
    <path v-if="compare" :d="path(compare)" fill="none" stroke="#e3a008" stroke-width="1.6" />
    <path :d="path(curve)" fill="none" stroke="#1f6feb" stroke-width="2.2" />
  </svg>
  <div class="legend">
    <span><i style="background:#1f6feb"></i>이 체결</span>
    <span><i style="background:#8a97a8"></i>기준 곡선</span>
    <span v-if="compare"><i style="background:#e3a008"></i>선택한 유사 사례</span>
    <span v-if="worstPct != null"><i style="background:#c93a2f"></i>최대 편차 지점</span>
  </div>
</template>

<style scoped>
.chart { width: 100%; height: auto; display: block; }
.ax { font-size: 11px; fill: #5d6b7e; }
.legend { display: flex; gap: 14px; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.legend i { display: inline-block; width: 12px; height: 3px; margin-right: 5px; vertical-align: middle; }
</style>
