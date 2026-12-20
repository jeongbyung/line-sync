# CellSync — AMR 연동 의장 셀 교대 관제 서비스

AMR이 부품을 셀로 가져오고, 컨베이어로 넘겨받은 부품을 로봇이 체결하는 의장 셀을 가상으로 시운전하는 웹 서비스입니다.
공급 지연을 미리 예측해 배차 우선순위를 정하고, 체결 파형이 기준과 다른 차량을 찾아 비슷한 과거 불량을 보여주며, 교대가 바뀔 때 AI가 인계서를 정리합니다.

- 팀: SSAFY 16기 광주 2반 9조
- 기술: Django 5.2 · DRF · SQLite / Vue 3 · Vite · Pinia · Bootstrap 5.3 / scikit-learn / GMS(OpenAI 호환) · YouTube Data API v3
- 실행 방법: [docs/실행_가이드.md](docs/실행_가이드.md) · API: [docs/API_명세.md](docs/API_명세.md) · Git 작업: [docs/Git_작업_가이드.md](docs/Git_작업_가이드.md)

---

## A. 팀원 정보 및 업무 분담

| 이름 | 역할 | 담당 |
| --- | --- | --- |
| 김정훈 | PM · 웹 | Django/DRF 백엔드, Vue 화면, 공급 지연 예측 모델(MoRoOp), 추천, 체결 이상 탐지·DTW 유사 사례(PyScrew), GMS AI 인계 리포트, YouTube 연동, README·발표 |
| 김병관 | 시뮬레이션 | Isaac Sim 셀 모델, Open-RMF·ROS 2 AMR 운영, rclpy 브리지, SimPy 공정 시뮬레이션 |

웹과 시뮬레이션은 이벤트 API(`/api/supply-tasks/<id>/events/`, `/api/work-orders/<code>/events/`) 하나로 연결했습니다. 시뮬레이션이 꺼져 있어도 웹 쪽 mock 어댑터가 같은 이벤트를 만들어 시연할 수 있습니다.

## B. 목표 서비스 및 실제 구현 정도

| 목표 | 구현 | 비고 |
| --- | --- | --- |
| 공급 요청 자동 생성과 납기 여유 순 배차 | 완료 | 빈 AMR마다 가장 급한 요청 1건만 RMF로 보냄 |
| 리드타임 예측 모델로 지연 위험 판단 | 완료 | MoRoOp 실데이터, 교대 단위 교차검증 |
| 체결 파형 기준 곡선 비교와 유사 과거 불량 | 완료 | PyScrew 실데이터 5,000건, DTW |
| 차량 ↔ 로트 추적 | 완료 | |
| 교대 인계 커뮤니티 (글·댓글·좋아요·팔로우) | 완료 | |
| 개인화 추천 (관심 부품·불량 유형) | 완료 | |
| GMS AI 인계 리포트 (사용 전/후 비교) | 완료 | 키가 없으면 규칙 기반 리포트 |
| 작업 표준 영상 추천 (YouTube) | 완료 | `YOUTUBE_API_KEY` 필요 |
| Isaac Sim · Open-RMF 실시간 연동 | 진행 중 | 웹 쪽 이벤트 API와 mock 어댑터 완료, 브리지는 김병관 담당 |
| 배포 | 하지 않음 | 선택 사항 |

페이지: 로그인, 회원가입, 교대 현황, AMR 공급 목록·상세, 공급 이력, 체결 이력·상세, 작업지시 상세, 차량·로트 추적, 교대 인계 목록·작성·상세, 프로필 (14개)

## C. 데이터베이스 모델링 (ERD)

