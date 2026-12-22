"""Isaac Sim 공장 디지털 트윈: 셀 5 · 창고 3 · AMR 20대 · 지게차.

  ~/env_isaacsim/bin/python isaac_factory.py                       # GUI, AMR 20대, 2배속
  ~/env_isaacsim/bin/python isaac_factory.py --speed 4             # 4배속 (물리는 매 스텝, 화면은 4스텝마다)
  ~/env_isaacsim/bin/python isaac_factory.py --headless --duration 300 --snap-every 60
"""
import argparse
import json
import math
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--layout", default="factory5")
ap.add_argument("--amr", type=int, default=20)
ap.add_argument("--speed", type=int, default=3, help="배속: 화면 1프레임당 물리 스텝 수")
ap.add_argument("--duration", type=float, default=0.0, help="시뮬레이션 초 (0이면 창을 닫을 때까지)")
ap.add_argument("--headless", action="store_true")
ap.add_argument("--snap-every", type=float, default=0.0)
ap.add_argument("--no-forklift", action="store_true")
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--debug-at", type=float, default=0.0)
ap.add_argument("--physics-hz", type=int, default=30, help="AMR은 운동학이라 물리는 로봇팔에만 쓰인다")
ap.add_argument("--full-arms", action="store_true", help="장식용 조립 로봇에도 그리퍼를 단다 (무거움)")
ap.add_argument("--style", choices=["warehouse", "open"], default="warehouse", help="warehouse: 지붕·조명 있는 창고 건물")
ap.add_argument("--floor", choices=["epoxy", "tile"], default="epoxy", help="epoxy: 매끈한 에폭시 / tile: 창고 콘크리트 타일")
ap.add_argument("--no-roof", action="store_true", help="천장을 빼고 위에서 내려다보기")
ap.add_argument("--view", choices=["inside", "overview", "cell"], default="inside")
ap.add_argument("--trace", action="store_true", help="주행 중인 AMR의 자세·속도를 매 스텝 기록")
ap.add_argument("--db", default="", help="이벤트를 저장할 SQLite 파일 (기본: 메모리)")
ap.add_argument("--no-tune", action="store_true")
ap.add_argument("--amr-physics", action="store_true", help="AMR를 바퀴 물리로 주행 (기본: 차동구동 운동학)")
ap.add_argument("--no-flow", action="store_true", help="자재 흐름 연출 끄기")
ap.add_argument("--no-pose-buffer", action="store_true", help="시각 모델 자세를 매 스텝 USD에 바로 씀 (비교용)")
ap.add_argument("--cold", action="store_true", help="빈 공장에서 시작 (기본: 셀마다 재료가 들어와 있는 상태)")
ap.add_argument("--line", choices=["parallel", "serial"], default="parallel",
                help="parallel: 병렬 셀 + JIS 순서 공급 / serial: 직렬 라인 (연출은 parallel만 지원)")
ap.add_argument("--web", action="store_true", help="LineSync 웹과 연동 (simulation/.env의 LINESYNC_URL·TOKEN)")
ap.add_argument("--web-cell", type=int, default=0, help="웹 차량을 만들 셀 번호 (0: 먼저 비는 셀)")
ap.add_argument("--amr-iters", type=int, default=8)
ap.add_argument("--arm-iters", type=int, default=4)
args = ap.parse_args()

from isaacsim import SimulationApp

app = SimulationApp({"headless": args.headless, "width": 1920, "height": 1040})

import numpy as np
from isaacsim.core.api import World
from isaacsim.core.utils.types import ArticulationAction
from isaacsim.core.utils.viewports import set_camera_view
from isaacsim.storage.native import get_assets_root_path

from factory_twin.dispatcher import TaskState
from factory_twin.events import EventBus, EventLog
from factory_twin.factory_sim import start_nodes
from factory_twin.forklift import FORKLIFT_ID, Forklift
from factory_twin.graph import Layout
from factory_twin.interlock import HS, Station
from factory_twin.isaac.amr import IsaacAMR
from factory_twin.isaac.factory_scene import build_factory_scene, yaw_quat
from factory_twin.orchestrator import Config, Orchestrator
from factory_twin.production import Production

import random

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

layout = Layout.load(ROOT / "layouts" / f"{args.layout}.json")
starts = start_nodes(layout, args.amr)
world = World(stage_units_in_meters=1.0, physics_dt=1 / args.physics_hz, rendering_dt=1 / args.physics_hz)
t_build = time.time()
scene = build_factory_scene(world, layout, args.amr, get_assets_root_path(), starts, lite=not args.full_arms,
                            style=args.style, roof=not args.no_roof, amr_physics=args.amr_physics,
                            floor=args.floor)
