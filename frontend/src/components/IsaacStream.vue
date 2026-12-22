<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import api, { errorText } from '../api'

// 병관 PC에서 송출하는 Isaac Sim 화면을 WebRTC로 받아 보여 준다.
// Django(/sim/stream/)는 연결 정보만 전달하고, 영상은 송출 PC에서 이 브라우저로 바로 온다.
const frame = ref(null)
const video = ref(null)
const status = ref('checking')      // checking | off | connecting | live | retry
const error = ref('')
const size = ref('')
const full = ref(false)
const checked = ref(false)           // 송출 여부를 한 번이라도 확인했는지
const noRecord = ref(false)          // 녹화 파일을 재생할 수 없음

const TEXT = {
  checking: '송출 상태 확인 중',
  off: '실시간 송출 꺼짐',
  connecting: '영상 연결 중',
  live: '실시간',
  retry: '다시 연결 중',
}
const label = computed(() => TEXT[status.value])
// 실시간 영상이 없는 동안에는 미리 녹화한 시연 영상을 반복 재생하고, 녹화임을 화면에 표시한다
const recorded = computed(() => status.value !== 'live' && checked.value && !noRecord.value)

let pc = null
let session = null
let timer = null
let closed = false
let attempt = 0                     // 새로 연결할 때마다 올려서, 이전 연결의 늦은 응답을 버린다

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
function set(s) { status.value = s }

function hangUp() {
  attempt += 1
  if (pc) { pc.onconnectionstatechange = null; pc.ontrack = null; pc.close() }
  pc = null
  session = null
  size.value = ''
  if (video.value) video.value.srcObject = null
}

function gathered(peer) {
  return new Promise((done) => {
    if (peer.iceGatheringState === 'complete') return done()
    peer.addEventListener('icegatheringstatechange', () => peer.iceGatheringState === 'complete' && done())
    setTimeout(done, 3000)
  })
}

async function connect(to) {
  hangUp()
  const mine = attempt
  const stale = () => closed || mine !== attempt
  session = to
  set('connecting')
  const peer = new RTCPeerConnection()
  pc = peer
  peer.addTransceiver('video', { direction: 'recvonly' })
  peer.ontrack = (e) => { video.value.srcObject = e.streams[0] || new MediaStream([e.track]) }
  peer.onconnectionstatechange = () => {
    if (stale()) return
    if (peer.connectionState === 'connected') { error.value = ''; set('live') }
    if (peer.connectionState === 'disconnected') set('retry')
    if (peer.connectionState === 'failed') { hangUp(); set('retry') }
  }
  try {
    await peer.setLocalDescription(await peer.createOffer())
    await gathered(peer)
    if (stale()) return
    const { data } = await api.post('/sim/stream/offers/', { sdp: peer.localDescription.sdp })
    let answer = null
    for (let i = 0; i < 20 && !answer; i++) {
      await sleep(500)
      if (stale()) return
      answer = (await api.get(`/sim/stream/offers/${data.id}/`)).data.answer
    }
    if (stale()) return
    if (!answer) throw new Error('송출 PC가 응답하지 않습니다.')
    await peer.setRemoteDescription({ type: 'answer', sdp: answer })
    // 답은 받았는데 영상 경로가 안 열리면(방화벽 등) 처음부터 다시 한다
    await sleep(15000)
    if (!stale() && peer.connectionState !== 'connected') {
      throw new Error('송출 PC까지 영상 경로가 열리지 않습니다. 두 PC가 같은 네트워크인지 확인하세요.')
    }
  } catch (e) {
    if (stale()) return
    error.value = e.response ? errorText(e) : e.message
    hangUp()
    set('retry')
  }
}

async function check() {
  try {
    const { data } = await api.get('/sim/stream/')
    if (closed) return
    if (data.live) {
      if (!pc || session !== data.session) connect(data.session)
    } else if (status.value !== 'live') {
      // 이미 받고 있는 영상은 웹 서버 보고가 잠깐 끊겨도 유지한다. 실제로 끊기면 연결 상태가 바뀐다
      hangUp(); error.value = ''; set('off')
    }
  } catch (e) {
    if (closed) return
    if (status.value !== 'live') { error.value = errorText(e); set('retry') }
  }
  checked.value = true
  if (!closed) timer = setTimeout(check, 2000)
}

