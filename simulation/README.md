# simulation — 다중 AMR 관제와 Isaac Sim 디지털 트윈

담당: 김병관 · 웹과의 연동 규약: [../docs/시뮬레이션_연동.md](../docs/시뮬레이션_연동.md)

지금 시연하는 공장은 **3라인 지그 AGV 공장**입니다 → [실행 방법과 구성](#3라인-지그-agv-공장-isaac_linepy). 아래 셀 5개 공장(`isaac_factory.py`)은 그 전 단계입니다. KPI는 [3차 실험](docs/KPI_3차실험.md)이 지금 공장, 1·2차가 이전 공장의 결과입니다.

![3라인 공장](../docs/images/line_overview.jpg)

## feasibility/ — Isaac Sim 실행 가능성 테스트

본 개발 전에 이 PC(Isaac Sim 6.1, ROS 2 Jazzy, RTX 5090)에서 필요한 기능이 동작하는지 확인한 스크립트입니다.
실행: `~/env_isaacsim/bin/python feasibility/<파일>.py` (ROS 2가 필요한 것은 먼저 `source /opt/ros/jazzy/setup.bash`)

| 파일 | 확인한 것 | 결과 |
| --- | --- | --- |
| 01_boot.py | headless 부팅, 클라우드 에셋 루트 | 6.4초 부팅 |
| 02_assets.py, 02b_ls.py | AMR·로봇팔·컨베이어·환경 에셋 목록 | iw_hub, UR10e, 컨베이어 49종 확인 |
| 03_scene.py | AMR 주행, 로봇팔 관절 제어 | 4초 1.9m 주행, 관절 오차 0 |
| 04_conveyor_ros.py | 컨베이어 표면 속도, ROS 2 /clock·/odom | 상자 2.6m 이송, /clock 326Hz |
| 05_gripper_probe.py | UR10e 그리퍼 variant, IK 솔버 | Robotiq 2F-85, Lula IK 지원 |
| 06_pick_place.py | 상자 집어 옮기기 | 위치 오차 1mm (끝단 오프셋 0.155m로 보정) |
| 07_demo_gui.py | GUI 데모 (팔·AMR·컨베이어 동시) | 모니터 연결 상태에서 정상 |
| 08_calib_iwhub.py | iw_hub 바퀴 반지름·간격 실측 | r=0.0795m, track=0.6245m |

## factory_twin/ — 관제 코어 (ROS·Isaac 의존 없음)

| 모듈 | 내용 |
| --- | --- |
| graph.py | 경로 그래프(양방향·일방통행 간선), 다익스트라 |
| traffic.py | 노드 예약 + 구역 예약(교착 예방), wait-for 그래프 사이클 감지(교착 감지) |
| orchestrator.py | 배정 → 경로 → 예약 → 이동 → 인터록 → 복귀, 교착 해소(우회·회피), 스테이션 접근 제어 |
| dispatcher.py | 작업 선택(EDD/FIFO) × AMR 선택(최근접/임의) |
| interlock.py | AMR↔스테이션 핸드셰이크 (SEMI E84의 신호 순서를 본뜬 모델. TA1~TA3은 자체 타임아웃이라 표준의 정의와 다름, 집기 실패 재시도, 알람·복구) |
| fleet.py | 로봇 인터페이스(goto/arrived) + 가짜 AMR |
| scenario.py / run_fake.py | 작업 생성, KPI 실험 |

```bash
cd simulation
python3 -m pytest -q tests                                  # 테스트
python3 run_fake.py --layout cell cell_loop --amr 2 3 --hours 2 --rate 150 --seeds 3 --buffer both
```

## 공장 규모: 도어 탈거장 · 모듈 창고 · 소모품 창고 · 조립 셀 5 · 도어 장착장 · 충전소 · AMR 20대

| 모듈 | 내용 |
| --- | --- |
| layoutgen.py | 레이아웃 생성기. 반시계 일방통행 순환로 + 셀 사이 연결로(북/남 번갈아), 모든 도크는 드라이브스루 |
| production.py | 직렬 조립 라인: 부품 공급(창고→셀), 반제품(셀→셀), 완성품(셀5→완성품 창고), 빈 상자 회수, 긴급 |
| factory_sim.py | 공장 시나리오 실행과 KPI (완성품/h, 운반/h, 정시율, AMR 가동률, 셀 가공·부품 대기·막힘 비율) |
| supply.py | 2차 실험: 목표 택트로 도는 셀 + 공급 방식 4가지 (칸반, JIS 순차, JIS 예측 호출 + 재정렬 버퍼, 키팅) |
| orchestrator.py | 배터리·충전, 도크 중복 배정 금지, 도착 도크 과밀 제한, 막힌 도크 앞 순환(본선 정지 금지) |
| viz_live.py | 2D 실시간 시각화 (`--layout factory5 --amr 20 --speed 6`) |

```bash
python3 -m factory_twin.layoutgen                       # layouts/factory5.json 생성
python3 viz_live.py --layout factory5 --amr 20 --speed 6
```

### 공장 규모에서 찾아 고친 문제

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| 완성품 0~5개/h, 셀1 출구 막힘 80% | 같은 픽업 도크에 한 라운드에서 두 대 배정 → 한 대가 본선 위에서 대기 → 본선 정체로 순환 대기(교착 감지에 안 잡힘) | 도크 중복 배정 금지, 본선에서 막힌 도크 앞이면 한 바퀴 순환 |
| 셀2 반제품 부족 | 도착 도크 과밀 제한(2대)에 부품 운반이 항상 걸려 반제품이 계속 밀림 | 우선순위 긴급 2 > 반제품·완성품 1 > 부품 0, 제한 3대 |
| 셀1 막힘 66% | 반제품을 실은 AMR이 목적지가 빌 때까지 픽업 도크를 점유 | 버퍼 없는 도크에서는 일단 출발, 도착 시 막히면 순환 |
| 출구 재고 과대 계산 | 운반 완료 시점에 출구 재고를 줄임 | 실어 가는 순간(LOADED) 줄임 |

### 연결로 방향 실험 (AMR 20대, 1시간, 시드 3개 평균)

| 연결로 | 완성품/h | 운반/h | 평균 리드타임(s) | 정시율 | AMR 가동률 |
| --- | --- | --- | --- | --- | --- |
| 북/남 번갈아 (채택) | **19.0** | 310 | 161 | 89.6% | 63% |
| 모두 북쪽 | 16.3 | 285 | 197 | 80.7% | 68% |
| 모두 남쪽 | 13.7 | 198 | 192 | 81.4% | 50% |

## Isaac Sim 연동 (진행 중)

| 파일 | 내용 |
| --- | --- |
| factory_twin/isaac/amr.py | IsaacAMR: 같은 로봇 인터페이스를 iw_hub 차동 구동으로 구현 (제자리 회전 + 방향 보정 직진) |
| factory_twin/isaac/scene.py | 레이아웃 JSON으로 셀 씬 자동 생성 (차선·노드·스테이션·픽업·AMR) |
| factory_twin/isaac/ros.py | ROS 2 /clock, /amrN/odom 발행 (OmniGraph) |
| isaac_run.py | 관제 코어로 Isaac AMR 구동, headless 스냅샷, `--ros` |

```bash
~/env_isaacsim/bin/python isaac_run.py --headless --duration 240 --snap-every 60
source /opt/ros/jazzy/setup.bash && ~/env_isaacsim/bin/python isaac_run.py --headless --ros --duration 90
```

현재 확인된 것 (cell_loop 레이아웃, AMR 3대, 시뮬레이션 240초): 배차→픽업→버퍼 대기→스테이션→인계 전 과정 동작,
교착 0회, 로봇 중심 간 최소 거리 1.91m, ROS 2 /amr1~3/odom·/clock 발행.
다음: 공장 규모(factory5) 씬, 창고 건물·소품, 부드러운 주행, 안전 스캐너 감속·정지, 지게차 횡단.

## Isaac Sim 공장 디지털 트윈 (셀 5 · 창고 3 · AMR 20대 · 지게차)

```bash
~/env_isaacsim/bin/python isaac_factory.py --speed 2                     # GUI (모니터 필요), 2배속
~/env_isaacsim/bin/python isaac_factory.py --headless --duration 300 --snap-every 100
~/env_isaacsim/bin/python isaac_factory.py --web --speed 2   # 웹(LineSync) 연동
```

주요 옵션: `--floor epoxy|tile`(기본 매끈한 에폭시 바닥), `--view inside|overview|cell`, `--no-roof`, `--no-pose-buffer`(비교용, 시각 모델 자세를 매 스텝 바로 씀).

| 구성 | 내용 |
| --- | --- |
| factory_twin/isaac/factory_scene.py | 레이아웃 JSON → 공장 건물(바닥·벽·기둥), 본선 노란 경계선·진행 방향 화살표, 창고 랙·크레이트, 셀(펜스·컨베이어 라인·이송 로봇팔·조립 로봇 2대), 완성품 팔레트, 충전기, 지게차, AMR 20대 |
| factory_twin/isaac/amr.py | 이어 달리기(다음 칸 미리 예약 → 곡선 주행), 가감속 제한, 안전 스캐너(정지 1.2m·감속 2.6m) |
| factory_twin/forklift.py | 관제 밖 유인 지게차: 위치 추적으로 주변 도로 칸 점유, AMR이 잡은 칸이면 양보 |
| orchestrator.py | 다음 칸 미리 예약(lookahead), 관제 밖 장애물이 잡은 칸을 기다리면 2초 뒤 우회 |
| isaac_factory.py | 생산 흐름 + 관제 + 물리 + 셀 로봇 동작(가공 중이면 조립 로봇, 인계 중이면 입구 팔), 작업 종류별 적재물 표시, 배속 |
| factory_twin/isaac/poses.py | 시각 모델(운동학 AMR·적재물·지게차·자재 물체) 자세를 메모리에 모아 두었다가 렌더 직전에 바뀐 것만 Sdf.ChangeBlock 하나로 씀 |

성능 (RTX 5090): 물리 30Hz, 장식용 조립 로봇은 그리퍼 없이, 컨베이어 충돌체 끔 → headless 실시간 2.1배, GUI 2배속에서 약 1.45배.
처음(60Hz, 모든 팔에 그리퍼, 컨베이어 충돌체)에는 headless 0.77배였고, 시간의 90%가 물리 스텝이었다.
5분 실행: 운반 10건(같은 시드 2D 11건), 교착 0, 로봇 중심 간 최소 2.5m.
시각 모델 자세를 몰아 쓰게 바꾼 뒤(PoseBuffer): GUI 2배속 21fps → 약 34fps, 헤드리스 시뮬 150초 56.4초 → 31.0초 (생산 결과 동일).
파이썬 메인 루프가 코어 하나를 다 쓰는 구조라, 다른 코어로 나누기보다 프레임당 일을 줄이는 쪽이 효과가 컸다.

### 셀에서 만드는 것 (병렬 셀 5개, 도어 서브 조립)

실제 의장 공정처럼 도장이 끝난 차체에서 도어를 떼어 따로 조립하고 **같은 차에 다시 단다**. 그래서 도어마다 차량 번호가 붙어 다닌다.

| 단계 | 내용 |
| --- | --- |
| 도어 탈거장 → 셀 | 빈 도어 (차량 번호·차종이 정해져 있음) |
| 모듈 창고 → 셀 | 그 차종의 도어 모듈 (A 파랑, B 초록). 도어 → 모듈 순서로 부른다(JIS) |
| 셀 | 로봇팔이 도어를 지그에 세움 → 모듈 장착 → 체결. 셀 하나가 처음부터 끝까지 |
| 셀 → 도어 장착장 | 완성 도어를 뗀 차로 돌려보냄 |
| 소모품 창고 ↔ 셀 | 나사 상자. 컨베이어가 아니라 셀 옆 선반으로 가고, 자동 공급기가 로봇에 나사를 보낸다. 상자 하나로 20대(400개), 두 상자를 두고 하나가 비면 새 상자를 부른다(two-bin) |

처음에는 도어 한 대마다 나사 상자를 하나씩 컨베이어로 보냈다. 위 방식으로 바꾸니 같은 조건(2D, AMR 20대, 1시간, 시드 3개)에서 완성 도어가 시간당 42.3 → 63.7개로 늘었다.
차체는 화면에 없고, 체결 위치 2곳과 조립 시간은 시연용으로 줄인 값이다.

## 3라인 지그 AGV 공장 (`isaac_line.py`)

위의 셀 5개 공장과 별개인 새 공장이다. 컨베이어 대신 **지그를 얹은 AGV가 도어를 고정한 채 공정을 차례로 돈다.** 공정과 3라인 배치는 김정훈의 공정설계서와 개념 영상을 기준으로 했다.

```bash
~/env_isaacsim/bin/python isaac_line.py               # 창으로 보기 (2배속)
~/env_isaacsim/bin/python isaac_line.py --web         # 웹 연동
~/env_isaacsim/bin/python isaac_line.py --view ng     # overview | line | assembly | inspect | ng | pallet | supply
python3 run_line.py --minutes 60                      # Isaac 없이 최대 속도로
blender -b --python blender/line_assets.py            # 부품·설비 에셋 다시 만들기 (assets/line/)
```

라인 하나 = 지그 AGV 8대 · 공급 AMR 3대(예비 1대 따로) · 지게차 1대 · 로봇팔 9대 · 작업자 1명. 세 라인이 따로 돌고, AGV·AMR·지게차 통로는 서로 만나지 않는다.

| 공정 | 하는 일 |
| --- | --- |
| ST00 패널 투입 | 유리가 끼워진 도어 패널을 지그에 고정. 도어는 로봇 반대쪽으로 15도 누워 있어 부품이 도어에 기대고, 미는 힘이 차체로 내려간다 |
| ST10 모듈 | 차종(A 파랑·B 초록)에 맞는 모듈 장착, 나사 4개 대각선 순서 |
| ST20 스피커 | 스피커 장착, 커넥터 누르기, 나사 3개 |
| ST30 검사 | 정상/불량 표시. 불량이면 AGV가 옆 포켓으로 빠지고 로봇이 도어를 **불량 적치대**(6짝)에 쌓는다 |
| ST40 트림 | 트림 장착, 나사 2개 |
| ST50 적재 | 지게차 구역 앞 **완성품 랙**에 8짝까지 채움. 다 차면 지게차가 창고로 옮기고 빈 랙을 가져다 놓는다 |

- **시연 카메라**: 창에서 숫자 키 1~8로 장면(전체·라인·조립·검사·불량·완성품·부품 공급·고장 난 AMR)을 바꾼다. 웹 주문이 있으면 그 주문을 만드는 라인을, 없으면 2라인을 비춘다. 0을 누르거나 `--tour`로 켜면 차례로 돈다.
- **껐다 켜기**: 웹 주문을 만들던 중에 꺼도, 다시 켜면 그 주문부터 랙에 실어 이어서 만든다.
- **부품 공급**: 공정마다 랙이 2개라 하나를 채우러 간 동안 다른 하나로 조립한다. AMR이 빈 랙을 슈퍼마켓 반납 칸(주황)에 놓고 출고 칸(초록)의 채운 랙과 **교환**해 온다. 반대쪽 랙으로 버틸 시간이 짧은 것부터 간다. 모듈은 미리 채우면 급한 주문을 못 끼우므로 AMR이 빈 랙을 가지러 갈 때 채우기 시작한다. 트림은 모듈 순서가 정해지는 대로 미리 채운다.
- **AMR 고장**: 멈추면 빨간 표시등이 뜨고 웹에 알림이 간다. 경로 이탈은 원격 재시도로 풀린다. 구동부 고장은 작업자(라인마다 한 명)가 두 AMR 통로 사이 길로 걸어와 하던 배달을 마치고 동쪽 'AS 대기' 칸으로 밀어 뺀다. 그 차는 돌아오지 않고, 서쪽 칸에 서 있던 예비 AMR이 들어온다. 작업자가 통로에 있으면 6m 안의 AMR은 0.3m/s로 서행하고 진로에 있으면 멈춘다. 조치가 없으면 5분 뒤 발견해, 경로 이탈은 복구하고 구동부 고장은 작업자를 부른다. 웹 없이 보려면 `--fault-at 60:2:drive --react 15`
- **작업자 동작**: 캐릭터는 Isaac 기본 에셋이고, 걷기·밀기 동작은 `tools/bake_worker.py`로 뼈대를 맞춰 `assets/line/worker_clips.npz`에 구웠다. 스스로 길을 찾는 것이 아니라 관제가 정한 자리로 걷는다
- **순서 공급(JIS)**: 모듈 랙을 채울 때 만들 차량과 순서가 정해지고(웹 주문 먼저), 패널과 트림도 그 순서를 따른다.
- **검사는 카메라 영상을 분석하지 않는다.** 웹 차량은 웹의 체결 판정과 품번 확인 결과를, 자체 차량(S001…)은 9대마다 한 대꼴로 넣은 불량 데이터(`--ng-every`)를 표시한다. 스캔 광선은 연출이다.
- **물리 엔진을 쓰지 않는다.** 로봇팔은 UR10e 기구학을 직접 풀어(해석해) 링크 자세를 놓는다. 그래서 중력·충돌 힘·집는 힘·나사 조이는 힘은 계산하지 않고, 부품은 놓는 순간 핀이나 클립으로 임시 고정된 것으로 본다. 팔 27대와 차량 36대를 창으로 띄워도 가볍다. 배선(하네스)은 모듈에 미리 붙어 있는 것으로 본다.
- 불량 적치대가 가득 차면 90초 뒤 작업자가 비운 것으로 처리한다(화면에 사람은 없다). 불량 도어를 고쳐 다시 넣는 과정은 없다.
- 공정 시간·나사 수·랙 용량은 설계 가정값이다(`factory_twin/line3.py`의 `Params`).

| 파일 | 내용 |
| --- | --- |
| factory_twin/line3.py | 관제·생산 모델: 통로 주행과 간격, 공정, 랙 교환, AMR 고장과 조치, 불량 분기, 지게차 |
| factory_twin/line_bridge.py | 웹 연동 (주문 → 랙, 판정 → 불량 분기, AMR 고장 알림과 조치, 지도용 상태) |
| factory_twin/isaac/ur10e.py, line_arms.py | 로봇팔 기구학, 배치와 동작 계획 |
| factory_twin/isaac/line_scene.py, line_visual.py | Isaac 씬, 상태를 화면에 옮기는 연출 |
| tests/test_line3.py | 충돌 없음·불량 분기·순서·웹 판정·로봇 도달 테스트 |

## LineSync 웹 연동 (factory_twin/bridge.py)

웹(Django)이 MES, 시뮬레이션이 관제 시스템 역할을 나눈다. 웹은 작업지시와 공급 요청을 만들고 우선순위(수동 가산 → 납기 여유)를 정한다.
시뮬레이션은 어느 셀이든 다음 차량이 필요해지면 웹의 배차 대기 1순위를 그 셀에 맡겨 도어와 모듈을 운반하고, 진행 상황을 웹에 돌려준다(`--web-cell N`이면 그 셀에서만). 대기 작업이 없으면 자체 차량(S001…)을 만든다.
웹 코드는 바꾸지 않는다 (웹의 배차 버튼 대신 시뮬레이션이 가져가는 방식).

| 방향 | 호출 | 시점 |
| --- | --- | --- |
| 웹 → 시뮬 | GET /api/supply-tasks/?status=PENDING&sort=slack (2초마다) | 셀이 다음 모듈을 기다릴 때 1순위를 가져감 |
| 시뮬 → 웹 | POST /api/supply-tasks/&lt;id&gt;/events/ DISPATCHED (expected_travel_sec = 관제 ETA) | AMR 배정 |
| | AMR_ARRIVED · HANDOVER_DONE | 셀 입구 도착 · 인계 완료 |
| | POST /api/work-orders/&lt;code&gt;/events/ AT_STATION | 그 모듈로 조립 시작 |
| | FASTENED | 조립 완료 (AT_STATION 응답이 HOLD(품번 불일치)면 보내지 않음) |

- 품번 DM(도어 모듈)만 운반한다. 웹 픽업 위치 창고-A1·B2는 모듈 창고 안의 차종별 자리로 본다. 트림(TR)은 공정 앞 재고라 운반하지 않는다.
- 그 차량의 빈 도어와 셀 나사 상자는 시뮬레이션이 스스로 요청한다.
- HTTP는 백그라운드 스레드(조회 1, 전송 1, 실패 시 3회 재시도)라 시뮬레이션 루프를 막지 않는다. 웹이 꺼져 있으면 그 셀만 모듈을 기다린다.
- 시작할 때 이전 실행이 운반 중에 꺼져 웹에 DISPATCHED·ARRIVED로 남은 작업 중 마지막 배차가 이 브리지(source)였던 것을 찾아 대기 작업보다 먼저 다시 운반한다. 웹 mock이 배차한 건 건드리지 않는다. 같은 source로 시뮬을 동시에 두 개 돌리지 않는다.
- 웹 '공장 지도'용으로 시작할 때 레이아웃을 `/api/sim/layout/`에, 0.5초(실제 시간)마다 AMR·셀 상태를 `/api/sim/state/`에 보낸다. 최신 것만 보내고, 웹에 지도 기능이 없으면(404) 멈춘다.
- AT_STATION 응답이 HOLD(품번 불일치)면 그 대수는 체결하지 않는다: 생산 모델은 `hold`(빈 도어 → 보류 구역) 작업을 만들고 완성품으로 세지 않으며, Isaac에서는 모듈을 떼어 셀 옆 빨간 불량 상자에 넣는다.
- 토큰은 `simulation/.env`에만 둔다 (git 제외).

```bash
# 웹 (backend/.env에 RMF_MODE=rmf)
python manage.py bridge_token            # sim-bridge 토큰 발급 → simulation/.env 의 LINESYNC_TOKEN
python manage.py runserver
# 시뮬레이션 (simulation/.env: LINESYNC_URL=http://127.0.0.1:8000, LINESYNC_TOKEN=...)
python run_web.py --minutes 10 --rate 20                          # 2D 가짜 AMR로 확인
~/env_isaacsim/bin/python isaac_factory.py --web     # Isaac
```

### 화면 송출 (cast.py)

`python3 cast.py`를 실행하고 브라우저에서 Isaac Sim 창을 고르면 웹 '공장 지도'에 실시간 영상으로 나옵니다. Isaac Sim은 `--headless` 없이 켭니다. 같은 `simulation/.env`를 쓰고 추가 설치는 없습니다. 자세한 순서는 [../docs/시뮬레이션_연동.md](../docs/시뮬레이션_연동.md).

## KPI 실험

**5차 (지금 공장, 불량 포함)** [docs/KPI_5차실험.md](docs/KPI_5차실험.md): 3라인에 불량과 고장을 켜고 8시간. ST40 정지 버그를 고치기 전에는 라인 36개 중 13개가 멈췄고, 고친 뒤에는 0개, 라인당 양품 114.0대/h(예비 AMR이 없으면 81.9대/h). `python3 -m experiments.kpi5` (1~2분).

**4차 (지금 공장)** [docs/KPI_4차실험.md](docs/KPI_4차실험.md): 랙 교환과 고장 관제. AMR이 고장 나는 라인 하나가 66.0대/h → 127.3대/h, 고장이 없으면 93.0 → 129.5대/h. `python3 -m experiments.kpi4` (약 30초).

**3차 (랙 교환 전)** [docs/KPI_3차실험.md](docs/KPI_3차실험.md): 3라인 공장에서 라인당 공급 AMR·지그 AGV 대수, 랙 용량, 고장, 불량 비율을 1시간 × 시드 20개로 비교.
랙 채우는 시간을 평균 28초로 보면 AMR 2대로는 94대/h에 그치고, AMR을 3대로 늘리거나(121대/h) 랙 용량을 1.25배로 키우면(124대/h) 회복한다.

```bash
python3 -m experiments.kpi3       # 약 40초 (22 프로세스) → docs/kpi3/results.json
python3 -m experiments.plots3     # docs/images/kpi3_supply.png
```

**1·2차 (이전 셀 5개 공장)**

[docs/KPI_실험.md](docs/KPI_실험.md): 생산 방식·JIS 요청 시점, AMR 대수, 배차 규칙, 외란, 교통 제어를 1시간 × 시드 5개로 비교.
JIS ETA 기준 요청(완성품 +21%, 순서 어긋남 5.8%)과, 실험 중 찾은 교착 해소 버그(단일 차로 마주 보기 → 여러 칸 후진) 수정 포함.

```bash
python3 -m experiments.kpi        # 약 1분 30초 (20 프로세스) → docs/kpi/results.json
python3 -m experiments.plots      # docs/images/kpi_*.png
```

**2차** [docs/KPI_2차실험.md](docs/KPI_2차실험.md): 목표 택트(180/240/300초)에서 라인을 안 세우는 최소 AMR 대수를 공급 방식 4가지로 비교.
MoRoOp 실측 운반 변동 반영, 1시간 × 시드 10개. 택트 240초 기준 키팅 10대 · 칸반/JIS 예측 호출 16대 · JIS 순차는 20대로도 불가.
실험 중 찾은 관제 정지 버그 2개(주차 칸 부족 · 고장 복구 후 도크 점거) 수정 포함.

```bash
python3 -m experiments.kpi2       # 약 1분 30초 (22 프로세스) → docs/kpi2/results.json
python3 -m experiments.plots2     # docs/images/kpi2_*.png
```
