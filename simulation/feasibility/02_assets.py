"""에셋 루트에서 AMR·로봇팔·컨베이어 후보를 찾아 목록으로 남긴다."""
import json
import sys

from isaacsim import SimulationApp

app = SimulationApp({"headless": True})

import omni.client
from isaacsim.storage.native import get_assets_root_path

root = get_assets_root_path()
print(f"[assets] root = {root}", flush=True)


def ls(path):
    res, entries = omni.client.list(path)
    if res != omni.client.Result.OK:
        return None
    return sorted(e.relative_path for e in entries)


found = {}
for sub in ["/Isaac/Robots", "/Isaac/Props", "/Isaac/Environments"]:
    found[sub] = ls(root + sub)
    print(f"[ls] {sub}: {found[sub]}", flush=True)

# 한 단계 더: 로봇 제조사 폴더 안
deep = {}
for name in found.get("/Isaac/Robots") or []:
    deep[name] = ls(f"{root}/Isaac/Robots/{name}")
print("[robots-deep] " + json.dumps(deep, ensure_ascii=False), flush=True)

conv = {}
for name in found.get("/Isaac/Props") or []:
    if "onvey" in name.lower() or "factory" in name.lower() or "warehouse" in name.lower():
        conv[name] = ls(f"{root}/Isaac/Props/{name}")
print("[props-deep] " + json.dumps(conv, ensure_ascii=False), flush=True)

with open("assets_listing.json", "w") as f:
    json.dump({"root": root, "top": found, "robots": deep, "props": conv}, f, ensure_ascii=False, indent=1)
app.close()
sys.exit(0)
