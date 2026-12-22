"""공장 규모 Isaac 씬: layoutgen이 만든 factory 레이아웃(JSON)으로 실제 공장처럼 보이는 씬을 만든다.

- 건물: 콘크리트 바닥 타일, 북·동·서 벽과 기둥 (카메라 쪽 남벽은 단면으로 비움)
- 바닥 표시: 노란 차선 경계선 + 흰 진행 방향 화살표, 도크·주차·충전 칸 표시
- 창고 A/B/C: 랙(프레임+선반) + 크레이트, 도크 앞 팔레트
- 조립 셀: 바닥 구역 + 안전 펜스 + 컨베이어 라인 + 이송 로봇팔(입구) + 조립 로봇 2대
- 도어 탈거장(A)·도어 장착장(완성 도어): 도어를 세워 둔 거치대. 충전소 기둥, 지게차
- AMR: iw_hub (주차/충전 칸에서 출발), 작업 종류별 적재물 표시용 프림
"""
from __future__ import annotations

import math

import numpy as np

from ..graph import Layout

P = "/Isaac/Environments/Simple_Warehouse/Props/"
# 저장소 안의 도어 에셋 (Builder.ref는 에셋 루트를 붙이므로 절대 경로는 따로 처리)
import os as _os
DOOR = "file:" + _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", "..", "assets", "door")) + "/"
YELLOW = (0.95, 0.75, 0.05)
WHITE = (0.92, 0.92, 0.92)


EPOXY = (0.22, 0.235, 0.245)  # 공장 에폭시 바닥 짙은 회색 (조명이 밝아 이 정도여야 노란 차선·흰 화살표가 또렷하다)


def yaw_quat(yaw: float) -> np.ndarray:
    return np.array([math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)])


MODULE_B = (0.03, 0.42, 0.2)   # B차종 모듈 (초록). A차종은 에셋 그대로 파랑 — 웹 화면의 차종 색과 같다


def tint_module(stage, path: str, color=MODULE_B) -> int:
    """참조한 도어 모듈의 파란 재질만 다른 색으로 덮어쓴다. 바꾼 셰이더 수를 돌려준다."""
    from pxr import Gf, Sdf, Usd, UsdShade
    n = 0
    for prim in Usd.PrimRange(stage.GetPrimAtPath(path)):
        if prim.IsA(UsdShade.Material) and "module_blue" in prim.GetName():
            for sh in Usd.PrimRange(prim):
                if sh.IsA(UsdShade.Shader) and sh.GetAttribute("inputs:diffuseColor"):
                    UsdShade.Shader(sh).CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
                    n += 1
    return n


