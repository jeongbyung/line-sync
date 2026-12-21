"""GUI 데모: UR10e+2F-85가 두 작업대 사이로 상자를 계속 옮기고, AMR 2대가 왕복하며, 컨베이어가 상자를 나른다.
창을 닫으면 종료된다."""
import math

from isaacsim import SimulationApp

app = SimulationApp({"headless": False, "width": 1920, "height": 1040})

from isaacsim.core.utils.extensions import enable_extension

enable_extension("isaacsim.robot_motion.motion_generation")
app.update()

import numpy as np
from isaacsim.core.api import World
from isaacsim.core.api.objects import DynamicCuboid, FixedCuboid
from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
from isaacsim.core.utils.stage import add_reference_to_stage
from isaacsim.core.utils.types import ArticulationAction
from isaacsim.core.utils.viewports import set_camera_view
from isaacsim.robot_motion.motion_generation import (ArticulationKinematicsSolver, LulaKinematicsSolver,
                                                     interface_config_loader)
from isaacsim.storage.native import get_assets_root_path
from pxr import Gf, PhysxSchema, UsdPhysics

R = get_assets_root_path()
world = World(stage_units_in_meters=1.0, physics_dt=1 / 60, rendering_dt=1 / 60)
world.scene.add_default_ground_plane()
stage = world.stage


def place(path, usd, pos, yaw=0.0):
    add_reference_to_stage(R + usd, path)
    q = [math.cos(math.radians(yaw) / 2), 0, 0, math.sin(math.radians(yaw) / 2)]
    SingleXFormPrim(path, position=np.array(pos), orientation=np.array(q))


# 로봇팔 + 작업대
arm_prim = add_reference_to_stage(R + "/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", "/World/ur10e")
arm_prim.GetVariantSet("Gripper").SetVariantSelection("Robotiq_2f_85")
FixedCuboid("/World/TableA", position=np.array([0.7, 0.0, 0.2]), scale=np.array([0.4, 0.4, 0.4]), color=np.array([0.4, 0.4, 0.45]))
FixedCuboid("/World/TableB", position=np.array([0.0, 0.7, 0.2]), scale=np.array([0.4, 0.4, 0.4]), color=np.array([0.2, 0.45, 0.3]))
part = world.scene.add(DynamicCuboid("/World/Part", name="part", position=np.array([0.7, 0.0, 0.43]), scale=np.array([0.05] * 3),
                                     color=np.array([0.9, 0.5, 0.1]), mass=0.1))

# 컨베이어 (표면 속도 벨트) + 흐르는 상자들
place("/World/Conveyor", "/Isaac/Props/Conveyors/ConveyorBelt_A08.usd", [1.2, -2.2, 0.0])
belt = FixedCuboid("/World/Belt", position=np.array([1.2, -2.2, 0.8]), scale=np.array([2.5, 0.6, 0.04]), color=np.array([0.1, 0.1, 0.1]))
bp = stage.GetPrimAtPath("/World/Belt")
UsdPhysics.RigidBodyAPI.Apply(bp)
bp.GetAttribute("physics:kinematicEnabled").Set(True)
sv = PhysxSchema.PhysxSurfaceVelocityAPI.Apply(bp)
sv.CreateSurfaceVelocityAttr().Set(Gf.Vec3f(0.25, 0.0, 0.0))
sv.CreateSurfaceVelocityEnabledAttr().Set(True)
crates = [world.scene.add(DynamicCuboid(f"/World/Crate{i}", name=f"crate{i}", position=np.array([0.1 + 0.6 * i, -2.2, 0.95]),
                                        scale=np.array([0.2, 0.2, 0.15]), color=np.array([0.2, 0.4, 0.8]), mass=1.0))
          for i in range(3)]

# AMR 2대
place("/World/AMR1", "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", [-2.5, -1.0, 0.0])
place("/World/AMR2", "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", [-2.5, 1.2, 0.0])
amrs = [world.scene.add(SingleArticulation(p, name=n)) for p, n in [("/World/AMR1", "amr1"), ("/World/AMR2", "amr2")]]
robot = world.scene.add(SingleArticulation("/World/ur10e", name="ur10e"))

world.reset()
set_camera_view(eye=np.array([3.2, -4.2, 2.6]), target=np.array([0.0, -0.5, 0.4]))

dofs = list(robot.dof_names)
arm_idx = np.array([dofs.index(n) for n in ["shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint",
                                            "wrist_1_joint", "wrist_2_joint", "wrist_3_joint"]])
finger = dofs.index("finger_joint")
f_hi = robot.dof_properties["upper"][finger]
wheels = [[i for i, n in enumerate(a.dof_names) if "wheel" in n] for a in amrs]

lula = LulaKinematicsSolver(**interface_config_loader.load_supported_lula_kinematics_solver_config("UR10e"))
lula.set_robot_base_pose(np.zeros(3), np.array([1.0, 0, 0, 0]))
ik = ArticulationKinematicsSolver(robot, lula, "tool0")
DOWN = np.array([0.0, 1.0, 0.0, 0.0])
TIP = 0.155
HOME = np.array([0.0, -1.57, 1.57, -1.57, -1.57, 0.0])
robot.set_joint_positions(HOME, joint_indices=arm_idx)

tick = 0


def step():
    """한 프레임: AMR 왕복 + 컨베이어 상자 재배치 + 물리/렌더."""
    global tick
    tick += 1
    phase = 1.0 if (tick // 300) % 2 == 0 else -1.0  # 5초마다 방향 전환
    for a, w in zip(amrs, wheels):
        v = np.zeros(a.num_dof)
        v[w] = 3.0 * phase
        a.apply_action(ArticulationAction(joint_velocities=v))
    for c in crates:
        p = c.get_world_pose()[0]
        if p[0] > 2.4 or p[2] < 0.5:
            c.set_world_pose(position=np.array([0.0, -2.2, 0.95]))
            c.set_linear_velocity(np.zeros(3))
    world.step(render=True)
    return app.is_running()


def hold(n):
    for _ in range(n):
        if not step():
            return False
    return True


def grip(closed):
    t = np.array([f_hi * (0.85 if closed else 0.0)])
    for _ in range(60):
        robot.apply_action(ArticulationAction(joint_positions=t, joint_indices=np.array([finger])))
        if not step():
            return False
    return True


def move_to(pos, n=150):
    action, ok = ik.compute_inverse_kinematics(np.array(pos) + np.array([0, 0, TIP]), DOWN)
    if not ok:
        return True
    q0 = robot.get_joint_positions()[arm_idx]
    q1 = np.array(action.joint_positions)[:6]
    for k in range(1, n + 1):
        s = 0.5 - 0.5 * math.cos(math.pi * k / n)  # 부드러운 가감속
        robot.apply_action(ArticulationAction(joint_positions=q0 + (q1 - q0) * s, joint_indices=arm_idx))
        if not step():
            return False
    return hold(20)


spots = [np.array([0.7, 0.0, 0.425]), np.array([0.0, 0.7, 0.425])]
src = 0
hold(60)
while app.is_running():
    a, b = spots[src], spots[1 - src]
    seq = [lambda: grip(False), lambda: move_to(a + [0, 0, 0.15]), lambda: move_to(a), lambda: grip(True),
           lambda: move_to(a + [0, 0, 0.25]), lambda: move_to(b + [0, 0, 0.25]), lambda: move_to(b),
           lambda: grip(False), lambda: move_to(b + [0, 0, 0.2])]
    for f in seq:
        if not f():
            break
    src = 1 - src
app.close()
