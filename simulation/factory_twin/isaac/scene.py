"""레이아웃 JSON으로 Isaac Sim 셀 씬을 자동 생성한다.

- 차선: 양방향=회색, 일방통행=노란색 띠 (+ 진행 방향 쪽 끝에 작은 표시)
- 노드: 종류별 색 원판 (주차=파랑, 픽업=주황, 스테이션=초록, 버퍼=하늘)
- 스테이션: UR10e(+Robotiq 2F-85)와 컨베이어
- 픽업: 작업대 위 KLT 상자
- AMR: iw_hub, 주차 노드에서 J1을 바라보게 배치
"""
from __future__ import annotations

import math

import numpy as np

from ..graph import Layout

KIND_COLOR = {"park": (0.2, 0.35, 0.8), "pickup": (0.95, 0.55, 0.1), "station": (0.2, 0.7, 0.3),
              "buffer": (0.3, 0.7, 0.85), "junction": (0.5, 0.5, 0.5), "lane": (0.4, 0.4, 0.4)}


def yaw_quat(yaw: float) -> np.ndarray:
    return np.array([math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)])


def build_scene(world, layout: Layout, n_amr: int, assets_root: str):
    from isaacsim.core.api.objects import FixedCuboid, VisualCuboid, VisualCylinder
    from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
    from isaacsim.core.utils.stage import add_reference_to_stage

    world.scene.add_default_ground_plane()
    N = layout.nodes

    # ---- 조명 ----
    from pxr import Gf, UsdLux
    stage = world.stage
    sun = UsdLux.DistantLight.Define(stage, "/World/Lights/Sun")
    sun.CreateIntensityAttr(2500)
    sun.AddRotateXYZOp().Set(Gf.Vec3f(-50, 0, 30))
    dome = UsdLux.DomeLight.Define(stage, "/World/Lights/Dome")
    dome.CreateIntensityAttr(600)

    # ---- 차선 ----
    done = set()
    for a, nbrs in layout.adj.items():
        for b in nbrs:
            if (b, a) in done:
                continue
            two_way = a in layout.adj[b]
            pa, pb = N[a], N[b]
            mx, my = (pa.x + pb.x) / 2, (pa.y + pb.y) / 2
            L = math.hypot(pb.x - pa.x, pb.y - pa.y)
            yaw = math.atan2(pb.y - pa.y, pb.x - pa.x)
            col = (0.45, 0.45, 0.45) if two_way else (0.95, 0.8, 0.1)
            VisualCuboid(f"/World/Lanes/{a}_{b}", position=np.array([mx, my, 0.003]), orientation=yaw_quat(yaw),
                         scale=np.array([L, 0.18, 0.004]), color=np.array(col))
            if not two_way:   # 진행 방향 표시: 도착 쪽 3/4 지점의 짧은 가로 막대 2개
                for f in (0.62, 0.72):
                    VisualCuboid(f"/World/Lanes/{a}_{b}_dir{int(f*100)}",
                                 position=np.array([pa.x + (pb.x - pa.x) * f, pa.y + (pb.y - pa.y) * f, 0.006]),
                                 orientation=yaw_quat(yaw), scale=np.array([0.08, 0.45, 0.006]),
                                 color=np.array((0.95, 0.8, 0.1)))
            done.add((a, b))

    # ---- 노드 ----
    for nid, n in N.items():
        r = 0.55 if n.kind in ("station", "park", "pickup", "buffer") else 0.3
        VisualCylinder(f"/World/Nodes/{nid}", position=np.array([n.x, n.y, 0.006]), radius=r, height=0.008,
                       color=np.array(KIND_COLOR.get(n.kind, (0.5, 0.5, 0.5))))

    # ---- 스테이션: 로봇팔 + 컨베이어 ----
    for sid in layout.stations:
        s = N[sid]
        arm = add_reference_to_stage(assets_root + "/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", f"/World/Station_{sid}/arm")
        arm.GetVariantSet("Gripper").SetVariantSelection("Robotiq_2f_85")
        SingleXFormPrim(f"/World/Station_{sid}/arm", position=np.array([s.x + 1.15, s.y, 0.45]),
                        orientation=yaw_quat(math.pi))
        FixedCuboid(f"/World/Station_{sid}/pedestal", position=np.array([s.x + 1.15, s.y, 0.225]),
                    scale=np.array([0.35, 0.35, 0.45]), color=np.array((0.25, 0.25, 0.28)))
        add_reference_to_stage(assets_root + "/Isaac/Props/Conveyors/ConveyorBelt_A08.usd", f"/World/Station_{sid}/conveyor")
        SingleXFormPrim(f"/World/Station_{sid}/conveyor", position=np.array([s.x + 3.4, s.y, 0.0]))

    # ---- 픽업 작업대 + KLT ----
    klt = assets_root + "/Isaac/Props/KLT_Bin/small_KLT_visual.usd"
    for pid in layout.nodes_of_kind("pickup"):
        p = N[pid]
        side = -1.3
        FixedCuboid(f"/World/Pickup_{pid}/table", position=np.array([p.x + side, p.y, 0.35]),
                    scale=np.array([0.8, 1.2, 0.7]), color=np.array((0.45, 0.35, 0.25)))
        for k, dy in enumerate((-0.3, 0.3)):
            add_reference_to_stage(klt, f"/World/Pickup_{pid}/klt{k}")
            SingleXFormPrim(f"/World/Pickup_{pid}/klt{k}", position=np.array([p.x + side, p.y + dy, 0.71]))

    # ---- AMR ----
    parks = layout.nodes_of_kind("park")
    arts, carry = [], []
    for i in range(n_amr):
        pk = N[parks[i]]
        nb = N[next(iter(layout.adj[parks[i]]))]
        yaw = math.atan2(nb.y - pk.y, nb.x - pk.x)
        path = f"/World/AMR{i + 1}"
        add_reference_to_stage(assets_root + "/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", path)
        SingleXFormPrim(path, position=np.array([pk.x, pk.y, 0.0]), orientation=yaw_quat(yaw))
        arts.append(world.scene.add(SingleArticulation(path, name=f"amr{i + 1}")))
        add_reference_to_stage(klt, f"/World/Carry{i + 1}")
        carry.append(SingleXFormPrim(f"/World/Carry{i + 1}", position=np.array([pk.x, pk.y, -5.0])))
    return {"parks": parks, "arts": arts, "carry": carry}