function reconnect() {
  clearTimeout(timer)
  error.value = ''
  hangUp()
  set('checking')
  check()
}

function toggleFull() {
  if (document.fullscreenElement) document.exitFullscreen()
  else frame.value.requestFullscreen()
}
const onFull = () => { full.value = document.fullscreenElement === frame.value }
const onSize = () => { size.value = video.value.videoWidth ? `${video.value.videoWidth}×${video.value.videoHeight}` : '' }

onMounted(() => { document.addEventListener('fullscreenchange', onFull); check() })
onUnmounted(() => {
  closed = true
  clearTimeout(timer)
  document.removeEventListener('fullscreenchange', onFull)
  hangUp()
})
</script>

<template>
  <div ref="frame" class="stream" :class="{ full }">
    <video ref="video" muted autoplay playsinline aria-label="Isaac Sim 실시간 영상" @resize="onSize" @loadedmetadata="onSize"></video>
    <template v-if="recorded">
      <video class="rec" src="/isaac-recorded.mp4" poster="/isaac-recorded.jpg" muted autoplay loop playsinline aria-label="Isaac Sim 시연 녹화 영상" @error="noRecord = true"></video>
      <p class="rec-tag"><b>녹화 영상</b>2026-12-22 시연 녹화를 반복 재생 중입니다. 실시간 화면이 아닙니다.<span v-if="error">{{ error }}</span></p>
    </template>
    <div v-else-if="status !== 'live'" class="cover">
      <strong>{{ label }}</strong>
      <span v-if="error">{{ error }}</span>
      <span v-else-if="status === 'off'">시뮬레이션 PC에서 <code>python3 cast.py</code>를 실행하고 Isaac Sim 창을 고르면 자동으로 연결됩니다.</span>
    </div>
    <div class="bar">
      <span class="state" :class="status" role="status"><i></i>{{ label }}<small v-if="recorded">녹화 재생 중</small><small v-else-if="size">{{ size }}</small></span>
      <button type="button" @click="reconnect">다시 연결</button>
      <button type="button" @click="toggleFull">{{ full ? '전체 화면 닫기' : '전체 화면' }}</button>
    </div>
  </div>
</template>

<style scoped>
.stream { position: relative; background: #07131f; border-radius: 10px; overflow: hidden; color: #e8f0f8; }
video { display: block; width: 100%; aspect-ratio: 16 / 9; object-fit: contain; }
.cover { position: absolute; inset: 0 0 46px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 20px; text-align: center; background: #07131f; }
.cover strong { font-size: 20px; }
.cover span { color: #a9bdd1; max-width: 46ch; }
.cover code { color: #9fd0ff; }
.rec { position: absolute; inset: 0 0 46px; height: calc(100% - 46px); background: #07131f; }
.rec-tag { position: absolute; left: 12px; top: 12px; max-width: calc(100% - 24px); margin: 0; padding: 7px 12px; border-radius: 8px; background: #07131fd9; font-size: 13px; }
.rec-tag b { margin-right: 8px; padding: 2px 8px; border-radius: 5px; background: #f0b13c; color: #2b1c00; }
.rec-tag span { display: block; margin-top: 4px; color: #a9bdd1; }
.bar { display: flex; align-items: center; gap: 8px; height: 46px; padding: 0 12px; background: #0f2234; }
.state { margin-right: auto; display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 13.5px; white-space: nowrap; }
.state small { color: #a9bdd1; font-weight: 400; font-variant-numeric: tabular-nums; }
.state i { width: 9px; height: 9px; border-radius: 50%; background: #7f93a6; }
.state.live i { background: #ff5a4f; }
.state.connecting i, .state.retry i, .state.checking i { background: #f0b13c; }
.bar button { font: inherit; font-size: 13px; color: inherit; background: #21394f; border: 0; border-radius: 7px; padding: 5px 11px; white-space: nowrap; }
.bar button:hover { background: #2d4b66; }
.bar button:focus-visible { outline: 2px solid #9fd0ff; outline-offset: 1px; }
.stream.full { border-radius: 0; display: flex; flex-direction: column; }
.stream.full video { flex: 1; min-height: 0; aspect-ratio: auto; }
</style>