world.reset()
print(f"[scene] {scene['prims']} prims, built in {time.time() - t_build:.1f}s, static={scene.get('static_counts')}",
      flush=True)

# 물리 부하 절감: 관절 반복 계산 횟수 낮추고 자기 충돌 끔 (관절 강성은 그대로)
def tune(art, pos_iters, vel_iters=1):
    try:
        art.set_solver_position_iteration_count(pos_iters)
        art.set_solver_velocity_iteration_count(vel_iters)
        art.set_enabled_self_collisions(False)
    except Exception as ex:
        print("[warn] tune failed", art.name, ex, flush=True)


if not args.no_tune:
    for art in scene["arts"]:
        if hasattr(art, "dof_names"):
            tune(art, args.amr_iters)
    for arms in scene["cell_arms"].values():
        for arm in arms:
            tune(arm, args.arm_iters)
    print(f"[tune] amr_iters={args.amr_iters} arm_iters={args.arm_iters} "
          f"default_was={scene['arts'][0].get_solver_position_iteration_count() if False else 'n/a'}", flush=True)

# 시각 모델(운동학 AMR·적재물·지게차·자재 물체)의 자세는 모아 두었다가 화면 그릴 때만 한꺼번에 쓴다
poses = None
if not args.no_pose_buffer:
    from factory_twin.isaac.poses import PoseBuffer
    poses = PoseBuffer()
    scene["arts"] = [art if hasattr(art, "dof_names") else poses.wrap(art) for art in scene["arts"]]
    scene["carry"] = [{k: poses.wrap(v) for k, v in cp.items()} for cp in scene["carry"]]
    scene["forklift"] = poses.wrap(scene["forklift"])
robots = [IsaacAMR(f"AMR{i + 1:02d}", layout, n, art, v_max=1.4) for i, (n, art) in enumerate(zip(starts, scene["arts"]))]
for r in robots:
    r.sense()
stations = [Station(sid, sid, transfer_sec=v.get("transfer_sec", 12.0)) for sid, v in layout.stations.items()]
bus = EventBus()
log = EventLog(args.db or ":memory:", run_id=f"isaac-factory-n{args.amr}-{int(time.time())}")
bus.subscribe(log)
QUIET = {"TASK_CREATED", "LOADED", "PICKUP_ARRIVED", "AMR_ARRIVED"}
bus.subscribe(lambda e: None if e["type"] in QUIET else print(
    f"[ev] {e['t']:7.1f} {e['type']:<17} {e.get('robot', '') or ''} {e.get('task', '') or ''} "
    f"{e.get('how', '') or e.get('obstacle', '') or ''}", flush=True))
orch = Orchestrator(layout, robots, stations, Config(speed=1.25), bus)
from factory_twin.production import ParallelParams, ParallelProduction, ProductionParams
if args.line == "serial":
    prod = Production(orch, random.Random(args.seed), ProductionParams(cycle_sec=35.0))
else:
    prod = ParallelProduction(orch, random.Random(args.seed), ParallelParams(cycle_sec=35.0))
if not args.cold:
    prod.warm_start()

# ---- 지게차: 완성품 창고 옆에서 북쪽 창고까지 공장을 세로로 가로지른다 ----
X0, X1, Y0, Y1 = scene["bounds"]
fork = None
if not args.no_forklift:
    fx = max(n.x for n in layout.nodes.values()) - 3.0
    fork = Forklift(layout, orch.traffic, [(fx, Y0 + 1.5), (fx, Y1 - 2.0)])


def obstacles_for(me):
    out = [(r.position()[0], r.position()[1], 0.75) for r in robots if r is not me]
    if fork:
        out.append(fork.obstacle())
    return out


for r in robots:
    r.obstacles = obstacles_for

# ---- 카메라 ----
cx, cy = (X0 + X1) / 2, (Y0 + Y1) / 2
VIEWS = {   # (eye, target)
    "overview": ((cx + 2.0, Y0 - 44.0, 66.0), (cx, cy, 0.0)),               # 천장 없이 전체
    "inside": ((X0 + 5.0, Y0 + 4.0, 5.0), (cx + 4.0, cy + 4.0, 0.3)),       # 천장 등 아래 대각선 시점
    "cell": ((27.0, 6.5, 3.2), (21.5, 17.0, 0.8)),                          # 셀2 근접
}
if args.no_roof and args.view == "inside":
    args.view = "overview"
eye, tgt = VIEWS[args.view]
set_camera_view(eye=np.array(eye), target=np.array(tgt))
rgb = None
if args.headless and args.snap_every > 0:
    import omni.replicator.core as rep
    cam = rep.create.camera(position=eye, look_at=tgt)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach([rep.create.render_product(cam, (1920, 1080))])

