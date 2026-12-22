"""Isaac Sim 3라인 지그 AGV 도어 조립 공장.

  ~/env_isaacsim/bin/python isaac_line.py                    # 창으로 보기 (2배속)
  ~/env_isaacsim/bin/python isaac_line.py --web              # CellSync 웹과 연동
  ~/env_isaacsim/bin/python isaac_line.py --view ng          # 불량 포켓 앞에서 시작
  ~/env_isaacsim/bin/python isaac_line.py --headless --duration 300 --snap-every 60 --view overview
"""
import argparse
import json
import math
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--lines", type=int, default=3)
ap.add_argument("--speed", type=float, default=2.0, help="배속 (화면 속도와 상관없이 실제 시간 기준)")
ap.add_argument("--duration", type=float, default=0.0, help="시뮬레이션 초 (0이면 창을 닫을 때까지)")
ap.add_argument("--headless", action="store_true")
ap.add_argument("--snap-every", type=float, default=0.0, help="이 간격(시뮬 초)마다 out/line_*.png 저장")
ap.add_argument("--snap-at", default="", help="스냅샷을 찍을 시뮬 초, 쉼표로 여러 개")
ap.add_argument("--view", default="line", help="overview | line | assembly | inspect | ng | pallet | supply, 쉼표로 여러 개(스냅샷용)")
ap.add_argument("--roof", action="store_true", help="천장을 덮는다")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--ng-every", type=int, default=9, help="자체 차량 몇 대마다 불량 데이터를 넣을지 (0이면 안 넣음)")
ap.add_argument("--skip", type=float, default=0.0, help="그리기 전에 미리 진행할 시뮬 초")
ap.add_argument("--web", action="store_true", help="CellSync 웹과 연동 (simulation/.env)")
args = ap.parse_args()

from isaacsim import SimulationApp

app = SimulationApp({"headless": args.headless, "width": 1920, "height": 1040})

import numpy as np
import omni.usd
from isaacsim.core.utils.viewports import set_camera_view
from isaacsim.storage.native import get_assets_root_path

from factory_twin.events import EventBus, EventLog
from factory_twin.isaac.line_scene import build_line_scene
from factory_twin.isaac.line_visual import LineVisual
from factory_twin.isaac.poses import PoseBuffer
from factory_twin.line3 import PITCH, Factory, Params

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
t0 = time.time()
omni.usd.get_context().new_stage()
stage = omni.usd.get_context().get_stage()
from pxr import UsdGeom

UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
UsdGeom.SetStageMetersPerUnit(stage, 1.0)
bus = EventBus()
log = EventLog(run_id=f"line-{int(time.time())}")
bus.subscribe(log)
SHOW = {"INSPECT_NG", "NG_STACKED", "NG_RACK_CLEARED", "PALLET_FULL", "PALLET_STORED", "SHIPPED", "VERDICT_TIMEOUT"}
bus.subscribe(lambda e: print(f"[ev] {e['t']:7.1f} L{e.get('line')} {e['type']:<15} {e.get('vehicle', '')} {e.get('reason', '')}",
                              flush=True) if e["type"] in SHOW else None)
fac = Factory(args.lines, Params(ng_every=args.ng_every), args.seed, bus)
scene = build_line_scene(stage, args.lines, get_assets_root_path(), roof=args.roof)
poses = PoseBuffer(stage)
vis = LineVisual(fac, scene, stage, poses)
print(f"[scene] {scene['prims']} prims, {time.time() - t0:.1f}s", flush=True)

bridge = None
if args.web:
    from factory_twin.line_bridge import LineBridge
    bridge = LineBridge.from_env(fac, ROOT / ".env", source="isaac")
    print(f"[web] {bridge.base} 연동", flush=True)

