"""AMR 2대 + UR10e + 컨베이어 + 부품 상자 씬을 만들고, 각각 움직이는지 확인한 뒤 이미지를 남긴다."""
import json
import math
import traceback

from isaacsim import SimulationApp

app = SimulationApp({"headless": True, "width": 1280, "height": 720})

import numpy as np
import omni.usd
from isaacsim.core.api import World
from isaacsim.core.api.objects import DynamicCuboid
from isaacsim.core.utils.stage import add_reference_to_stage
from isaacsim.core.utils.types import ArticulationAction
from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
from isaacsim.storage.native import get_assets_root_path
from pxr import Usd, UsdGeom

R = get_assets_root_path()
report = {}

world = World(stage_units_in_meters=1.0, physics_dt=1 / 60, rendering_dt=1 / 30)
world.scene.add_default_ground_plane()
stage = omni.usd.get_context().get_stage()


def bbox(path):
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    r = cache.ComputeWorldBound(stage.GetPrimAtPath(path)).ComputeAlignedRange()
    return [list(map(lambda v: round(v, 3), r.GetMin())), list(map(lambda v: round(v, 3), r.GetMax()))]


def place(path, usd, pos, yaw_deg=0.0):
    add_reference_to_stage(R + usd, path)
    q = [math.cos(math.radians(yaw_deg) / 2), 0, 0, math.sin(math.radians(yaw_deg) / 2)]
    SingleXFormPrim(path, position=np.array(pos), orientation=np.array(q))


# --- 배치 ---
place("/World/AMR1", "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", [-3.0, -1.0, 0.0])
place("/World/AMR2", "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", [-3.0, 1.5, 0.0])
place("/World/Arm", "/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", [0.0, 0.0, 0.8])
place("/World/Conveyor", "/Isaac/Props/Conveyors/ConveyorBelt_A08.usd", [1.5, 0.0, 0.0])
pedestal = DynamicCuboid("/World/Pedestal", position=np.array([0, 0, 0.4]), scale=np.array([0.4, 0.4, 0.8]),
                         color=np.array([0.3, 0.3, 0.3]), mass=500.0)

for p in ["/World/AMR1", "/World/Arm", "/World/Conveyor"]:
    report[f"bbox{p}"] = bbox(p)

amr1 = world.scene.add(SingleArticulation("/World/AMR1", name="amr1"))
amr2 = world.scene.add(SingleArticulation("/World/AMR2", name="amr2"))
arm = world.scene.add(SingleArticulation("/World/Arm", name="arm"))

# 컨베이어 위 상자 (윗면 높이에 맞춰 떨어뜨림)
top_z = report["bbox/World/Conveyor"][1][2]
cx = (report["bbox/World/Conveyor"][0][0] + report["bbox/World/Conveyor"][1][0]) / 2
cy = (report["bbox/World/Conveyor"][0][1] + report["bbox/World/Conveyor"][1][1]) / 2
box = world.scene.add(DynamicCuboid("/World/Part", position=np.array([cx, cy, top_z + 0.1]),
                                    scale=np.array([0.15, 0.15, 0.15]), color=np.array([0.9, 0.5, 0.1]), mass=0.5))

world.reset()
report["amr_dofs"] = list(amr1.dof_names)
report["arm_dofs"] = list(arm.dof_names)

# --- 카메라 ---
import omni.replicator.core as rep

cam = rep.create.camera(position=(4.5, -5.5, 4.0), look_at=(-0.5, 0.0, 0.3))
rp = rep.create.render_product(cam, (1280, 720))
rgb = rep.AnnotatorRegistry.get_annotator("rgb")
rgb.attach([rp])


def save(name):
    for _ in range(3):
        world.step(render=True)
    data = rgb.get_data()
    if data is not None and data.size:
        from PIL import Image
        Image.fromarray(data[:, :, :3]).save(name)
        report[f"img_{name}"] = "ok"


save("scene_t0.png")

# --- 동작 테스트 ---
p0_amr = amr1.get_world_pose()[0].copy()
p0_box = box.get_world_pose()[0].copy()

wheel_idx = [i for i, n in enumerate(amr1.dof_names) if "wheel" in n.lower()]
report["amr_wheel_dofs"] = [amr1.dof_names[i] for i in wheel_idx]

try:
    arm_target = np.array([0.0, -1.2, 1.4, -1.8, -1.57, 0.0])[: arm.num_dof]
    for i in range(240):  # 4초
        if wheel_idx:
            vel = np.zeros(amr1.num_dof)
            vel[wheel_idx] = 4.0
            amr1.apply_action(ArticulationAction(joint_velocities=vel))
        arm.apply_action(ArticulationAction(joint_positions=arm_target))
        world.step(render=(i % 2 == 0))
except Exception:
    report["motion_error"] = traceback.format_exc()

p1_amr = amr1.get_world_pose()[0]
p1_box = box.get_world_pose()[0]
report["amr1_moved_m"] = round(float(np.linalg.norm(p1_amr[:2] - p0_amr[:2])), 3)
report["box_moved_m"] = round(float(np.linalg.norm(p1_box[:2] - p0_box[:2])), 3)
report["box_z"] = [round(float(p0_box[2]), 3), round(float(p1_box[2]), 3)]
report["arm_joint_err"] = round(float(np.abs(arm.get_joint_positions() - arm_target).max()), 3)

# 컨베이어에 표면 속도/그래프가 있는지
conv_attrs = []
for prim in Usd.PrimRange(stage.GetPrimAtPath("/World/Conveyor")):
    for a in prim.GetAttributes():
        n = a.GetName().lower()
        if "velocity" in n or "conveyor" in n:
            conv_attrs.append(f"{prim.GetPath()}.{a.GetName()}")
report["conveyor_attrs"] = conv_attrs[:15]

save("scene_t4.png")
print("[report] " + json.dumps(report, ensure_ascii=False), flush=True)
app.close()
