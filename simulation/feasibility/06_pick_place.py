"""UR10e + Robotiq 2F-85로 상자를 집어 옮겨 놓는 테스트. Lula IK로 목표 자세를 풀고 관절을 보간한다."""
import json
import re
import traceback

from isaacsim import SimulationApp

app = SimulationApp({"headless": True, "width": 1280, "height": 720})

from isaacsim.core.utils.extensions import enable_extension

enable_extension("isaacsim.robot_motion.motion_generation")
app.update()

import numpy as np
import omni.replicator.core as rep
from isaacsim.core.api import World
from isaacsim.core.api.objects import DynamicCuboid, FixedCuboid
from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
from isaacsim.core.utils.stage import add_reference_to_stage
from isaacsim.core.utils.types import ArticulationAction
from isaacsim.robot_motion.motion_generation import (
    ArticulationKinematicsSolver, LulaKinematicsSolver, get_supported_robots_with_lula_kinematics,
    interface_config_loader)
from isaacsim.storage.native import get_assets_root_path
from pxr import Usd

R = get_assets_root_path()
rep_ = {"supported": [r for r in get_supported_robots_with_lula_kinematics() if "ur" in r.lower()]}
print("[info] " + json.dumps(rep_), flush=True)

world = World(stage_units_in_meters=1.0, physics_dt=1 / 120, rendering_dt=1 / 30)
world.scene.add_default_ground_plane()
stage = world.stage

BASE = np.array([0.0, 0.0, 0.0])
prim = add_reference_to_stage(R + "/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", "/World/ur10e")
prim.GetVariantSet("Gripper").SetVariantSelection("Robotiq_2f_85")
SingleXFormPrim("/World/ur10e", position=BASE)

# 작업대 2개 + 상자
FixedCuboid("/World/TableA", position=np.array([0.7, 0.0, 0.2]), scale=np.array([0.4, 0.4, 0.4]), color=np.array([0.4, 0.4, 0.45]))
FixedCuboid("/World/TableB", position=np.array([0.0, 0.7, 0.2]), scale=np.array([0.4, 0.4, 0.4]), color=np.array([0.2, 0.45, 0.3]))
box = world.scene.add(DynamicCuboid("/World/Part", position=np.array([0.7, 0.0, 0.43]), scale=np.array([0.05, 0.05, 0.05]),
                                    color=np.array([0.9, 0.5, 0.1]), mass=0.1))

robot = world.scene.add(SingleArticulation("/World/ur10e", name="ur10e"))
world.reset()
dofs = list(robot.dof_names)
rep_["dofs"] = dofs
arm_idx = [dofs.index(n) for n in ["shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint", "wrist_1_joint", "wrist_2_joint", "wrist_3_joint"]]
finger = [i for i, n in enumerate(dofs) if n == "finger_joint"]
rep_["finger_idx"] = finger
lo, hi = robot.dof_properties["lower"], robot.dof_properties["upper"]
if finger:
    rep_["finger_limits"] = [float(lo[finger[0]]), float(hi[finger[0]])]

# 손가락 끝 prim 찾기 (tool0 대비 오프셋 계산용)
names = [str(p.GetPath()) for p in Usd.PrimRange(stage.GetPrimAtPath("/World/ur10e"))]
tool0 = next((n for n in names if n.endswith("tool0") or n.endswith("wrist_3_link")), None)
pads = [n for n in names if re.search(r"(left|right)_inner_finger$", n)]
rep_["grip_prims"] = [n for n in names if any(k in n.lower() for k in ("tool", "finger", "robotiq_base", "ee_link", "grasp"))][:30]
rep_["tool0"] = tool0
rep_["pads"] = pads[:6]

# IK
cfg = interface_config_loader.load_supported_lula_kinematics_solver_config("UR10e")
lula = LulaKinematicsSolver(**cfg)
lula.set_robot_base_pose(BASE, np.array([1.0, 0, 0, 0]))
ee_frame = "tool0" if "tool0" in lula.get_all_frame_names() else lula.get_all_frame_names()[-1]
rep_["ee_frame"] = ee_frame
ik = ArticulationKinematicsSolver(robot, lula, ee_frame)

DOWN = np.array([0.0, 1.0, 0.0, 0.0])  # tool z축이 아래를 보도록 x축 180도 회전 (w,x,y,z)

# tool0(FK) -> grip_frame 거리: 초기 상태에서는 USD 자세가 유효하므로 이때 한 번 잰다
from isaacsim.core.prims import RigidPrim

