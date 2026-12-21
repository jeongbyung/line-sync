"""Isaac Sim에서 관제 로직으로 AMR을 구동한다.

  ~/env_isaacsim/bin/python isaac_run.py --headless --duration 300      # 검증 (스냅샷 이미지 저장)
  ~/env_isaacsim/bin/python isaac_run.py --amr 3                        # GUI로 보기
  (ROS 2 토픽을 내려면 먼저 source /opt/ros/jazzy/setup.bash 하고 --ros)
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--layout", default="cell_loop")
ap.add_argument("--amr", type=int, default=3)
ap.add_argument("--rate", type=float, default=150.0)
ap.add_argument("--duration", type=float, default=0.0, help="시뮬레이션 초 (0이면 창을 닫을 때까지)")
ap.add_argument("--headless", action="store_true")
ap.add_argument("--ros", action="store_true")
ap.add_argument("--snap-every", type=float, default=0.0, help="headless에서 N초마다 이미지 저장")
ap.add_argument("--seed", type=int, default=3)
args = ap.parse_args()

from isaacsim import SimulationApp

app = SimulationApp({"headless": args.headless, "width": 1920, "height": 1040})

import numpy as np
from isaacsim.core.api import World
from isaacsim.storage.native import get_assets_root_path

from factory_twin.dispatcher import Task, TaskState
from factory_twin.events import EventBus, EventLog
from factory_twin.graph import Layout
from factory_twin.interlock import Station
from factory_twin.isaac.amr import IsaacAMR
from factory_twin.isaac.scene import build_scene, yaw_quat
from factory_twin.orchestrator import Config, Orchestrator

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

layout = Layout.load(ROOT / "layouts" / f"{args.layout}.json")
world = World(stage_units_in_meters=1.0, physics_dt=1 / 60, rendering_dt=1 / 60)
scene = build_scene(world, layout, args.amr, get_assets_root_path())
world.reset()

robots = [IsaacAMR(f"AMR{i + 1}", layout, scene["parks"][i], art) for i, art in enumerate(scene["arts"])]
for r in robots:
    r.sense()
stations = [Station(sid, sid, transfer_sec=v.get("transfer_sec", 12.0)) for sid, v in layout.stations.items()]
bus = EventBus()
log = EventLog(str(OUT / "isaac_events.sqlite"), run_id=f"isaac-{args.layout}-n{args.amr}-{int(time.time())}")
bus.subscribe(log)
bus.subscribe(lambda e: print(f"[ev] {e['t']:7.1f} {e['type']:<18} {e.get('robot', '') or ''} {e.get('task', '') or ''}"
                              f" {e.get('how', '')}", flush=True) if e["type"] != "TASK_CREATED" else None)
orch = Orchestrator(layout, robots, stations, Config(speed=0.8), bus)

# ---- ROS 2 (선택) ----
if args.ros:
    from factory_twin.isaac.ros import add_ros_graph
    add_ros_graph([f"/World/AMR{i + 1}" for i in range(args.amr)])

# ---- 카메라 ----
from isaacsim.core.utils.viewports import set_camera_view

set_camera_view(eye=np.array([0.0, -13.0, 13.0]), target=np.array([0.5, 0.8, 0.0]))
rgb = None
if args.headless and args.snap_every > 0:
    import omni.replicator.core as rep
    cam = rep.create.camera(position=(0.0, -12.0, 14.0), look_at=(0.5, 0.8, 0.0))
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach([rep.create.render_product(cam, (1280, 720))])

rng = random.Random(args.seed)
pickups = layout.nodes_of_kind("pickup")
st_node = next(iter(orch.stations))
next_arrival = 5.0
k = 0
dt = 1 / 60
min_gap = 99.0
next_snap = args.snap_every
t0 = time.time()

while app.is_running():
    if args.duration and orch.now >= args.duration:
        break
    while orch.now >= next_arrival:
        k += 1
        orch.submit(Task(f"T{k:04d}", rng.choice(pickups), st_node, created=orch.now, due=orch.now + 240))
        next_arrival += rng.expovariate(args.rate / 3600)
    for r in robots:
        r.sense()
    orch.tick(dt)
    for r in robots:
        r.control(dt)
    # 싣고 있는 상자 표시
    for i, a in enumerate(orch.agents.values()):
        x, y = a.robot.position()
        loaded = a.task is not None and a.task.state in (TaskState.LOADED, TaskState.AT_STATION)
        scene["carry"][i].set_world_pose(position=np.array([x, y, 0.16 if loaded else -5.0]),
                                         orientation=yaw_quat(a.robot.heading()))
    # 물리적 최소 간격 (몸체 중심 거리)
    pos = [r.position() for r in robots]
    for i in range(len(pos)):
        for j in range(i + 1, len(pos)):
            min_gap = min(min_gap, math.dist(pos[i], pos[j]))
    # OmniGraph(ROS 발행)는 render 스텝에서만 실행된다
    render = not args.headless or args.ros or (rgb is not None and orch.now >= next_snap)
    world.step(render=render)
    if rgb is not None and orch.now >= next_snap:
        for _ in range(4):
            world.step(render=True)
        d = rgb.get_data()
        if d is not None and d.size:
            from PIL import Image
            Image.fromarray(d[:, :, :3]).save(OUT / f"snap_{int(orch.now):04d}.png")
        next_snap += args.snap_every

log.commit()
done = [t for t in orch.tasks if t.state == TaskState.DONE]
report = {
    "sim_sec": round(orch.now, 1), "wall_sec": round(time.time() - t0, 1), "tasks": len(orch.tasks),
    "done": len(done), "throughput_per_h": round(len(done) / max(orch.now, 1) * 3600, 1),
    "deadlocks": orch.deadlocks, "min_center_gap_m": round(min_gap, 2),
    "travel_m": {r.id: round(r.travel_m, 1) for r in robots},
    "events": log.counts,
}
print("[report] " + json.dumps(report, ensure_ascii=False), flush=True)
app.close()
