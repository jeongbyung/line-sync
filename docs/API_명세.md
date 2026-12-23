# LineSync API 명세

- 기본 주소: `/api/`
- 인증: `Authorization: Token <token>` (회원가입·로그인 제외 전부 필요). 토큰이 없으면 401.
- 목록 API는 `?page=N`으로 50건씩 나눠 받습니다. 응답: `{count, page, pages, results}`
- 오류 응답: `{"detail": "..."}` — 400 잘못된 입력, 403 권한 없음, 404 없음, 409 현재 상태에서 불가, 503 외부 키·자료 없음

## 계정

| 메서드 | 주소 | 설명 | 응답 |
| --- | --- | --- | --- |
| POST | `/accounts/signup/` | 회원가입 `{username, password, display_name, role: "production" \| "quality"}` | 201 `{token, user}` |
| POST | `/accounts/login/` | 로그인 | 200 `{token, user}` |
| POST | `/accounts/logout/` | 토큰 삭제 | 204 |
| GET | `/accounts/me/` | 내 정보 (`role`, `role_label`, `can`: 할 수 있는 역할 목록) | 200 |
| PATCH | `/accounts/me/` | 역할이 없는 예전 계정이 `{role}`을 한 번 선택 | 200, 이미 있으면 409 |
| GET | `/users/<username>/` | 프로필: 작성 글, 팔로워·팔로잉 수, 관심 항목 | 200 |
| POST / DELETE | `/users/<username>/followers/` | 팔로우 / 취소 | 201 / 204, 자기 자신은 400 |

### 역할별 권한 (F01)

| 역할 | 할 수 있는 일 | API |
| --- | --- | --- |
| 생산 관리자 `production` | 투입 계획 등록, 공급 요청 생성, 우선순위 조정, 배차, AMR 고장 조치 | `POST /work-orders/`, `POST /supply-tasks/`, `PATCH /supply-tasks/<id>/`, `POST /dispatches/` |
| 품질 담당자 `quality` | 재검토 사유·조치 기록 | `POST /work-orders/<code>/notes/` (`category`가 `review`·`action`) |

역할이 맞지 않으면 403입니다. 조회, 메모, 교대 인계는 로그인한 사용자 누구나, 관리자(`is_staff`)는 모두 할 수 있습니다. 설비 이벤트 API는 시뮬레이션 브리지가 쓰므로 역할을 확인하지 않습니다.

## 교대 현황 · 추천

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/dashboard/` | KPI, AMR 상태, 개인화된 '먼저 확인할 작업', 실데이터 건수 |
| GET | `/recommendations/` | 공급 지연 위험 + 체결 재검토를 한 점수로 합친 추천 (내 관심 항목 +1.0) |
| GET | `/recommendations/supply-risk/` | 납기 여유가 작은 공급 요청 순 |
| GET | `/recommendations/fastening-review/` | 기준 곡선 편차가 큰 체결 순, DTW 최근접 불량 유형 포함 |
| GET / POST | `/me/interests/` | 내 관심 항목 목록 / 추가 `{kind: "part" \| "defect", value}` |
| DELETE | `/me/interests/<id>/` | 관심 항목 삭제 (204) |

## AMR 공급

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/supply-tasks/` | 공급 요청 목록 (납기 여유 순, 위험도 포함) |
| POST | `/supply-tasks/` | 작업지시에서 공급 요청 자동 생성. 새로 만들면 201, 없으면 200 |
| GET | `/supply-tasks/<id>/` | 상세 + 이벤트 타임라인 |
| PATCH | `/supply-tasks/<id>/` | `{priority_boost}` 변경. 대기 상태가 아니면 409 |
| GET | `/supply-tasks/<id>/events/` | 이벤트 목록 |
| POST | `/supply-tasks/<id>/events/` | 이벤트 기록 `{event_type, amr_id, source, payload}`. `event_type`이 없으면 MOCK 다음 단계 진행 (더 없으면 409) |
| POST | `/dispatches/` | 빈 AMR에 가장 급한 요청 1건 배차. 빈 AMR·대기 요청이 없으면 409 |

## AMR 고장 대응

