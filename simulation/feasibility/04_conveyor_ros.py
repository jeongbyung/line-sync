"""컨베이어 표면 속도 + ROS 2 브리지(/clock, AMR odom) 확인. 30초 동안 실행된다."""
import json
import math
import time

from isaacsim import SimulationApp

app = SimulationApp({"headless": True})

from isaacsim.core.utils.extensions import enable_extension

enable_extension("isaacsim.ros2.bridge")
app.update()

import numpy as np
import omni.graph.core as og
from isaacsim.core.api import World
from isaacsim.core.api.objects import DynamicCuboid, FixedCuboid
from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
from isaacsim.core.utils.stage import add_reference_to_stage
from isaacsim.storage.native import get_assets_root_path
from pxr import PhysxSchema, UsdPhysics, Gf

R = get_assets_root_path()
report = {}
world = World(stage_units_in_meters=1.0)
world.scene.add_default_ground_plane()
stage = world.stage

# 벨트: 컨베이어 윗면 높이의 얇은 판에 표면 속도를 준다
belt = FixedCuboid("/World/Belt", position=np.array([0.0, 0.0, 0.8]), scale=np.array([2.5, 0.6, 0.05]),
                   color=np.array([0.15, 0.15, 0.15]))
bprim = stage.GetPrimAtPath("/World/Belt")
UsdPhysics.RigidBodyAPI.Apply(bprim)
bprim.GetAttribute("physics:kinematicEnabled").Set(True)
sv = PhysxSchema.PhysxSurfaceVelocityAPI.Apply(bprim)
sv.CreateSurfaceVelocityAttr().Set(Gf.Vec3f(0.3, 0.0, 0.0))  # 0.3 m/s, +x
sv.CreateSurfaceVelocityEnabledAttr().Set(True)

box = world.scene.add(DynamicCuboid("/World/Part", position=np.array([-1.0, 0.0, 0.95]),
                                    scale=np.array([0.15, 0.15, 0.15]), mass=0.5))

add_reference_to_stage(R + "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", "/World/amr1")
SingleXFormPrim("/World/amr1", position=np.array([-3.0, -2.0, 0.0]))

# ROS 2: /clock + /amr1/odom + /amr1/tf
og.Controller.edit(
    {"graph_path": "/World/ROS", "evaluator_name": "execution"},
    {
        og.Controller.Keys.CREATE_NODES: [
            ("tick", "omni.graph.action.OnPlaybackTick"),
            ("simtime", "isaacsim.core.nodes.IsaacReadSimulationTime"),
            ("clock", "isaacsim.ros2.bridge.ROS2PublishClock"),
            ("odom_c", "isaacsim.core.nodes.IsaacComputeOdometry"),
            ("odom", "isaacsim.ros2.bridge.ROS2PublishOdometry"),
        ],
        og.Controller.Keys.SET_VALUES: [
            ("odom_c.inputs:chassisPrim", ["/World/amr1"]),
            ("odom.inputs:nodeNamespace", "amr1"),
            ("odom.inputs:odomFrameId", "amr1/odom"),
            ("odom.inputs:chassisFrameId", "amr1/base_link"),
        ],
        og.Controller.Keys.CONNECT: [
            ("tick.outputs:tick", "clock.inputs:execIn"),
            ("simtime.outputs:simulationTime", "clock.inputs:timeStamp"),
            ("tick.outputs:tick", "odom_c.inputs:execIn"),
            ("odom_c.outputs:execOut", "odom.inputs:execIn"),
            ("odom_c.outputs:linearVelocity", "odom.inputs:linearVelocity"),
            ("odom_c.outputs:angularVelocity", "odom.inputs:angularVelocity"),
            ("odom_c.outputs:position", "odom.inputs:position"),
            ("odom_c.outputs:orientation", "odom.inputs:orientation"),
            ("simtime.outputs:simulationTime", "odom.inputs:timeStamp"),
        ],
    },
)

world.reset()
world.play()
p0 = box.get_world_pose()[0].copy()
print("[ready] ros graph up", flush=True)
t_end = time.time() + 30
steps = 0
while time.time() < t_end:
    world.step(render=True)
    steps += 1
p1 = box.get_world_pose()[0]
report["steps"] = steps
report["sim_time"] = round(world.current_time, 2)
report["box_dx_m"] = round(float(p1[0] - p0[0]), 3)
report["box_z"] = round(float(p1[2]), 3)
print("[report] " + json.dumps(report), flush=True)
app.close()