```mermaid
erDiagram
    USER ||--o{ HANDOVER : writes
    USER ||--o{ HANDOVER_COMMENT : writes
    USER }o--o{ HANDOVER : likes
    USER ||--o{ FOLLOW : follower
    USER ||--o{ FOLLOW : following
    USER ||--o{ INTEREST : has
    USER ||--o{ ACTION_NOTE : writes
    HANDOVER ||--o{ HANDOVER_COMMENT : has
    PART ||--o{ LOT : received_as
    PART ||--o{ SUPPLY_TASK : supplied
    LOT |o--o{ SUPPLY_TASK : picked_from
    WORK_ORDER ||--o{ SUPPLY_TASK : needs
    WORK_ORDER ||--o| FASTENING_RESULT : fastened
    WORK_ORDER ||--o{ EQUIPMENT_EVENT : logs
    SUPPLY_TASK ||--o{ EQUIPMENT_EVENT : logs
    WORK_ORDER ||--o{ ACTION_NOTE : has
    LOT ||--o{ FASTENING_RESULT : used_in
    SCREW_RUN |o--o{ FASTENING_RESULT : waveform

    WORK_ORDER {
        string code PK
        string vehicle_no
        string car_type
        datetime planned_at
        string status
        string hold_reason
    }
    SUPPLY_TASK {
        int id PK
        datetime required_at
        float predicted_travel_sec
        string prediction_source
        string amr_id
        string status
        int priority_boost
    }
    EQUIPMENT_EVENT {
        int id PK
        string event_type
        string source
        json payload
        datetime occurred_at
    }
    FASTENING_RESULT {
        int id PK
        float final_torque
        float max_deviation
        string judgement
        json curve
    }
    PART {
        string part_no PK
        string name
        string car_type
    }
    LOT {
        string lot_no PK
        int quantity
    }
    HANDOVER {
        int id PK
        string shift
        string title
        text memo
        json ai_report
    }
    INTEREST {
        int id PK
        string kind
        string value
    }
    KIT_SUPPLY_JOB {
        string job_id PK
        string shift
        string kit_id
        int queue_len
        float lead_sec
        bool late
    }
    SCREW_RUN {
        string run_id PK
        string defect_class
        string condition
        string controller_result
        float max_deviation
        json curve
    }
```

![ERD](docs/images/erd.png)

- `KIT_SUPPLY_JOB`(MoRoOp)은 예측 모델의 학습·검증 데이터이고, `SCREW_RUN`(PyScrew)은 기준 곡선과 유사 사례 검색 대상입니다.
- 시연 차량의 체결 결과는 `FASTENING_RESULT.screw_run`으로 실제 PyScrew 파형을 가리킵니다.

## D. 추천 알고리즘

### 1) 공급 지연 위험 (예측 모델 + 규칙)

1. **예측**: MoRoOp 키트 공급 job으로 '요청 → 완료' 리드타임을 예측합니다. 특징은 시각(hour), 요청 시점 대기열(queue_len), 구성품 수(payload_qty)이고, 모델은 `GradientBoostingRegressor`(절대오차 손실)입니다.
2. **검증**: 같은 교대 데이터가 학습과 검증에 섞이지 않게 교대 단위 9-fold `GroupKFold`로 나눴습니다.

   | 지표 | 기준선(중앙값) | 모델 |
   | --- | --- | --- |
   | 리드타임 MAE | 119.3초 | **80.8초 (−32.3%)** |
   | 납기 지연 재현율 | 0% | **85%** |
   | 납기 지연 F1 | 0 | **0.832** |

   실행 시간만 예측하면 기준선과 같았습니다(15.5초 vs 15.5초). 지연의 원인은 '앞에 쌓인 작업'이었기 때문에(대기열 0건 지연율 3%, 1건 60%, 2건 이상 100%) 목표를 리드타임으로 바꿨습니다.
3. **납기 여유** = 필요 시각 − 예상 도착 시각. 배차 전에는 `요청 시각 + 예측 리드타임`, 배차 후에는 `배차 시각 + RMF가 알려준 남은 운반 시간`을 씁니다. 0 미만이면 '위험', 5분 미만이면 '주의'입니다.

### 2) 체결 재검토 (기준 곡선 + DTW)

1. PyScrew 정상 대조군 파형의 회전각을 0~1로 맞춰 100점으로 나눈 뒤, 점마다 중앙값을 기준 곡선으로 씁니다.
2. 새 체결의 기준 곡선 대비 최대 편차가 **0.351 Nm**(정상 대조군 99백분위수)를 넘으면 재검토합니다.
   - 불량 조건 파형의 재검토율 32.9%, 체결기 NOK 23.0%, 정상 오경보 4.4%
   - 체결기는 OK로 통과시켰지만 곡선으로는 잡은 유형: '다른 재질 부품' 100% vs NOK 0%