class Builder:
    def __init__(self, world, root: str):
        from isaacsim.core.api.objects import FixedCuboid, VisualCuboid
        from isaacsim.core.prims import SingleXFormPrim
        from isaacsim.core.utils.stage import add_reference_to_stage

        self.world, self.R = world, root
        self._ref, self._xf = add_reference_to_stage, SingleXFormPrim
        self._vc, self._fc = VisualCuboid, FixedCuboid
        self.n = 0

    _listing: dict = {}

    def resolve(self, usd: str) -> str:
        """Simple_Warehouse 소품은 파일 이름 뒤 번호가 제각각이라, 접두어가 같은 실제 파일로 바꾼다."""
        if not usd.startswith(P):
            return usd
        import omni.client
        if P not in self._listing:
            res, ents = omni.client.list(self.R + P)
            self._listing[P] = sorted(x.relative_path for x in ents)
        name = usd[len(P):]
        files = self._listing[P]
        if name in files:
            return usd
        stem = name[:-4].rstrip("0123456789").rstrip("_")
        cands = [f for f in files if f.startswith(stem)]
        return P + cands[0] if cands else usd

    def ref(self, usd: str, path: str, pos, yaw: float = 0.0, scale=None):
        src = usd[len("file:"):] if usd.startswith("file:") else self.R + self.resolve(usd)
        prim = self._ref(src, path)
        x = self._xf(path, position=np.array(pos, dtype=float), orientation=yaw_quat(yaw))
        if scale is not None:
            x.set_local_scale(np.array(scale, dtype=float))
        self.n += 1
        return prim

    def box(self, path, pos, size, color, yaw=0.0, solid=False):
        cls = self._fc if solid else self._vc
        cls(path, position=np.array(pos, dtype=float), orientation=yaw_quat(yaw),
            scale=np.array(size, dtype=float), color=np.array(color, dtype=float))
        self.n += 1

    def floor(self, path, x0, x1, y0, y1, kind="epoxy"):
        """공장 바닥. epoxy: 매끈한 에폭시 단색(살짝 광택) / tile: Isaac 창고 콘크리트 타일(거친 무늬)."""
        if kind == "tile":
            fx, i = x0, 0
            while fx < x1 - 1e-6:
                fy = y0
                while fy < y1 - 1e-6:
                    self.ref(P + "SM_floor02.usd", f"{path}/t{i}", (fx + 3, fy + 3, 0.0))
                    i += 1
                    fy += 6
                fx += 6
            return
        # 윗면이 z=0이 되도록 얇은 판 하나. 차선(z 0.002~0.006)·셀 구역 표시는 그 위에 그대로 보인다
        cube = self._vc(path, position=np.array([(x0 + x1) / 2, (y0 + y1) / 2, -0.01]),
                        scale=np.array([x1 - x0, y1 - y0, 0.02]), color=np.array(EPOXY))
        try:
            mat = cube.get_applied_visual_material()
            mat.set_roughness(0.42)          # 에폭시 코팅: 조명이 은은하게 비치는 정도 (낮추면 번쩍임)
            mat.set_metallic(0.0)
        except Exception:
            pass
        self.n += 1

    def door_rack(self, path, x, y, n, modules=""):
        """도어를 세워 꽂아 둔 거치대 (x 방향으로 n짝). modules: 도어마다 달린 모듈 차종 'ABAB…', 없으면 빈 도어."""
        pitch, w = 0.5, 0.5 * n + 0.2
        self.box(f"{path}/base", (x, y, 0.16), (w, 1.25, 0.08), (0.15, 0.24, 0.42))
        for i, (sx, sy) in enumerate(((-1, -1), (-1, 1), (1, -1), (1, 1))):
            self.box(f"{path}/post{i}", (x + sx * w / 2, y + sy * 0.6, 0.75), (0.06, 0.06, 1.5), (0.15, 0.24, 0.42))
        for i, sy in enumerate((-1, 1)):
            self.box(f"{path}/rail{i}", (x, y + sy * 0.6, 1.2), (w, 0.05, 0.05), YELLOW)
        for i in range(n):
            dx, yaw = x + (i - (n - 1) / 2) * pitch, -math.pi / 2          # 도어 앞면이 +x를 보게 나란히
            self.ref(DOOR + "door_inner.usd", f"{path}/d{i}", (dx, y, 0.2), yaw=yaw)
            if modules:
                self.ref(DOOR + "door_module.usd", f"{path}/m{i}", (dx + 0.095, y - 0.04, 0.53), yaw=yaw)
                if modules[i % len(modules)] == "B":
                    tint_module(self.world.stage, f"{path}/m{i}")

    def strip(self, path, a, b, width, color, z=0.004):
        (x1, y1), (x2, y2) = a, b
        L = math.hypot(x2 - x1, y2 - y1)
        self.box(path, ((x1 + x2) / 2, (y1 + y2) / 2, z), (L, width, 0.004), color, yaw=math.atan2(y2 - y1, x2 - x1))


