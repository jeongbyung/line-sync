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
