"""웹(LineSync) 연동 확인용 2D 실행기 (Isaac 없이).

웹 작업지시를 먼저 비는 셀에 맡기고(--cell로 한 셀만 지정 가능), 가짜 AMR로 돌리면서
이벤트를 웹에 보낸다. 토큰은 simulation/.env (LINESYNC_URL, LINESYNC_TOKEN)에서 읽는다.

    python run_web.py --minutes 10 --rate 20     # 시뮬 10분을 20배속으로
"""
import argparse
import time
from pathlib import Path

from factory_twin.bridge import WebBridge
from factory_twin.factory_sim import FactoryScenario, build_factory

ap = argparse.ArgumentParser()
ap.add_argument("--minutes", type=float, default=10)
ap.add_argument("--rate", type=float, default=20, help="배속 (0이면 최대 속도)")
ap.add_argument("--cell", type=int, default=0, help="웹 차량을 만들 셀 번호 (0: 먼저 비는 셀)")
ap.add_argument("--amr", type=int, default=20)
ap.add_argument("--seed", type=int, default=0)
args = ap.parse_args()

sc = FactoryScenario(n_amr=args.amr, seed=args.seed, duration_sec=args.minutes * 60)
orch, prod, log = build_factory(sc)
prod.warm_start()
bridge = WebBridge.from_env(prod, Path(__file__).parent / ".env", cell=args.cell or None, source="isaac")
time.sleep(0.5)                                  # 첫 조회

t0 = time.time()
for i in range(int(sc.duration_sec / sc.dt)):
    bridge.tick()
    prod.tick(sc.dt)
    orch.tick(sc.dt)
    if args.rate > 0:
        lag = orch.now / args.rate - (time.time() - t0)
        if lag > 0:
            time.sleep(lag)
bridge.close()
for c in prod.cells:
    print(f"  C{c.k}: 조립 {c.produced}대, 보류 {c.held}대, 나사 {c.screws}대분 남음, 부품 대기 {100 * c.t_starved / orch.now:.0f}%")
print(f"시뮬 {orch.now:.0f}s, 도어 장착장 도착 {len(prod.mounted)}대: {', '.join(prod.mounted)}")
print(f"브리지: 가져온 공급 작업 {bridge.stats.claimed}건(이어받음 {bridge.stats.resumed}), 보낸 이벤트 {bridge.stats.sent}, "
      f"HOLD {bridge.stats.held}, 실패 {bridge.stats.failed}")