시뮬레이션이 고장을 등록하고, 관제자가 만든 조치를 가져가 실행한 뒤 결과를 돌려줍니다. 웹은 시뮬레이션 PC에 접속하지 않습니다. 시간(초)은 모두 공장(시뮬레이션) 시간입니다.

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/incidents/` | 고장 목록, 최근 100건. `?status=active`면 안 끝난 것만 |
| POST | `/incidents/` | 고장 등록 `{sim_key, line, amr_id, code, title, level, loaded}`. `sim-bridge` 계정만. 같은 `sim_key`면 새로 만들지 않고 200 |
| GET | `/incidents/summary/` | 평균 정지 시간, 첫 조치까지 시간, 조치 없이 지나간 건수, 복구 방법별 집계 |
| GET / PATCH | `/incidents/<id>/` | 상세 / 단계·정지 시간·복구 갱신 (`sim-bridge` 계정만) |
| POST | `/incidents/<id>/actions/` | 조치 지시 `{kind: "retry" \| "dispatch"}`. 생산 관리자만. 이미 끝났거나 조치 중이거나 시뮬레이션이 꺼져 있으면 409 |
| GET | `/incident-actions/?status=PENDING` | 시뮬레이션이 가져갈 조치 |
| PATCH | `/incident-actions/<id>/` | 실행 결과 `{status, detail}`. `sim-bridge` 계정만 |
| GET / POST | `/sim/faults/` | 시연용 고장 요청 `{line, code: "path" \| "drive"}`. 등록은 생산 관리자만, 30초 뒤 사라짐 |

## 시뮬레이션 2D 지도

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/sim/layout/` | 공장 레이아웃(노드·통로·셀·창고). 시뮬레이션이 아직 안 보냈으면 404 |
| POST | `/sim/layout/` | 레이아웃 등록. `sim-bridge` 계정만 (그 외 403) |
| GET | `/sim/state/` | AMR 위치·자세·단계·작업·차량, 셀 상태(만드는 차량, 조립·보류 대수, 나사 잔량 `screws`), `online`(3초 안에 받았는지), `age_sec` |
| POST | `/sim/state/` | 실시간 상태 (0.5초마다). `sim-bridge` 계정만, 204 |
| GET | `/sim/stream/` | Isaac Sim 화면을 송출 중인지 (`live`, `session`) |
| POST | `/sim/stream/` | 송출 중 보고(1초마다)와 시청 요청 받아 가기. `sim-bridge` 계정만 |
| POST | `/sim/stream/offers/` | 시청 요청(WebRTC offer) 등록. 송출 중이 아니면 409 |
| GET | `/sim/stream/offers/<id>/` | 송출 PC의 답(answer). 요청한 본인만, 만료되면 404 |
| POST | `/sim/stream/offers/<id>/` | 답(answer) 등록. `sim-bridge` 계정만, 204 |

## 작업지시 · 추적

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/work-orders/` | 작업지시 목록 (투입 순서) |
| POST | `/work-orders/` | 차량 투입 계획 등록 `{vehicle_no, car_type, planned_at, sequence?}`. 작업지시 번호·투입 순서는 비우면 다음 번호. 중복 차량·지난 시각은 400 |
| GET | `/work-orders/<code>/` | 상세: 공급·체결·이벤트·조치 메모 |
| POST | `/work-orders/<code>/events/` | `AT_STATION`, `FASTENED` 이벤트 (Isaac Sim 연동). `FASTENED`면 체결 결과를 만들고 판정한다. 품번 불일치 대기 중이면 409 |
| GET / POST | `/work-orders/<code>/notes/` | 조치 메모 |
| GET | `/work-orders/<code>/similar-fastenings/` | 기준 곡선 비교 + DTW 유사 과거 불량 3건 + `past_actions`(비슷한 차량의 당시 재검토 사유·조치, 최대 3대). 자료가 없으면 503 |
| GET | `/trace/?q=<차량번호 또는 로트번호>` | 차량 → 로트, 로트 → 차량 추적. 빈 검색어 400, 없으면 404 |

## 실데이터

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/kit-jobs/?shift=&late=&min_queue=` | MoRoOp 키트 공급 job 1,038건 |
| GET | `/kit-jobs/summary/` | 교대별·대기열별 지연율, 모델 검증 지표 |
| GET | `/screw-runs/?defect_class=&condition=&flagged=` | PyScrew 체결 기록 5,000건 |
| GET | `/screw-runs/<id>/` | 체결 상세 + 기준 곡선 비교 + 유사 불량 |
| GET | `/defect-classes/` | 불량 유형 25종의 곡선 재검토율 vs 체결기 NOK율 |

## 외부 API

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/videos/?topic=wheel\|sensor\|power\|all` | AMR 고장 증상별 조치 영상. YouTube Data API v3로 AMR 제조사 MiR 채널에서 검색 (10분 캐시). 없는 주제 400, 키가 없으면 503, 호출 실패 502 |

## 교대 인계 커뮤니티

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/handovers/?author=&following=true` | 글 목록 (작성자별, 팔로우한 사람만) |
| POST | `/handovers/` | 글 작성 (201) |
| GET / PATCH / DELETE | `/handovers/<id>/` | 상세 / 수정 / 삭제. 작성자가 아니면 403 |
| GET / POST | `/handovers/<id>/comments/` | 댓글 목록 / 작성 |
| DELETE | `/handovers/<id>/comments/<comment_id>/` | 댓글 삭제 (작성자만) |
| POST / DELETE | `/handovers/<id>/likes/` | 좋아요 / 취소 |
| POST | `/ai-reports/` | GMS AI 인계 리포트 생성. 실패 시 규칙 기반 리포트 |