3. **유사 과거 불량**: 유클리드 거리로 후보 40건을 고른 뒤 DTW(Sakoe-Chiba 창 10)로 다시 정렬해 3건을 보여줍니다. 같은 파형은 제외합니다.

### 3) 개인화 통합 추천 ('지금 먼저 확인할 작업')

```
공급 위험   = 위험도(위험 3, 주의 2) + max(0, −납기 여유초 / 600)      # 여유 −10분이면 +1
체결 재검토 = 위험도 + min(최대 편차 / (재검토 기준 × 1.5), 2) / 2      # 최대 +1
체결 대기   = 3.5 (품번 불일치로 멈춘 차량은 항상 상위)
관심 가산   = +1.0 (공급 부품이 내 관심 부품이거나, 유사 과거 불량이 내 관심 불량 유형이면)
```

모든 후보를 점수 순으로 정렬해 상위 5건을 보여줍니다.

- 사용자는 프로필이나 체결 상세에서 관심 부품·불량 유형을 등록합니다.
- 추천 항목마다 근거 배지(납기 여유, 예측 리드타임, 대기열, 유사 불량, '내 관심 부품')를 함께 보여줘 왜 추천됐는지 알 수 있게 했습니다.
- 작업지시 상세에서는 그 차량 파형과 비슷한 과거 불량, 그 불량 유형의 작업 표준 영상(YouTube)을 함께 추천합니다.

## E. 핵심 기능

| 화면 | 기능 |
| --- | --- |
| 교대 현황 | 진행 중 작업, 공급 지연 위험, 체결 재검토·대기 KPI, AMR 상태, 개인화 추천 목록 (5초마다 갱신) |
| AMR 공급 | 공급 요청 자동 생성, 납기 여유 순 목록, 우선순위 올리기, 빈 AMR 배차, 이벤트 타임라인 |
| 공급 이력 | MoRoOp 실데이터 1,038건, 대기열별 지연율, 모델 검증 결과, 교대·지연·대기열 필터 |
| 체결 이력 | PyScrew 실데이터 5,000건, 불량 유형별 곡선 재검토율 vs 체결기 NOK, 파형 비교, 관심 등록 |
| 작업지시 상세 | 체결 대기 사유(품번 불일치), 기준 곡선 비교, DTW 유사 불량, 작업 표준 영상, 조치 메모 |
| 차량·로트 추적 | 차량번호 ↔ 로트번호 양방향 추적 |
| 교대 인계 | 글·댓글 CRUD, 좋아요, 팔로우한 사람 글만 보기, AI 인계 리포트 |
| 프로필 | 작성 글, 팔로워·팔로잉, 관심 항목 관리 |

## F. 생성형 AI 활용

### 서비스 안 (심화: GMS)

교대 인계서 작성 화면에서 DB의 공급 위험·체결 재검토·대기 건과 작성자 메모를 모아 GMS(`gpt-5-nano`)에 보내고, 다음 교대용 인계서를 JSON으로 받습니다.

- **예측은 모델, 설명은 LLM**: 수치 계산은 서버가 하고 LLM은 정리만 합니다.
- **근거 검증**: 모든 항목에 근거 ID(작업지시·공급 작업·로트)를 넣게 하고, 입력에 없는 ID를 쓴 항목은 서버가 지웁니다.
- **실패 대비**: 키가 없거나 응답이 실패하면 같은 형식의 규칙 기반 리포트로 대신합니다.
- **사용 전/후 비교**: 화면 토글로 규칙 기반 나열과 AI 정리본을 비교할 수 있습니다.
- 프롬프트와 수정 이력: `backend/cell/prompts.py` · 자세한 설명: [docs/AI_기능.md](docs/AI_기능.md)

### 개발 과정

<!-- TODO(정훈): 실제로 쓴 도구와 방식을 직접 확인해서 적어 주세요. -->
- 코드 초안 작성, 데이터 전처리 스크립트, 테스트 코드 작성에 생성형 AI(Claude)를 보조로 사용했습니다.
- 생성된 코드는 테스트(28개)와 실제 실행으로 확인한 뒤 반영했습니다. 예를 들어 처음 만든 실행 시간 예측 모델이 기준선보다 나아지지 않는 것을 확인하고, 데이터를 다시 살펴 목표를 리드타임으로 바꿨습니다.