# ---- 셀 로봇팔 동작 (가공 중이면 조립 로봇이 움직이고, 인계 중이면 입구 팔이 옮기는 동작) ----
ARM_HOME = np.array([0.0, -1.4, 1.6, -1.8, -1.57, 0.0])
arm_idx = {}
for k, arms in scene["cell_arms"].items():
    for a in arms:
        names = list(a.dof_names)
        arm_idx[a.name] = np.array([names.index(n) for n in ("shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint",
                                                               "wrist_1_joint", "wrist_2_joint", "wrist_3_joint")])
        a.set_joint_positions(ARM_HOME, joint_indices=arm_idx[a.name])


def animate_arms(now):
    for c in prod.cells:
        arm_in, arm_a = scene["cell_arms"][c.k][:2]
        busy = c.busy_until >= 0
        for j, arm in enumerate(() if flow else (arm_a,)):
            ph = now * 1.3 + j * 1.7
            q = ARM_HOME + (np.array([0.6 * math.sin(ph), 0.25 * math.sin(ph * 2), 0.3 * math.sin(ph * 2 + 1),
                                      0.4 * math.sin(ph * 3), 0.0, 1.5 * math.sin(ph)]) if busy else 0)
            arm.apply_action(ArticulationAction(joint_positions=q, joint_indices=arm_idx[arm.name]))
        if flow:
            continue          # 입구 팔·조립 로봇은 자재 흐름 연출(FlowVisualizer)이 움직인다
        hs_busy = any(ag.handshake and ag.handshake.station.node == c.in_dock and ag.handshake.state == HS.BUSY_ON
                      for ag in orch.agents.values())
        if hs_busy:   # 입구 도크의 AMR → 컨베이어 머리 쪽으로 왕복
            ph = (now % 6.0) / 6.0 * 2 * math.pi
            q = ARM_HOME + np.array([1.2 * math.sin(ph), 0.35 * (1 - math.cos(ph)), -0.3 * (1 - math.cos(ph)), 0, 0, 0])
        else:
            q = ARM_HOME
        arm_in.apply_action(ArticulationAction(joint_positions=q, joint_indices=arm_idx[arm_in.name]))


flow = None
if not args.no_flow:
    from factory_twin.isaac.factory_scene import DOOR
    from factory_twin.isaac.flow_visual import FlowVisualizer
    flow = FlowVisualizer(world, orch, prod, scene, layout, DOOR[len("file:"):], poses=poses)
    if hasattr(prod, "external_completion"):
        prod.external_completion = True        # 로봇이 체결을 끝낸 순간이 생산 완료
    print("[flow] item pool ready", {k: len(v) for k, v in flow.free.items()}, flush=True)

bridge = None
if args.web:
    if args.line != "parallel":
        raise SystemExit("--web은 --line parallel에서만 쓴다")
    from factory_twin.bridge import WebBridge
    bridge = WebBridge.from_env(prod, Path(__file__).resolve().parent / ".env", cell=args.web_cell or None, source="isaac")
    print(f"[web] {bridge.base} 연동: 웹 차량은 {f'C{args.web_cell}' if args.web_cell else '먼저 비는 셀'}에서 조립", flush=True)