mid = PITCH * (args.lines - 1) / 2
ly = PITCH * min(1, args.lines - 1)          # 가까이 보는 화면은 가운데 라인
VIEWS = {
    "overview": ((8.0, -30.0, 34.0), (21.0, mid - 1.0, 0.0)),
    "line": ((-7.0, ly - 9.0, 8.5), (13.0, ly + 1.0, 0.5)),
    "assembly": ((9.9, ly + 1.5, 2.5), (6.3, ly + 0.5, 0.85)),
    "inspect": ((16.2, ly - 4.6, 2.9), (19.9, ly + 0.2, 1.2)),
    "ng": ((23.6, ly - 5.6, 3.0), (20.3, ly - 1.6, 0.8)),
    "pallet": ((39.0, ly - 9.0, 5.2), (39.0, ly + 1.0, 0.6)),
    "supply": ((-7.0, ly + 6.4, 4.0), (8.0, ly + 4.4, 0.6)),
}
views = args.view.split(",")
eye, tgt = VIEWS[views[0]]
set_camera_view(eye=np.array(eye), target=np.array(tgt))
shots = []
snap_at = sorted(float(t) for t in args.snap_at.split(",") if t)
if args.snap_every > 0 or snap_at:
    import omni.replicator.core as rep
    for v in views:
        cam = rep.create.camera(position=VIEWS[v][0], look_at=VIEWS[v][1], focal_length=18.0)
        an = rep.AnnotatorRegistry.get_annotator("rgb")
        an.attach([rep.create.render_product(cam, (1920, 1080))])
        shots.append((v, an))


def step(dt):
    if bridge is not None:
        bridge.tick()
    fac.tick(dt)


while fac.now < args.skip:
    step(0.1)
vis.update()
poses.flush()
for _ in range(8):
    app.update()

DT = 1 / 30
wall = time.time()
last = time.perf_counter()
debt, frames, next_status = 0.0, 0, 30.0
next_snap = snap_at.pop(0) if snap_at else fac.now + args.snap_every
prof = {"core": 0.0, "visual": 0.0, "render": 0.0}
while app.is_running():
    if args.duration and fac.now >= args.duration:
        break
    now = time.perf_counter()
    # 화면 한 장마다 (지난 실제 시간 × 배속)만큼 진행한다. 화면이 끊기면 최대 0.5초분까지만 따라잡는다
    debt += min(0.5, (now - last) * args.speed) if not args.headless else 2 * DT
    last = now
    while debt >= DT:
        step(DT)
        debt -= DT
    a = time.perf_counter()
    vis.update()
    poses.flush()
    b = time.perf_counter()
    draw = not args.headless or (shots and fac.now >= next_snap)
    if draw:
        app.update()
    if shots and fac.now >= next_snap:
        from PIL import Image
        rep.orchestrator.step(rt_subframes=12, pause_timeline=False)
        for v, an in shots:
            d = an.get_data()
            if d is not None and d.size:
                Image.fromarray(d[:, :, :3]).save(OUT / f"line_{v}_{int(fac.now):04d}.png")
        next_snap = snap_at.pop(0) if snap_at else next_snap + (args.snap_every or 1e9)
    c = time.perf_counter()
    prof["core"] += a - now
    prof["visual"] += b - a
    prof["render"] += c - b
    frames += 1
    if fac.now >= next_status:
        el = time.time() - wall
        print(f"[status] t={fac.now:6.0f}s wall={el:6.1f}s fps={frames / max(el, 1e-6):5.1f} finished={fac.finished} "
              f"ng={sum(l.ng_total for l in fac.lines)} arms={vis.stats} "
              f"ms/frame={ {k: round(1000 * v / frames, 1) for k, v in prof.items()} }", flush=True)
        next_status += 30.0

if bridge is not None:
    bridge.close()
    print(f"[web] {bridge.stats}", flush=True)
print("[report] " + json.dumps({**fac.report(), "arms": vis.stats, "fail": [str(x) for x in vis.fail_log[:5]], "events": log.counts},
                               ensure_ascii=False), flush=True)
app.close()
