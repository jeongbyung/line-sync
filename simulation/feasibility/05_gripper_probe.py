"""UR 에셋의 variant(그리퍼 옵션)와 관련 확장/클래스 존재 여부를 확인한다."""
from isaacsim import SimulationApp

app = SimulationApp({"headless": True})

import omni.client
from isaacsim.storage.native import get_assets_root_path
from pxr import Usd

R = get_assets_root_path()
for p in ["/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", "/Isaac/Robots/UniversalRobots/ur10/ur10.usd"]:
    stage = Usd.Stage.Open(R + p)
    if not stage:
        print("[variant]", p, "open failed", flush=True)
        continue
    prim = stage.GetDefaultPrim()
    vs = prim.GetVariantSets()
    out = {n: (vs.GetVariantSet(n).GetVariantNames(), vs.GetVariantSet(n).GetVariantSelection()) for n in vs.GetNames()}
    print("[variant]", p, prim.GetPath(), out, flush=True)

for p in ["/Isaac/Robots/UniversalRobots/ur10e/configuration", "/Isaac/Robots/UniversalRobots/ur10", "/Isaac/Robots/Robotiq/2F-85",
          "/Isaac/Robots/Robotiq/Hand-E"]:
    res, e = omni.client.list(R + p)
    print("[ls]", p, sorted(x.relative_path for x in e) if res == omni.client.Result.OK else res, flush=True)

mods = ["isaacsim.robot.surface_gripper", "isaacsim.robot.manipulators", "isaacsim.robot.manipulators.examples",
        "isaacsim.robot_motion.motion_generation", "isaacsim.robot.manipulators.grippers"]
import importlib
from isaacsim.core.utils.extensions import enable_extension
for m in ["isaacsim.robot.surface_gripper", "isaacsim.robot.manipulators", "isaacsim.robot.manipulators.examples",
          "isaacsim.robot_motion.motion_generation"]:
    try:
        enable_extension(m)
    except Exception as ex:
        print("[ext-fail]", m, ex, flush=True)
app.update()
for m in mods:
    try:
        mod = importlib.import_module(m)
        print("[mod]", m, [n for n in dir(mod) if not n.startswith("_")][:40], flush=True)
    except Exception as ex:
        print("[mod-fail]", m, type(ex).__name__, ex, flush=True)
app.close()