dt = 1 / args.physics_hz
k_step = 0
carry_shown = [None] * len(robots)
trace = []
bad_pose = {}
from collections import defaultdict
prof = defaultdict(float)
next_snap = args.snap_every
min_gap = 99.0
t0 = time.time()
next_status = 30.0
while app.is_running():
    if args.duration and orch.now >= args.duration:
        break
    _t = time.perf_counter()
    for r in robots:
        r.sense()
    _t1 = time.perf_counter(); prof["sense"] += _t1 - _t
    if bridge is not None:
        bridge.tick()
    prod.tick(dt)
    orch.tick(dt)
    _t2 = time.perf_counter(); prof["orch"] += _t2 - _t1
    if fork:
        fork.update(orch.now, dt)
        scene["forklift"].set_world_pose(position=np.array([fork.x, fork.y, 0.0]),
                                         orientation=yaw_quat(fork.yaw - math.pi / 2))
    _t3 = time.perf_counter(); prof["fork"] += _t3 - _t2
    for r in robots:
        r.control(dt)
    if args.trace and orch.now > 20:
        for r in robots:
            if r.target is not None:
                z = float(r.art.get_world_pose()[0][2]) if not r.kinematic else 0.0
                trace.append((round(orch.now, 3), r.id, round(r.position()[0], 3), round(r.position()[1], 3),
                              round(r.heading(), 4), round(r._v, 3), r.safety, r.next_target is not None, round(z, 4)))
    _t4 = time.perf_counter(); prof["control"] += _t4 - _t3
    if k_step % 6 == 0:
        animate_arms(orch.now)
    prof["arms"] += time.perf_counter() - _t4
    if flow is not None:
        flow.update(orch.now, dt)
    # (자재 흐름 연출을 끈 경우) 적재물 표시: 4스텝마다, 보이는 것만 움직이고 바뀐 것만 숨긴다
    if flow is None and k_step % 4 == 0:
        for i, a in enumerate(orch.agents.values()):
            x, y = a.robot.position()
            kind = a.task.kind if (a.task and a.task.state in (TaskState.LOADED, TaskState.AT_STATION)) else None
            kind = "supply" if kind == "return" else kind
            prev = carry_shown[i]
            if prev and prev != kind:
                scene["carry"][i][prev].set_world_pose(position=np.array([x, y, -5.0]))
            hd = a.robot.heading()
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(hd)):
                if not bad_pose.get(a.id):
                    print(f"[warn] {a.id} invalid pose {x},{y},{hd}", flush=True)
                    bad_pose[a.id] = True
                continue
            if kind:
                scene["carry"][i][kind].set_world_pose(position=np.array([x, y, 0.17]), orientation=yaw_quat(hd))
            carry_shown[i] = kind
    pos = [r.position() for r in robots]
    for i in range(len(pos)):
        for j in range(i + 1, len(pos)):
            min_gap = min(min_gap, math.dist(pos[i], pos[j]))
    k_step += 1
    render = (not args.headless and k_step % max(1, args.speed) == 0) or \
             (rgb is not None and orch.now >= next_snap)
    _t5 = time.perf_counter()
    if poses is not None and render:
        poses.flush()
    world.step(render=render)
    prof["step_render" if render else "step"] += time.perf_counter() - _t5
    if rgb is not None and orch.now >= next_snap:
        if poses is not None:
            poses.flush()
        for _ in range(4):
            world.step(render=True)
        d = rgb.get_data()
        if d is not None and d.size:
            from PIL import Image
            Image.fromarray(d[:, :, :3]).save(OUT / f"factory_{int(orch.now):04d}.png")
        next_snap += args.snap_every
    if args.debug_at and orch.now >= args.debug_at:
        args.debug_at = 0
        for a_, r_ in zip(orch.agents.values(), robots):
            print(f"[dbg] {a_.id} {a_.phase.value:<10} node={r_.node} tgt={r_.target} nxt={r_.next_target} goal={a_.goal} "
                  f"route={a_.route[:3]} pos=({r_.position()[0]:.1f},{r_.position()[1]:.1f}) v={r_._v:.2f} "
                  f"scan={r_.safety} waits={orch.traffic.waits_for.get(a_.id)}", flush=True)
        if fork:
            print(f"[dbg] FORK pos=({fork.x:.1f},{fork.y:.1f}) held={fork.held}", flush=True)
    if orch.now >= next_status:
        done = sum(t.state == TaskState.DONE for t in orch.tasks)
        if flow is not None:
            print(f"[flow] t={orch.now:6.0f}s {flow.stats} busy_cells={[c.k for c in prod.cells if c.busy_until >= 0]}", flush=True)
        print(f"[status] t={orch.now:6.0f}s wall={time.time() - t0:6.1f}s finished={prod.finished} moves={done} "
              f"deadlocks={orch.deadlocks} scanner_stops={sum(r.safety_stops for r in robots)} "
              f"forklift_yield={getattr(fork, 'yielding', None)} forklift_backoffs={getattr(fork, 'backoffs', None)} prof={ {k: round(v, 1) for k, v in prof.items()} }",
              flush=True)
        next_status += 30.0

if args.trace:
    json.dump(trace, open(OUT / "trace.json", "w"))
if bridge is not None:
    bridge.close()
    print(f"[web] claimed={bridge.stats.claimed} resumed={bridge.stats.resumed} sent={bridge.stats.sent} held={bridge.stats.held} "
          f"failed={bridge.stats.failed}", flush=True)
log.commit()
done = [t for t in orch.tasks if t.state == TaskState.DONE]
report = {"sim_sec": round(orch.now, 1), "wall_sec": round(time.time() - t0, 1),
          "realtime_x": round(orch.now / max(time.time() - t0, 1e-6), 2),
          "finished": prod.finished, "moves": len(done), "deadlocks": orch.deadlocks,
          "scanner_stops": sum(r.safety_stops for r in robots), "min_center_gap_m": round(min_gap, 2),
          "flow": flow.stats if flow else None, "flow_fail": flow.fail_log[:3] if flow else None,
          "events": {k: v for k, v in log.counts.items() if k not in QUIET}}
print("[report] " + json.dumps(report, ensure_ascii=False), flush=True)
app.close()