q_init = robot.get_joint_positions()[arm_idx]
t_fk, _ = lula.compute_forward_kinematics(ee_frame, q_init)
gf = SingleXFormPrim("/World/ur10e/ee_link/Robotiq_2F_85/base_link/grip_frame").get_world_pose()[0]
TIP_MEASURED = float(np.linalg.norm(gf - t_fk))
TIP = 0.155  # UR10e tool0 -> 2F-85 손가락 끝 (실측 0.242는 grip_frame 기준이라 과대)
rep_["tool_to_tip_m"] = round(TIP, 3)
rep_["tool0_fk_init"] = [round(float(v), 3) for v in t_fk]
fingers_rb = RigidPrim(pads[:2])  # 물리 엔진 기준 실제 위치

# 홈 자세: 팔을 위로 세워 작업대와 겹치지 않게 시작
HOME = np.array([0.0, -1.57, 1.57, -1.57, -1.57, 0.0])
robot.set_joint_positions(HOME, joint_indices=np.array(arm_idx))
for _ in range(30):
    robot.apply_action(ArticulationAction(joint_positions=HOME, joint_indices=np.array(arm_idx)))
    world.step(render=False)

cam = rep.create.camera(position=(1.8, -1.6, 1.3), look_at=(0.35, 0.3, 0.4))
rgb = rep.AnnotatorRegistry.get_annotator("rgb")
rgb.attach([rep.create.render_product(cam, (1280, 720))])


def snap(name):
    for _ in range(12):
        world.step(render=True)
    d = rgb.get_data()
    if d is not None and d.size:
        from PIL import Image
        Image.fromarray(d[:, :, :3]).save(name)


def grip(closed, steps=90):
    if not finger:
        return
    tgt = robot.get_joint_positions().copy()
    tgt[finger[0]] = hi[finger[0]] * (0.85 if closed else 0.0)
    for _ in range(steps):
        robot.apply_action(ArticulationAction(joint_positions=tgt[finger], joint_indices=np.array(finger)))
        world.step(render=False)


def move_to(pos, steps=180):
    """tool 끝(손가락 사이)이 pos에 오도록 tool0 목표를 잡고 IK → 관절 보간."""
    target = np.array(pos) + np.array([0, 0, TIP])
    action, ok = ik.compute_inverse_kinematics(target, DOWN)
    if not ok:
        return False
    q0 = robot.get_joint_positions()[arm_idx]
    q1 = np.array(action.joint_positions)[: len(arm_idx)] if len(action.joint_positions) >= 6 else None
    for k in range(1, steps + 1):
        q = q0 + (q1 - q0) * (k / steps)
        robot.apply_action(ArticulationAction(joint_positions=q, joint_indices=np.array(arm_idx)))
        world.step(render=False)
    for _ in range(30):
        world.step(render=False)
    return True


log = []
try:
    grip(False)
    bp = box.get_world_pose()[0]
    log.append(("pre", move_to(bp + [0, 0, 0.15])))
    log.append(("down", move_to(bp + [0, 0, 0.0])))
    rep_["tip_at_down"] = [[round(float(v),3) for v in p] for p in fingers_rb.get_world_poses()[0]]
    rep_["box_at_down"] = [round(float(v),3) for v in box.get_world_pose()[0]]
    grip(True)
    rep_["finger_after_close"] = round(float(robot.get_joint_positions()[finger[0]]),3)
    snap("grip_closed.png")
    log.append(("lift", move_to(bp + [0, 0, 0.25])))
    rep_["box_z_after_lift"] = round(float(box.get_world_pose()[0][2]), 3)
    log.append(("over_B", move_to([0.0, 0.7, 0.65])))
    log.append(("place", move_to([0.0, 0.7, 0.45])))
    grip(False)
    log.append(("retreat", move_to([0.0, 0.7, 0.7])))
    for _ in range(60):
        world.step(render=False)
    snap("placed.png")
except Exception:
    rep_["error"] = traceback.format_exc()[-1500:]

fp = box.get_world_pose()[0]
rep_["ik_steps"] = log
rep_["box_final"] = [round(float(v), 3) for v in fp]
rep_["placed_ok"] = bool(np.linalg.norm(fp[:2] - np.array([0.0, 0.7])) < 0.06 and 0.4 < fp[2] < 0.5)
print("[report] " + json.dumps(rep_, ensure_ascii=False), flush=True)
app.close()
