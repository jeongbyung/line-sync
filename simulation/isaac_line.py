"""Isaac Sim 3라인 지그 AGV 도어 조립 공장.

  ~/env_isaacsim/bin/python isaac_line.py                    # 창으로 보기 (2배속)
  ~/env_isaacsim/bin/python isaac_line.py --web              # LineSync 웹과 연동
  ~/env_isaacsim/bin/python isaac_line.py --view ng          # 불량 포켓 앞에서 시작
  ~/env_isaacsim/bin/python isaac_line.py --tour             # 카메라가 장면을 차례로 돈다 (영상 촬영용)
  ~/env_isaacsim/bin/python isaac_line.py --headless --duration 300 --snap-every 60 --view overview

창에서 숫자 키로 장면 전환: 1 전체 · 2 라인 · 3 조립 · 4 검사 · 5 불량 · 6 완성품/지게차 · 7 부품 공급 · 8 고장 난 AMR · 0 자동 순회 켜고 끄기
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
ap.add_argument("--clean", action="store_true", help="Isaac 편집 패널을 숨기고 공장 화면만 크게 (F7로 되돌림)")
ap.add_argument("--tour", action="store_true", help="시작부터 장면을 차례로 돈다 (숫자 0으로 켜고 끄기)")
ap.add_argument("--tour-sec", type=float, default=10.0, help="장면마다 머무는 실제 초")
ap.add_argument("--fault-at", default="", help="시연용 AMR 고장: '시뮬초:라인:종류'를 쉼표로 (종류 path | drive). 예) 60:2:path")
ap.add_argument("--react", type=float, default=None, help="관제 대신 이 시간(시뮬 초) 뒤에 자동으로 조치 (웹 없이 볼 때)")
ap.add_argument("--snap-line", type=int, default=0, help="스냅샷을 찍을 라인 (0이면 2라인)")
ap.add_argument("--web", action="store_true", help="LineSync 웹과 연동 (simulation/.env)")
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
SHOW = {"AMR_DOWN", "AMR_FAULT_STATE", "AMR_RECOVERED", "INSPECT_NG", "NG_STACKED", "NG_RACK_CLEARED", "PALLET_FULL", "PALLET_STORED", "SHIPPED", "VERDICT_TIMEOUT"}
bus.subscribe(lambda e: print(f"[ev] {e['t']:7.1f} L{e.get('line')} {e['type']:<15} {e.get('vehicle') or e.get('robot', '')} "
                              f"{e.get('reason') or e.get('state', '')}",
                              flush=True) if e["type"] in SHOW else None)
fac = Factory(args.lines, Params(ng_every=args.ng_every, react=args.react), args.seed, bus)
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
HOME_LINE = min(args.snap_line or 2, args.lines)               # 웹 주문이 없을 때 가까이 보는 라인


def view_of(name, line=HOME_LINE):
    """장면의 (카메라 위치, 바라보는 점). 전체 화면 말고는 라인을 골라 볼 수 있다."""
    ly = PITCH * (line - 1)
    if name == "fault":                              # 고장 난 AMR 곁 (없으면 부품 공급 장면)
        bad = [(ln, a) for ln in fac.lines for a in ln.amrs if a.fault is not None]
        if not bad:
            return view_of("supply", line)
        _, a = max(bad, key=lambda la: la[1].fault.t0)
        side = -6.5 if a.x - 6.5 > scene["bounds"][0] + 0.5 else 6.5       # 서쪽 끝에서는 벽에 가리지 않게 동쪽에서 본다
        return (a.x + side, a.y - 1.2, 4.2), (a.x, a.y, 0.9)
    return {
        "overview": ((8.0, -30.0, 34.0), (21.0, mid - 1.0, 0.0)),
        "line": ((-7.0, ly - 9.0, 8.5), (13.0, ly + 1.0, 0.5)),
        "assembly": ((9.9, ly + 1.5, 2.5), (6.3, ly + 0.5, 0.85)),
        "inspect": ((16.2, ly - 4.6, 2.9), (19.9, ly + 0.2, 1.2)),
        "ng": ((23.6, ly - 5.6, 3.0), (20.3, ly - 1.6, 0.8)),
        "pallet": ((39.0, ly - 9.0, 5.2), (39.0, ly + 1.0, 0.6)),
        "supply": ((-7.0, ly + 6.4, 4.0), (8.0, ly + 4.4, 0.6)),
        "service": ((22.5, ly + 2.2, 4.6), (30.0, ly + 6.0, 0.7)),
        "spare": ((3.6, ly + 2.6, 4.2), (-4.0, ly + 5.8, 0.6)),
    }[name]


views = args.view.split(",")
eye, tgt = view_of(views[0])
set_camera_view(eye=np.array(eye), target=np.array(tgt))
shots = []
snap_at = sorted(float(t) for t in args.snap_at.split(",") if t)
if args.snap_every > 0 or snap_at:
    import omni.replicator.core as rep
    for v in views:
        cam = rep.create.camera(position=view_of(v)[0], look_at=view_of(v)[1], focal_length=18.0)
        an = rep.AnnotatorRegistry.get_annotator("rgb")
        an.attach([rep.create.render_product(cam, (1920, 1080))])
        shots.append((v, an))


class Camera:
    """숫자 키로 장면을 바꾸고 부드럽게 옮겨 간다. 옮기는 동안만 카메라를 잡으므로 마우스 조작과 싸우지 않는다."""

    KEYS = ("overview", "line", "assembly", "inspect", "ng", "pallet", "supply")       # 자동 순회가 도는 장면
    MORE = ("fault",)
    MOVE = 1.6      # 장면 사이를 옮겨 가는 시간(초)

    def __init__(self, tour, hold):
        import carb.input
        import omni.appwindow
        self.cur = [np.array(v, float) for v in view_of(views[0])]
        self.src = self.dst = self.cur
        self.t0, self.name = -99.0, views[0]
        self.line = HOME_LINE                           # 웹 주문이 있으면 그 라인으로 바뀐다
        self.tour, self.hold, self.next = tour, hold, time.perf_counter() + hold
        K = carb.input.KeyboardInput
        self.map = {k: n for i, n in enumerate(self.KEYS + self.MORE, 1) for k in (getattr(K, f"KEY_{i}"), getattr(K, f"NUMPAD_{i}"))}
        self.zero, self.press = (K.KEY_0, K.NUMPAD_0), carb.input.KeyboardEventType.KEY_PRESS
        self.sub = carb.input.acquire_input_interface().subscribe_to_keyboard_events(
            omni.appwindow.get_default_app_window().get_keyboard(), self.on_key)

    def on_key(self, e, *_):
        if e.type == self.press:
            if e.input in self.map:
                self.tour = False
                self.go(self.map[e.input])
            elif e.input in self.zero:
                self.tour, self.next = not self.tour, 0.0
        return True

    def go(self, name):
        from omni.kit.viewport.utility import get_active_viewport
        try:                                            # 마우스로 옮겨 둔 자리에서 출발한다
            m = get_active_viewport().transform
            eye = np.array([m[3][0], m[3][1], m[3][2]], float)
            ahead = -np.array([m[2][0], m[2][1], m[2][2]], float)
            self.src = [eye, eye + ahead * np.linalg.norm(self.dst[1] - self.dst[0])]
        except Exception:
            self.src = self.cur
        self.line = fac.web_line(self.line)
        self.dst, self.name, self.t0 = [np.array(v, float) for v in view_of(name, self.line)], name, time.perf_counter()
        print(f"[view] {name} L{self.line}", flush=True)

    def update(self):
        now = time.perf_counter()
        if self.tour and now >= self.next:
            self.go(self.KEYS[(self.KEYS.index(self.name) + 1) % len(self.KEYS)] if self.name in self.KEYS else self.KEYS[0])
            self.next = now + self.hold + self.MOVE
        k = (now - self.t0) / self.MOVE
        if k > 1.2:
            return
        k = min(1.0, max(0.0, k))
        k = k * k * (3 - 2 * k)
        self.cur = [a + (b - a) * k for a, b in zip(self.src, self.dst)]
        set_camera_view(eye=self.cur[0], target=self.cur[1])


if args.clean and not args.headless:
    import carb.settings
    import omni.appwindow
    carb.settings.get_settings().set("/app/window/hideUi", True)
    omni.appwindow.get_default_app_window().maximize_window()
camera = None if args.headless else Camera(args.tour, args.tour_sec)


faults = sorted((float(t), int(ln), code) for t, ln, code in (x.split(":") for x in args.fault_at.split(",") if x))


def step(dt):
    if bridge is not None:
        bridge.tick()
    if faults and fac.now >= faults[0][0]:
        fac.fault_now(*faults.pop(0)[1:])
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
    if camera is not None:
        camera.update()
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
