// 화면 표시용 포맷 함수
export const hm = (v) => (v ? new Date(v).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' }) : '-')
export const hms = (v) => (v ? new Date(v).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '-')
export const dt = (v) => (v ? new Date(v).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '-')
export const min = (sec) => (sec == null ? '-' : `${(sec / 60).toFixed(1)}분`)
export const EVENT_LABEL = {
  SUPPLY_REQUESTED: '공급 요청 생성',
  LINESIDE_USED: '공정 앞 재고 사용',
  DISPATCHED: '배차 · 운반 시작',
  AMR_ARRIVED: 'AMR 도착',
  HANDOVER_DONE: '컨베이어 인계 완료',
  AT_STATION: '체결 위치 도착',
  FASTENED: '체결 완료',
}
// 예상 시간 출처: model = MoRoOp 학습 모델, rmf = 시뮬레이션 관제가 보고한 예상 시간, fallback = 대체값
export const SOURCE_LABEL = { model: 'MoRoOp 학습 모델', rmf: '관제 보고', fallback: '대체값' }
