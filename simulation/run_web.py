"""웹(CellSync) 연동 확인용 2D 실행기 (Isaac 없이).

공장 5셀 중 --cell 하나를 웹이 공급을 지시하는 셀로 두고, 가짜 AMR로 돌리면서
이벤트를 웹에 보낸다. 토큰은 simulation/.env (CELLSYNC_URL, CELLSYNC_TOKEN)에서 읽는다.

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
ap.add_argument("--cell", type=int, default=1)
ap.add_argument("--amr", type=int, default=20)
ap.add_argument("--seed", type=int, default=0)
args = ap.parse_args()

sc = FactoryScenario(n_amr=args.amr, seed=args.seed, duration_sec=args.minutes * 60)
orch, prod, log = build_factory(sc)
prod.warm_start()
bridge = WebBridge.from_env(prod, Path(__file__).parent / ".env", cell=args.cell, source="isaac")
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
c = prod.cells[args.cell - 1]
print(f"시뮬 {orch.now:.0f}s, 웹 셀 C{args.cell}: 조립 {c.produced}대, 대기 비율 {100 * c.t_starved / orch.now:.0f}%")
print(f"브리지: 가져온 공급 작업 {bridge.stats.claimed}건(이어받음 {bridge.stats.resumed}), 보낸 이벤트 {bridge.stats.sent}, "
      f"HOLD {bridge.stats.held}, 실패 {bridge.stats.failed}")