## G. 서비스 URL

배포하지 않았습니다. 로컬 실행 방법은 [docs/실행_가이드.md](docs/실행_가이드.md)를 참고하세요.

## H. 기타

### 데이터 출처와 구성

| 데이터 | 출처 | 건수 | 용도 |
| --- | --- | --- | --- |
| MoRoOp v1.1.0 | KTH IPU Lab, Zenodo (CC BY 4.0) | 키트 공급 job 1,038건 | 리드타임 예측 학습·검증, 공급 이력 화면 |
| PyScrew s04 | West & Deuse, Zenodo (CC BY 4.0) | 체결 5,000건 (25개 조건) | 기준 곡선, 재검토 기준, 유사 불량 검색 |
| 커뮤니티 예시 | 팀이 작성 | 사용자 4명, 글 6, 댓글 8 등 27건 | 커뮤니티 화면 초기 데이터 |
| 시연 시나리오 | `seed_demo` 명령으로 생성 | 작업지시 13건 등 | 셀 라인 시연용 |

- 실데이터 6,038건은 `loaddata`로 바로 넣을 수 있는 fixture입니다 (`backend/cell/fixtures/`).
- 작업지시·공급 요청·로트는 실제 공장 자료를 구할 수 없어 시연용으로 만든 **합성 데이터**입니다. 합성 데이터는 화면 흐름을 보여주는 데만 쓰고, 모델 학습과 기준값 산정에는 실데이터만 썼습니다.
- 원본 zip은 용량 때문에 저장소에서 뺐고, 다시 만드는 방법은 실행 가이드에 있습니다.

### Git 운영 원칙

- **브랜치 (GitHub Flow)**: `master`는 항상 실행 가능한 상태로 둡니다. 기능마다 `feature/<기능>`, 버그는 `fix/<내용>` 브랜치를 만들고, 동작을 확인한 뒤 Merge Request로 합칩니다.
  - 예: `feature/supply-dispatch`, `feature/screw-dtw`, `feature/community-follow`, `feature/rmf-bridge`
- **커밋 메시지**: `타입: 내용` 형식 (`feat`, `fix`, `docs`, `refactor`, `test`, `chore`)
  - 예: `feat: 납기 여유 순 배차 API 추가`, `fix: 같은 파형이 유사 사례에 나오는 문제 수정`
- **커밋 시점**: 기능 하나가 동작하고 테스트가 통과했을 때
- `.env`, `db.sqlite3`, `node_modules`, 원본 데이터 zip은 커밋하지 않습니다.
- 여러 컴퓨터에서 이어서 작업하는 방법: [docs/Git_작업_가이드.md](docs/Git_작업_가이드.md)

<!-- TODO(정훈·병관): GitLab 커밋 내역 스크린샷과 브랜치 목록을 아래에 넣어 주세요. -->
<!-- ![commits](docs/images/commits.png) -->

### 실행 화면

| 교대 현황 | 공급 이력 |
| --- | --- |
| ![](docs/images/dash.png) | ![](docs/images/kitjobs.png) |
| **체결 상세** | **교대 인계 상세** |
| ![](docs/images/screwrun_detail.png) | ![](docs/images/handover4.png) |

### 배운 점과 어려웠던 점

<!-- TODO(정훈·병관): 단계별로 배운 것, 어려웠던 부분, 느낀 점을 직접 적어 주세요. 아래는 개발 중 실제로 있었던 일입니다. -->
- 처음 만든 운반 시간 예측 모델이 기준선과 같은 성능이었습니다. 데이터를 다시 보니 지연은 이동보다 대기열에서 생겨서, 예측 목표를 리드타임으로 바꾸자 MAE가 32% 줄었습니다.
- 요청 시점 대기열 값이 모두 0으로 나오는 문제가 있었는데, 키트 공급뿐 아니라 충전·빈 박스 작업까지 포함해 계산하도록 고쳤습니다.
- DTW 유사 사례 검색에서 자기 자신이 거리 0으로 1등에 나오는 문제를 발견해 같은 파형을 제외했습니다.
- 5,000건 전체에 DTW를 돌리면 느려서, 유클리드 거리로 후보를 먼저 줄인 뒤 DTW로 다시 정렬했습니다.
