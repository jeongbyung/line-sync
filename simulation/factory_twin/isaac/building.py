"""창고 건물 셸: Isaac Sim 'full_warehouse'와 같은 부품(바닥·벽·벽기둥·천장 패널·지붕 보·천장 등)을
공장 레이아웃 크기에 맞춰 6m 격자로 깐다.

full_warehouse(안쪽 32m × 54m)는 우리 공장(약 73m × 33m)보다 작고 안쪽 기둥이 도로와 겹쳐서,
그 부품만 가져와 같은 모양의 건물을 새로 짓는다.
"""
from __future__ import annotations

import math

P = "/Isaac/Environments/Simple_Warehouse/Props/"
CELL = 6.0          # 바닥·천장 패널 크기
H = 9.0             # 천장 높이


def build_shell(b, x0: float, x1: float, y0: float, y1: float, roof: bool = True, open_south: bool = False):
    """b: factory_scene.Builder. 범위는 6m 배수로 맞춘다. 반환: 실제 (x0, x1, y0, y1)."""
    from pxr import Gf, UsdLux

    nx = math.ceil((x1 - x0) / CELL)
    ny = math.ceil((y1 - y0) / CELL)
    x1, y1 = x0 + nx * CELL, y0 + ny * CELL

    # 바닥 (패널 중심이 원점인 6m 타일)
    for i in range(nx):
        for j in range(ny):
            b.ref(P + "SM_floor02.usd", f"/World/Building/Floor/f{i}_{j}", (x0 + 3 + 6 * i, y0 + 3 + 6 * j, 0.0))

    # 벽: 아래 SM_WallA_6M(3.1m) + 위 SM_WallB_6M 2단(3m씩) = 9m. 자산은 y 방향 6m라 x로 놓을 땐 90도 회전
    def wall_run(name, fixed, a0, n, along_x, inward_yaw):
        for i in range(n):
            c = a0 + 3 + 6 * i
            pos = (c, fixed) if along_x else (fixed, c)
            yaw = (math.pi / 2 if along_x else 0.0) + inward_yaw
            b.ref(P + "SM_WallA_6M.usd", f"/World/Building/{name}/a{i}", (*pos, 0.0), yaw=yaw)
            for lv, z in enumerate((3.0, 6.0)):
                b.ref(P + "SM_WallB_6M.usd", f"/World/Building/{name}/b{i}_{lv}", (*pos, z), yaw=yaw)
            # 벽기둥 (6m마다)
            pp = (a0 + 6 * i, fixed) if along_x else (fixed, a0 + 6 * i)
            b.ref(P + "SM_PillarPartA_9M.usd", f"/World/Building/{name}/p{i}", (*pp, 0.0),
                  yaw=(math.pi / 2 if not along_x else 0.0) + inward_yaw)

    wall_run("WallN", y1, x0, nx, True, math.pi)
    wall_run("WallW", x0, y0, ny, False, 0.0)
    wall_run("WallE", x1, y0, ny, False, math.pi)
    if not open_south:
        wall_run("WallS", y0, x0, nx, True, 0.0)

    if roof:
        # 천장 패널 + 지붕 보 + 천장 등
        for i in range(nx):
            for j in range(ny):
                b.ref(P + "SM_CeilingA_6X6.usd", f"/World/Building/Ceiling/c{i}_{j}",
                      (x0 + 3 + 6 * i, y0 + 3 + 6 * j, H))
        for i in range(nx + 1):          # y 방향으로 달리는 보 (x 격자선마다)
            for j in range(math.ceil((y1 - y0) / 9.0)):
                b.box(f"/World/Building/Beam/x{i}_{j}", (x0 + 6 * i, y0 + 4.5 + 9 * j, H - 0.25), (0.25, 9.0, 0.35),
                      (0.42, 0.45, 0.5))
        for j in range(ny + 1):          # x 방향 보
            b.box(f"/World/Building/Beam/y{j}", ((x0 + x1) / 2, y0 + 6 * j, H - 0.6), (x1 - x0, 0.18, 0.25),
                  (0.5, 0.53, 0.58))
        k = 0
        for i in range(nx):
            for j in range(ny):
                if (i + j) % 2 == 0:
                    b.ref(P + "SM_LampCeilingA.usd", f"/World/Building/Lamp/l{k}",
                          (x0 + 3 + 6 * i, y0 + 3 + 6 * j, H), yaw=math.pi / 2)
                    k += 1

    # 조명: 천장 아래 면광원 격자 (full_warehouse처럼 RectLight) + 약한 돔
    st = b.world.stage
    dome = UsdLux.DomeLight.Define(st, "/World/Lights/Dome")
    dome.CreateIntensityAttr(250 if roof else 500)
    if not roof:
        sun = UsdLux.DistantLight.Define(st, "/World/Lights/Key")
        sun.CreateIntensityAttr(1500)
        sun.AddRotateXYZOp().Set(Gf.Vec3f(-55, 10, 25))
    li = 0
    for i in range(0, nx, 2):
        for j in range(0, ny, 2):
            rl = UsdLux.RectLight.Define(st, f"/World/Lights/Rect{li}")
            rl.CreateWidthAttr(10.0)
            rl.CreateHeightAttr(10.0)
            rl.CreateIntensityAttr(1800)
            rl.AddTranslateOp().Set(Gf.Vec3d(x0 + 6 + 12 * (i // 2), y0 + 6 + 12 * (j // 2), H - 1.0))
            li += 1
    return x0, x1, y0, y1
