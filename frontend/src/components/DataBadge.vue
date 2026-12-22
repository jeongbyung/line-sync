<script setup>
// 데이터 출처 표시 (NF08): 실측 공개 데이터 / 시연용 가상 데이터 / 시뮬레이션 값을 화면에서 구분한다
const KIND = {
  real: ['실측 데이터', 'ok', '공개 실측 데이터입니다 (MoRoOp, PyScrew)'],
  demo: ['시연용 가상 데이터', 'warn', '실측 데이터 두 개를 한 차량으로 잇기 위해 만든 시연용 데이터입니다'],
  sim: ['시뮬레이션 값', 'info', '시뮬레이션 관제가 보내는 값입니다'],
}
defineProps({ kind: { type: String, required: true }, note: { type: String, default: '' } })
</script>

<template>
  <span class="badge" :class="KIND[kind][1]" :title="KIND[kind][2]">{{ KIND[kind][0] }}{{ note ? ` · ${note}` : '' }}</span>
</template>
