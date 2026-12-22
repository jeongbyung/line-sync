// public/linesync/ 아래 이미지 경로 모음. 화면마다 파일 이름을 직접 쓰지 않도록 여기서만 정한다.
const BASE = `${import.meta.env.BASE_URL}linesync`

// 대시보드가 주는 AMR 상태 이름 → 아이콘 파일
const AMR_ICON = { '대기': 'idle', '운반 중': 'moving', 'AMR 도착': 'waiting' }
export function amrIcon(statusLabel) {
  return `${BASE}/amr/${AMR_ICON[statusLabel] || 'idle'}.svg`
}

// 시연 계정 → 아바타. 목록에 없는 사용자는 이름 첫 글자로 그린다(UserAvatar.vue)
const AVATAR = {
  jeonghun: 'jeonghun', byeonggwan: 'byeonggwan', quality01: 'quality',
  night_lead: 'assembly', 'sim-bridge': 'logistics', admin: 'admin',
}
export function avatarUrl(username) {
  return AVATAR[username] ? `${BASE}/avatars/${AVATAR[username]}.svg` : null
}

// 도어 모듈만 그림이 있다(생성형 AI 컨셉 렌더의 축소판). 트림 등 나머지는 null
const PART = { 'DM-A01': 'dm-a01', 'DM-B01': 'dm-b01' }
export function partImage(partNo) {
  return PART[partNo] ? `${BASE}/parts/${PART[partNo]}.jpg` : null
}

export const EMPTY = {
  events: `${BASE}/empty/empty-events.svg`,
  supply: `${BASE}/empty/empty-supply.svg`,
  review: `${BASE}/empty/empty-review.svg`,
}
export const BRAND_MARK = `${BASE}/brand/mark-dark.svg`
export const LINE_DIAGRAM = `${BASE}/diagrams/three-line-dark.svg`
export const NAV_ICON = {
  plan: `${BASE}/icons/plan.svg`, map: `${BASE}/icons/map.svg`,
  overview: `${BASE}/icons/warehouse.svg`, supply: `${BASE}/amr/moving.svg`, kitJobs: `${BASE}/icons/conveyor.svg`,
  quality: `${BASE}/icons/shield-check.svg`, trace: `${BASE}/icons/tray.svg`, incident: `${BASE}/icons/alert.svg`, handover: `${BASE}/icons/torque-wrench.svg`,
}
export const BRAND_LOGO = `${BASE}/brand/logo-dark.svg`
export const HERO = `${BASE}/cell-hero.jpg`
