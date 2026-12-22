"""3라인 지그 AGV 공장 2D 실행기 (Isaac 없이). --web이면 LineSync 웹과 연동한다.

    python run_line.py --minutes 60 --rate 0           # 최대 속도로 돌리고 결과만
    python run_line.py --web --minutes 60 --rate 2     # 웹 공장 지도에 2배속으로 표시
"""
import argparse
import json
import time
from pathlib import Path

from factory_twin.line3 import Factory, Params

ap = argparse.ArgumentParser()
ap.add_argument("--minutes", type=float, default=60)
ap.add_argument("--rate", type=float, default=0, help="배속 (0이면 최대 속도)")
ap.add_argument("--lines", type=int, default=3)
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--ng-every", type=int, default=9)
ap.add_argument("--web", action="store_true")
args = ap.parse_args()

fac = Factory(args.lines, Params(ng_every=args.ng_every), args.seed)
bridge = None
if args.web:
    from factory_twin.line_bridge import LineBridge
    bridge = LineBridge.from_env(fac, Path(__file__).parent / ".env", source="isaac")
t0, dt = time.time(), 0.1
while fac.now < args.minutes * 60:
    if bridge:
        bridge.tick()
    fac.tick(dt)
    if args.rate > 0:
        lag = fac.now / args.rate - (time.time() - t0)
        if lag > 0:
            time.sleep(lag)
print(json.dumps(fac.report(), ensure_ascii=False, indent=1))
if bridge:
    bridge.close()
    print(bridge.stats)
