# simulation — 다중 AMR 관제와 Isaac Sim 디지털 트윈

담당: 김병관 · 웹과의 연동 규약: [../docs/시뮬레이션_연동.md](../docs/시뮬레이션_연동.md)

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
| interlock.py | AMR↔스테이션 핸드셰이크 (SEMI E84 단순화, TA1~TA3 타임아웃, 집기 실패 재시도, 알람·복구) |
| fleet.py | 로봇 인터페이스(goto/arrived) + 가짜 AMR |
| scenario.py / run_fake.py | 작업 생성, KPI 실험 |

```bash
cd simulation
python3 -m pytest -q tests                                  # 테스트
python3 run_fake.py --layout cell cell_loop --amr 2 3 --hours 2 --rate 150 --seeds 3 --buffer both
```
