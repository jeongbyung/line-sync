"""Isaac Sim headless 부팅 + 에셋 루트 확인."""
import time

t0 = time.time()
from isaacsim import SimulationApp

app = SimulationApp({"headless": True})
print(f"[boot] SimulationApp ready in {time.time() - t0:.1f}s", flush=True)

from isaacsim.storage.native import get_assets_root_path

root = get_assets_root_path()
print(f"[assets] root = {root}", flush=True)

from isaacsim.core.api import World

world = World(stage_units_in_meters=1.0)
world.scene.add_default_ground_plane()
world.reset()
for _ in range(60):
    world.step(render=False)
print(f"[sim] stepped 60 frames, t={world.current_time:.2f}s", flush=True)
app.close()