def _disable_collisions(prim) -> None:
    from pxr import Usd, UsdPhysics
    for p in Usd.PrimRange(prim):
        if p.HasAPI(UsdPhysics.CollisionAPI):
            UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Set(False)
        if p.HasAPI(UsdPhysics.RigidBodyAPI):
            UsdPhysics.RigidBodyAPI(p).GetRigidBodyEnabledAttr().Set(False)


def build_factory_scene(world, layout: Layout, n_amr: int, assets_root: str, start_nodes: list[str],
                        lite: bool = True, style: str = "warehouse", roof: bool = True, amr_physics: bool = False,
                        floor: str = "epoxy"):
    """lite=True: 장식용 조립 로봇은 그리퍼 없이, 컨베이어는 충돌체 없이 (물리 부하 절감)."""
    from isaacsim.core.prims import SingleArticulation
    from pxr import Gf, UsdLux

    b = Builder(world, assets_root)
    meta = layout.raw["factory"]
    N = layout.nodes
    xs = [n.x for n in N.values()]
    ys = [n.y for n in N.values()]
    X0, X1 = min(xs) - 6, max(xs) + 6
    Y0, Y1 = min(ys) - 4, max(ys) + 5
    if style == "warehouse":
        from .building import build_shell
        from isaacsim.core.api.objects import GroundPlane
        GroundPlane("/World/Ground", size=400, color=np.array([0.3, 0.3, 0.3]))
        X0, X1, Y0, Y1 = build_shell(b, X0, X1, Y0 - 2, Y1 + 4, roof=roof, floor=floor)
    else:
        _open_hall(b, world, X0, X1, Y0, Y1, floor=floor)
    out = _populate(b, world, layout, meta, N, X0, X1, Y0, Y1, n_amr, start_nodes, lite, style, amr_physics)
    if lite:   # 배경 소품(건물·랙 상자·팔레트 등)은 물리에서 뺀다: AMR은 바닥(GroundPlane)만 있으면 된다
        out["static_counts"] = _strip_physics(world.stage, ["/World/Building", "/World/Floor", "/World/FG",
                                                            "/World/WHA", "/World/WHB", "/World/WHC"])
    return out


def _strip_physics(stage, roots) -> dict:
    from pxr import Usd, UsdPhysics
    n_col = n_rb = 0
    for r in roots:
        prim = stage.GetPrimAtPath(r)
        if not prim.IsValid():
            continue
        for p in Usd.PrimRange(prim):
            if p.HasAPI(UsdPhysics.CollisionAPI):
                UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Set(False)
                n_col += 1
            if p.HasAPI(UsdPhysics.RigidBodyAPI):
                UsdPhysics.RigidBodyAPI(p).GetRigidBodyEnabledAttr().Set(False)
                n_rb += 1
    return {"collisions_off": n_col, "rigidbodies_off": n_rb}


def _open_hall(b, world, X0, X1, Y0, Y1, floor="epoxy"):
    """천장 없는 단면형 홀 (위에서 내려다보는 개요 화면용)."""
    from pxr import Gf, UsdLux

    # ---------- 조명 ----------
    stage = world.stage
    dome = UsdLux.DomeLight.Define(stage, "/World/Lights/Dome")
    dome.CreateIntensityAttr(450)
    sun = UsdLux.DistantLight.Define(stage, "/World/Lights/Key")
    sun.CreateIntensityAttr(1600)
    sun.AddRotateXYZOp().Set(Gf.Vec3f(-55, 10, 25))

    # ---------- 바닥 ----------
    from isaacsim.core.api.objects import GroundPlane  # noqa: F811
    GroundPlane("/World/Ground", size=400, color=np.array([0.32, 0.33, 0.34]))
    b.floor("/World/Floor", X0, X1, Y0, Y1, floor)

    # ---------- 벽·기둥 (남쪽은 단면) ----------
    H = 7.0
    b.box("/World/Building/WallN", ((X0 + X1) / 2, Y1 + 0.15, H / 2), (X1 - X0, 0.3, H), (0.78, 0.79, 0.8), solid=True)
    b.box("/World/Building/WallW", (X0 - 0.15, (Y0 + Y1) / 2, H / 2), (0.3, Y1 - Y0, H), (0.78, 0.79, 0.8), solid=True)
    b.box("/World/Building/WallE", (X1 + 0.15, (Y0 + Y1) / 2, H / 2), (0.3, Y1 - Y0, H), (0.78, 0.79, 0.8), solid=True)
    b.box("/World/Building/WainscotN", ((X0 + X1) / 2, Y1 - 0.02, 0.6), (X1 - X0, 0.05, 1.2), (0.2, 0.35, 0.55))
    px = X0 + 6
    k = 0
    while px < X1 - 2:
        b.ref(P + "SM_PillarA_9M.usd", f"/World/Building/PillarN{k}", (px, Y1 - 0.5, 0.0), scale=(1, 1, H / 9))
        k += 1
        px += 12


