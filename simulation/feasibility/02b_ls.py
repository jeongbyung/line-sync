from isaacsim import SimulationApp
app = SimulationApp({"headless": True})
import omni.client
from isaacsim.storage.native import get_assets_root_path
r = get_assets_root_path()
for p in ["/Isaac/Robots/Idealworks/iwhub", "/Isaac/Robots/NVIDIA/NovaCarter", "/Isaac/Robots/UniversalRobots/ur10e", "/Isaac/Robots/UniversalRobots/ur5e", "/Isaac/Environments/Simple_Warehouse", "/Isaac/Environments/Digital_Twin_Warehouse", "/Isaac/Props/KLT_Bin"]:
    res, e = omni.client.list(r + p)
    print("[ls]", p, sorted(x.relative_path for x in e) if res == omni.client.Result.OK else res, flush=True)
app.close()
