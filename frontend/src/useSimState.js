import { computed, onMounted, onUnmounted, ref } from 'vue'
import api from './api'

// 시뮬레이션이 보내는 실시간 상태(/sim/state/)를 주기적으로 받아 온다. 공장 지도 밖의 화면에서 쓴다.
export function useSimState(ms = 1000) {
  const state = ref({ online: false, robots: [], lines: [] })
  const isLine3 = computed(() => !!state.value.online && state.value.kind === 'line3')
  let timer
  let closed = false
  async function load() {
    try {
      const { data } = await api.get('/sim/state/')
      state.value = { robots: [], lines: [], ...data }
    } catch {
      state.value = { ...state.value, online: false }
    }
    if (!closed) timer = setTimeout(load, ms)
  }
  onMounted(load)
  onUnmounted(() => { closed = true; clearTimeout(timer) })
  return { state, isLine3 }
}