def _populate(b, world, layout, meta, N, X0, X1, Y0, Y1, n_amr, start_nodes, lite, style, amr_physics=False):
    from isaacsim.core.prims import SingleArticulation

    # ---------- 차선 (일방통행 경계선 + 화살표) ----------
    road = lambda n: N[n].kind in ("lane", "junction")
    e = 0
    for a, nbrs in layout.adj.items():
        for c in nbrs:
            pa, pc = N[a], N[c]
            dx, dy = pc.x - pa.x, pc.y - pa.y
            L = math.hypot(dx, dy)
            ux, uy = dx / L, dy / L
            nx, ny = -uy, ux
            if not (road(a) and road(c)):
                continue                   # 도크 진입·진출로는 선을 긋지 않는다 (실제 공장처럼 본선만 표시)
            hw = 0.62
            for side in (-1, 1):
                b.strip(f"/World/Marks/e{e}_{side + 1}", (pa.x + nx * hw * side, pa.y + ny * hw * side),
                        (pc.x + nx * hw * side, pc.y + ny * hw * side), 0.07, YELLOW)
            if road(a) and road(c):     # 진행 방향 화살표 (흰 V자)
                mx, my = pa.x + dx * 0.55, pa.y + dy * 0.55
                for s, ang in ((0, 2.5), (1, -2.5)):
                    th = math.atan2(uy, ux) + ang
                    b.strip(f"/World/Marks/a{e}_{s}", (mx, my), (mx + 0.45 * math.cos(th), my + 0.45 * math.sin(th)),
                            0.08, WHITE, z=0.005)
            e += 1

    # ---------- 도크 바닥 칸 ----------
    dock_col = {"wh": (0.9, 0.55, 0.1), "cell_in": (0.2, 0.75, 0.35), "cell_out": (0.2, 0.55, 0.85),
                "fg": (0.75, 0.35, 0.75), "charger": (0.85, 0.85, 0.2), "park": (0.3, 0.4, 0.8)}
    for nid, n in N.items():
        if n.kind in dock_col:
            b.box(f"/World/Docks/{nid}", (n.x, n.y, 0.003), (1.9, 1.2, 0.003), tuple(c * 0.55 for c in dock_col[n.kind]))

    # ---------- 창고 ----------
    crate_files = ["SM_CratePlastic_A_01.usd", "SM_CratePlastic_B_01.usd", "SM_CratePlastic_C_01.usd"]
    for name, docks in meta["warehouses"].items():
        dxs = [N[d].x for d in docks]
        cx = (min(dxs) + max(dxs)) / 2
        y_dock = N[docks[0]].y
        rows = (y_dock + 2.6, y_dock + 3.7, y_dock + 6.4) if style == "warehouse" else (y_dock + 2.6,)
        units = (-8.0, -4.0, 0.0, 4.0, 8.0) if style == "warehouse" else (-4.0, 0.0, 4.0)
        if name == "A":                    # 도어 탈거장: 도장이 끝난 차체에서 떼어 온 빈 도어를 세워 둔 거치대
            for ri, y_r in enumerate((y_dock + 2.4, y_dock + 4.4)):
                for u, ox in enumerate((-8.0, -4.0, 0.0, 4.0, 8.0) if style == "warehouse" else (-4.0, 0.0, 4.0)):
                    b.door_rack(f"/World/WHA/rack{ri}_{u}", cx + ox, y_r, 6)
            continue
        goods = crate_files + ["SM_CardBoxB_01.usd", "SM_CardBoxA_01.usd"]
        for ri, y_r in enumerate(rows):
            for u, ox in enumerate(units):
                ux_ = cx + ox
                for fi_, fxo in enumerate((-2.0, 2.0)):
                    b.ref(P + "SM_RackFrame_03.usd", f"/World/WH{name}/r{ri}u{u}f{fi_}", (ux_ + fxo, y_r, 0.0))
                for lv, z in enumerate((0.75, 1.65, 2.55)):
                    b.ref(P + "SM_RackShelf_01.usd", f"/World/WH{name}/r{ri}u{u}s{lv}", (ux_, y_r, z))
                    for c in range(5):
                        if (ri * 7 + u * 3 + lv * 5 + c) % 9 == 0:
                            continue                         # 군데군데 빈칸
                        b.ref(P + goods[(ri + u + lv + c) % len(goods)], f"/World/WH{name}/r{ri}u{u}s{lv}c{c}",
                              (ux_ - 1.6 + 0.8 * c, y_r, z + 0.03))
        for d in docks:   # 도크 앞 팔레트 + 상자
            n = N[d]
            b.ref(P + "SM_PaletteA_01.usd", f"/World/WH{name}/pal_{d}", (n.x - 1.6, n.y + 0.9, 0.0))
            b.ref(P + "SM_CratePlastic_A_01.usd", f"/World/WH{name}/palc_{d}", (n.x - 1.6, n.y + 0.9, 0.21))

    # ---------- 조립 셀 ----------
    cell_arms, cell_geo = {}, {}
    for c in meta["cells"]:
        k, cx = c["id"], c["x"]
        root = f"/World/Cell{k}"
        b.box(f"{root}/zone", (cx, 13.75, 0.002), (7.2, 11.6, 0.003), (0.16, 0.2, 0.19))
        # 안전 펜스 (기둥 + 상단 레일), 입구·출구 쪽은 열어 둠
        fence = [((cx - 3.6, 8.0), (cx - 3.6, 19.5)), ((cx + 3.6, 8.0), (cx + 3.6, 19.5)),
                 ((cx - 3.6, 19.5), (cx - 0.3, 19.5)), ((cx - 3.6, 8.0), (cx - 0.4, 8.0))]
        for fi, ((x1, y1), (x2, y2)) in enumerate(fence):
            L = math.hypot(x2 - x1, y2 - y1)
            yaw = math.atan2(y2 - y1, x2 - x1)
            b.box(f"{root}/rail{fi}", ((x1 + x2) / 2, (y1 + y2) / 2, 1.2), (L, 0.05, 0.05), YELLOW, yaw=yaw)
            b.box(f"{root}/mesh{fi}", ((x1 + x2) / 2, (y1 + y2) / 2, 0.65), (L, 0.02, 1.0), (0.25, 0.25, 0.27), yaw=yaw)
            for pi_ in range(int(L // 2) + 1):
                t = min(1.0, pi_ * 2 / L)
                b.box(f"{root}/post{fi}_{pi_}", (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, 0.62), (0.07, 0.07, 1.24),
                      (0.15, 0.15, 0.15))
        # 컨베이어 라인: 입구 도크(북) → 출구 도크(남)와 일직선 (x = cx + 1.5)
        conv_x = cx + 1.5
        for j in range(4):
            cp = b.ref("/Isaac/Props/Conveyors/ConveyorBelt_A08.usd", f"/World/Cell{k}/conv{j}",
                       (conv_x, 19.0 - 1.36 - 2.72 * j, 0.0), yaw=math.pi / 2)
            if lite:
                _disable_collisions(cp)
        # 로봇팔: 입구 이송(도크 AMR ↔ 컨베이어 머리), 조립(컨베이어 작업 위치 ↔ 지그 위 도어), 체결(장식)
        arms = []
        # 입구 팔 위치·높이와 컨베이어 머리 위치는 IK 도달률을 격자 탐색해 고름 (98%, docs/개발_기록.md)
        specs = [("arm_in", (conv_x, 19.95), -math.pi / 2), ("arm_a", (cx + 0.55, 14.0), math.pi)]
        ped_h = {"arm_in": 0.60, "arm_a": 0.75}       # 입구 팔은 낮춰서 AMR 위 물체까지 닿게
        for name, (ax, ay), yaw in specs:
            h = ped_h[name]
            b.box(f"{root}/{name}_ped", (ax, ay, h / 2), (0.4, 0.4, h), (0.22, 0.22, 0.25), solid=True)
            prim = b.ref("/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", f"{root}/{name}", (ax, ay, h), yaw=yaw)
            prim.GetVariantSet("Gripper").SetVariantSelection("Robotiq_2f_85")
            arms.append(world.scene.add(SingleArticulation(f"{root}/{name}", name=f"c{k}_{name}")))
        cell_arms[k] = arms
        # 도어 지그 + 지그 위 도어 내판 (모듈 면이 +x = 조립 로봇 쪽)
        jig_yaw = -math.pi / 2
        b.ref(DOOR + "door_jig.usd", f"{root}/jig", (cx - 0.4, 13.6, 0.0), yaw=jig_yaw)
        # 모듈 대기 테이블 (도어보다 모듈이 먼저 오면 잠시 놓아둠)
        b.box(f"{root}/staging", (cx + 0.1, 15.05, 0.39), (0.55, 0.6, 0.78), (0.42, 0.44, 0.47), solid=True)
        # 나사 선반: 상자 두 개(two-bin) + 빈 상자 자리 하나. 입구 팔이 AMR에서 바로 올려놓는다
        shx, shz = conv_x + 0.95, 0.72
        for li, z in enumerate((0.25, shz - 0.02)):
            b.box(f"{root}/shelf{li}", (shx, 19.0, z), (0.5, 1.3, 0.03), (0.42, 0.44, 0.47), solid=li == 1)
        for li, (dx, dy) in enumerate(((-0.23, -0.63), (0.23, -0.63), (-0.23, 0.63), (0.23, 0.63))):
            b.box(f"{root}/shelf_post{li}", (shx + dx, 19.0 + dy, 0.42), (0.04, 0.04, 0.84), (0.15, 0.24, 0.42))
        # 자동 나사 공급기: 상자의 나사를 호스로 조립 로봇에 보낸다 (상자를 로봇이 직접 만지지 않음)
        b.box(f"{root}/feeder", (cx + 0.55, 12.9, 0.45), (0.32, 0.32, 0.9), (0.9, 0.42, 0.08), solid=True)
        b.box(f"{root}/feeder_top", (cx + 0.55, 12.9, 0.95), (0.22, 0.22, 0.1), (0.12, 0.12, 0.13))
        # 불량 상자: HOLD(품번 불일치)된 모듈을 컨베이어 옆으로 밀어내 담는다 (빨간 통)
        rx, ry = conv_x + 0.95, 14.5
        b.box(f"{root}/reject_base", (rx, ry, 0.03), (0.7, 0.7, 0.06), (0.55, 0.12, 0.1))
        for wi, (dx, dy, sx, sy) in enumerate(((0, 0.33, 0.7, 0.04), (0, -0.33, 0.7, 0.04), (0.33, 0, 0.04, 0.7),
                                                (-0.33, 0, 0.04, 0.7))):
            b.box(f"{root}/reject_wall{wi}", (rx + dx, ry + dy, 0.14), (sx, sy, 0.28), (0.78, 0.16, 0.12))
        cell_geo[k] = {
            "cx": cx, "conv_x": conv_x, "belt_z": 0.77, "head_y": 18.8, "work_y": 14.5, "out_y": 8.6,
            "drop_y": 13.3, "staging": (cx + 0.1, 15.05, 0.78), "reject": (conv_x + 0.95, 14.5, 0.22),
            "shelf": [(shx, 19.42 - 0.42 * si, shz) for si in range(3)],
            "arm_in": ((conv_x, 19.95, 0.60), -math.pi / 2), "arm_a": ((cx + 0.55, 14.0, 0.75), math.pi),
            "jig_door": ((cx - 0.4, 13.6, 0.80), jig_yaw),
            "module_mount": ((cx - 0.4 + 0.095, 13.6 - 0.04, 0.80 + 0.33), jig_yaw),
            "in_dock": c["in"], "out_dock": c["out"],
        }

    # ---------- 도어 장착장 (조립이 끝난 도어를 원래 차에 다시 다는 곳) ----------
    for i, d in enumerate(meta["fg"]):
        b.door_rack(f"/World/FG/rack{i}", N[d].x, N[d].y - 2.3, 5, modules="ABBAB"[i:] + "ABBAB"[:i])

    # ---------- 충전기 ----------
    for i, d in enumerate(meta["chargers"]):
        n = N[d]
        b.box(f"/World/Chargers/c{i}", (n.x - 1.4, n.y, 0.45), (0.35, 0.8, 0.9), (0.2, 0.22, 0.24), solid=True)
        b.box(f"/World/Chargers/l{i}", (n.x - 1.21, n.y, 0.7), (0.02, 0.5, 0.12), (0.1, 0.9, 0.3))

    # ---------- 지게차 (관제 밖 이동 장애물) ----------
    b.ref("/Isaac/Props/Forklift/forklift.usd", "/World/Forklift", (X0 + 2, Y0 + 1, 0.0))

    # ---------- AMR ----------
    arts, carry = [], []
    carry_usd = {"supply": "/Isaac/Props/KLT_Bin/small_KLT_visual.usd",
                 "semi": P + "SM_CratePlastic_B_01.usd", "finished": P + "SM_CardBoxA_01.usd"}
    for i, sn in enumerate(start_nodes):
        s = N[sn]
        nxt = N[next(iter(layout.adj[sn]))]
        yaw = math.atan2(nxt.y - s.y, nxt.x - s.x)
        path = f"/World/AMR{i + 1:02d}"
        if amr_physics:      # 바퀴 물리로 주행 (정밀하지만 무겁고, 30Hz에선 흔들림)
            b.ref("/Isaac/Robots/Idealworks/iwhub/iw_hub.usd", path, (s.x, s.y, 0.0), yaw=yaw)
            arts.append(world.scene.add(SingleArticulation(path, name=f"amr{i + 1:02d}")))
        else:                # 운동학 주행 (물리 없는 시각 모델)
            b.ref("/Isaac/Robots/Idealworks/iwhub/iw_hub_static.usd", path, (s.x, s.y, 0.0), yaw=yaw)
            arts.append(b._xf(path))
        cp = {}
        for kind, usd in carry_usd.items():
            p = f"/World/Carry/c{i + 1:02d}_{kind}"
            b.ref(usd, p, (s.x, s.y, -5.0))
            cp[kind] = b._xf(p)
        carry.append(cp)
    return {"arts": arts, "carry": carry, "cell_arms": cell_arms, "cell_geo": cell_geo, "bounds": (X0, X1, Y0, Y1),
            "forklift": b._xf("/World/Forklift"), "prims": b.n}
