<script setup>
import {ref,onBeforeUnmount,nextTick,onMounted} from 'vue'
import {createFactory} from './factory3d'
const props=defineProps({auto:Boolean})
const modal=ref(),canvas=ref(),map=ref(),state=ref({zone:0}),error=ref(''),paused=ref(false),help=ref(false)
const zones=[['도어 조립 라인','투입 계획','/work-orders'],['AMR 물류 통로','AMR 공급','/supply'],['체결 검사 구역','체결 이력','/screw-runs']]
let engine
function stop(){engine?.destroy();engine=null}
async function start(){
 stop();error.value='';paused.value=false;modal.value.showModal();await nextTick()
 try{engine=createFactory(canvas.value,map.value,v=>state.value=v);canvas.value.focus()}catch(e){error.value=e.message}
}
function hold(e,key){e.currentTarget.setPointerCapture(e.pointerId);engine?.hold(key,true)}
onBeforeUnmount(stop)
onMounted(()=>{if(props.auto)start()})
</script>
<template>
<button class="btn btn-primary" @click="start">3D 공장 탐색　→</button>
<Teleport to="body">
<dialog class="tour" ref="modal" aria-label="3D 공장 탐색" @close="stop">
 <canvas ref="canvas" class="world" tabindex="0" aria-label="3D 조립 공장"></canvas>
 <header><div><strong>LineSync</strong><span>3D 공정 시연</span></div>
 <button @click="paused=!paused;engine?.pause(paused)">{{paused?'설비 재생':'설비 정지'}}</button>
 <button @click="help=!help">조작법</button><button @click="modal.close()">닫기 ×</button></header>
 <aside><canvas width="160" height="190" ref="map"></canvas><small>높이 {{state.y}} m</small></aside>
 <div class="zone"><b>{{zones[state.zone][0]}}</b><RouterLink :to="zones[state.zone][2]" @click="modal.close()">{{zones[state.zone][1]}} ↗</RouterLink></div>
 <div v-if="help || error" class="guide"><b>{{error||'자유 이동'}}</b>
 <template v-if="!error"><p>W A S D　이동　·　Shift　빠르게</p><p>드래그 / 방향키　시선 회전</p><p>Q / E　하강 / 상승　·　휠　줌</p><p>R　시작 위치　·　Esc　닫기</p><p>터치 화면에서는 화살표를 누르며 화면을 드래그해 보세요.</p></template>
 <button @click="error?modal.close():help=false">확인</button></div>
 <div class="pad"><button v-for="(label,key) in {KeyQ:'하강',KeyW:'↑',KeyE:'상승',KeyA:'←',KeyS:'↓',KeyD:'→'}" :key="key" @pointerdown.prevent="hold($event,key)" @lostpointercapture="engine?.hold(key,false)">{{label}}</button></div>
 <footer><nav><button v-for="(name,i) in ['입구','운반 통로','조립 라인','전체 조망']" :key="name" @click="engine?.teleport(i)">{{name}}</button></nav>
 <small>WASD 이동　·　드래그 회전　·　Q / E 높이　·　휠 확대</small></footer>
</dialog>
</Teleport>
</template>
<style scoped>
.tour{width:100%;height:100%;max-width:none;max-height:none;padding:0;border:none;background:#132943;color:white;overflow:hidden;user-select:none}
.world{width:100%;height:100%;display:block;cursor:grab;touch-action:none;outline:none}
.world:active{cursor:grabbing}
header,aside,.zone,footer,.guide,.pad{position:absolute}
header,header div,nav,.zone,footer{display:flex;align-items:center;gap:8px}
header{top:20px;left:24px;right:24px}
header div,aside,.zone,button,footer small,.guide,nav{background:#102a45d9;color:white;backdrop-filter:blur(12px);border:1px solid #ffffff50;border-radius:18px;box-shadow:0 4px 18px #0b203317}
header div{padding:10px 18px;margin-right:auto}
strong{font:700 20px Arial;letter-spacing:-.8px}
header span{font-size:12px;color:#a4e6ff;margin-left:6px}
button{padding:10px 16px;touch-action:none;font-weight:600}
button:hover,button:active{background:#e7f6ff;color:#114374}
aside{top:90px;right:24px;text-align:center;padding:8px 8px 12px}
aside canvas{display:block;width:124px;margin-bottom:5px}
.zone{left:24px;top:90px;padding:10px 16px}
.zone a{color:#91e7ff;margin-left:10px}
footer{bottom:22px;left:24px;right:24px;justify-content:space-between;flex-wrap:wrap}
footer small{padding:10px 16px}
nav{padding:5px;gap:0}
nav button{background:none;border:0;box-shadow:none;backdrop-filter:none;border-radius:13px}
.guide{z-index:4;left:50%;top:50%;transform:translate(-50%,-50%);padding:24px;width:min(380px,93vw)}
.guide b{display:block;font-size:20px;margin-bottom:18px}
.pad{display:none;grid-template-columns:repeat(3,1fr);gap:4px;bottom:90px;left:15px}
.pad button{padding:10px;width:52px;height:48px;font-size:13px}
@media(pointer:coarse),(max-width:760px){.pad{display:grid}footer small,header span{display:none}header{left:10px;right:10px;top:10px;gap:4px}header div,button{padding:9px;font-size:12px}strong{font-size:16px}aside{right:10px;top:64px}aside canvas{width:80px}.zone{top:64px;left:10px;font-size:12px;padding:9px}footer{left:10px;bottom:12px;right:10px}nav{width:100%;justify-content:space-evenly}}
@media(max-height:480px){aside{display:none}.pad{bottom:65px}.zone{top:60px}}
</style>
