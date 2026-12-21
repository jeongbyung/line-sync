"""iw_hub 바퀴 반지름·바퀴 간격 실측: 직진 4초, 제자리 회전 4초."""
import json
import math

from isaacsim import SimulationApp

app = SimulationApp({"headless": True})
import numpy as np
from isaacsim.core.api import World
from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
from isaacsim.core.utils.stage import add_reference_to_stage
from isaacsim.core.utils.types import ArticulationAction
from isaacsim.storage.native import get_assets_root_path

R = get_assets_root_path()
world = World(stage_units_in_meters=1.0, physics_dt=1 / 60, rendering_dt=1 / 60)
world.scene.add_default_ground_plane()
add_reference_to_stage(R + "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", "/World/amr")
amr = world.scene.add(SingleArticulation("/World/amr", name="amr"))
world.reset()
names = list(amr.dof_names)
L, Rw = names.index("left_wheel_joint"), names.index("right_wheel_joint")


def yaw(q):
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def drive(wl, wr, sec):
    v = np.zeros(amr.num_dof)
    v[L], v[Rw] = wl, wr
    for _ in range(int(sec * 60)):
        amr.apply_action(ArticulationAction(joint_velocities=v))
        world.step(render=False)


out = {}
for _ in range(30):
    world.step(render=False)
p0, q0 = amr.get_world_pose()
drive(5.0, 5.0, 4.0)
p1, q1 = amr.get_world_pose()
d = float(np.linalg.norm(p1[:2] - p0[:2]))
out["straight_m"] = round(d, 3)
out["wheel_radius"] = round(d / (5.0 * 4.0), 4)
out["heading_drift_deg"] = round(math.degrees(yaw(q1) - yaw(q0)), 2)
out["forward_axis"] = [round(float(v), 3) for v in (p1[:2] - p0[:2]) / max(d, 1e-6)]
drive(0, 0, 1.0)
_, qa = amr.get_world_pose()
drive(-3.0, 3.0, 4.0)
_, qb = amr.get_world_pose()
dyaw = (yaw(qb) - yaw(qa) + math.pi) % (2 * math.pi) - math.pi
# 4초 동안 회전량이 2π를 넘을 수 있으니 짧게 다시
drive(0, 0, 1.0)
_, qc = amr.get_world_pose()
drive(-3.0, 3.0, 1.0)
_, qd = amr.get_world_pose()
dyaw1 = (yaw(qd) - yaw(qc) + math.pi) % (2 * math.pi) - math.pi
r = out["wheel_radius"]
# 제자리 회전: omega = r*(wr-wl)/track
out["yaw_rate_dps"] = round(math.degrees(dyaw1), 2)
out["track_width"] = round(r * 6.0 / abs(dyaw1), 4) if dyaw1 else None
out["left_positive_is_ccw"] = dyaw1 > 0
print("[calib] " + json.dumps(out), flush=True)
app.close()
