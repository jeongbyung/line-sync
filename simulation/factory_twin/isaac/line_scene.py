"""3라인 지그 AGV 공장의 Isaac 씬. 배치 값은 factory_twin/line3.py와 line_arms.py에서 가져온다.

물리 엔진을 쓰지 않는다. 움직이는 것(차량·부품·로봇 링크)은 자세만 바꿔 그린다. 그래서 로봇팔 27대와
차량 36대를 한 화면에서 돌릴 수 있다.
"""
from __future__ import annotations

import math
import os

import numpy as np

from ..line3 import (BAY_DX, BAY_Y, EMPTY_SLOT, FENCE_X, FG_SLOTS, MARKET_X, NG_POCKET, PALLET_Y, PITCH, RACK_KINDS, SERVICE,
                     SERVICE_IN, SERVICE_Y, SPARE_BAY, ST, ST_X, X_WEST,
                     Y_MKT, Y_PROC, Y_RET, Y_SUP)
from .factory_scene import P, YELLOW, Builder, yaw_quat
from .line_arms import ARMS, NG_RACK_X

LINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "assets", "line")) + "/"
GREEN_LANE, BLUE_LANE, GREY_LANE = (0.05, 0.26, 0.21), (0.07, 0.17, 0.34), (0.15, 0.17, 0.21)
SERVICE_COL = (0.34, 0.22, 0.03)
BAY_IN, BAY_OUT = (0.36, 0.17, 0.04), (0.05, 0.30, 0.10)
PAD, NG_RED, TAN = (0.12, 0.135, 0.15), (0.42, 0.05, 0.05), (0.34, 0.27, 0.15)


class XF:
    """PoseBuffer가 받는 최소 프림 래퍼 (translate + orient). 부모는 단위 변환이어야 한다."""

    def __init__(self, stage, path, pos=(0, 0, 0), quat=(1, 0, 0, 0)):
        from pxr import Gf, UsdGeom
        self.prim_path = path
        self._p, self._q = np.array(pos, float), np.array(quat, float)
        prim = stage.GetPrimAtPath(path)
        x = UsdGeom.Xformable(prim)
        have = {a.GetName(): a for a in prim.GetAttributes()}
        if "xformOp:translate" not in have or "xformOp:orient" not in have:
            x.ClearXformOpOrder()
            x.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble)
            x.AddOrientOp(UsdGeom.XformOp.PrecisionDouble)
        t, o = prim.GetAttribute("xformOp:translate"), prim.GetAttribute("xformOp:orient")
        t.Set((Gf.Vec3f if str(t.GetTypeName()) == "float3" else Gf.Vec3d)(*map(float, pos)))
        o.Set((Gf.Quatf if str(o.GetTypeName()) == "quatf" else Gf.Quatd)(*map(float, quat)))

    def get_world_pose(self):
        return self._p, self._q


class LineBuilder(Builder):
    """상자는 색이 같으면 재질을 함께 쓰고 충돌체를 만들지 않는다 (물리를 안 쓰므로)."""

    def __init__(self, stage, assets_root):
        self.stage, self.R, self.n = stage, assets_root, 0
        self.world = type("W", (), {"stage": stage})()
        self._mats = {}

    def material(self, color, rough=0.55, emit=0.0):
        from pxr import Gf, Sdf, UsdShade
        key = (tuple(round(c, 3) for c in color), rough, emit)
        if key not in self._mats:
            m = UsdShade.Material.Define(self.stage, f"/World/Mats/m{len(self._mats)}")
            sh = UsdShade.Shader.Define(self.stage, str(m.GetPath()) + "/s")
            sh.CreateIdAttr("UsdPreviewSurface")
            sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*map(float, color)))
            sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(rough)
            if emit:
                sh.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*[float(c) * emit for c in color]))
            m.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
            self._mats[key] = m
        return self._mats[key]

    def box(self, path, pos, size, color, yaw=0.0, solid=False, rough=0.55, emit=0.0):
        from pxr import Gf, UsdGeom, UsdShade
        c = UsdGeom.Cube.Define(self.stage, path)
        c.CreateSizeAttr(1.0)
        c.AddTranslateOp().Set(Gf.Vec3d(*map(float, pos)))
        if yaw:
            c.AddRotateZOp().Set(math.degrees(yaw))
        c.AddScaleOp().Set(Gf.Vec3f(*map(float, size)))
        UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(self.material(color, rough, emit))
        self.n += 1

    def floor(self, path, x0, x1, y0, y1, kind="epoxy"):
        self.box(path, ((x0 + x1) / 2, (y0 + y1) / 2, -0.01), (x1 - x0, y1 - y0, 0.02), (0.20, 0.215, 0.225), rough=0.42)

    def ref(self, usd, path, pos, yaw=0.0, scale=None, instance=False, quat=None):
        from pxr import Gf, UsdGeom
        prim = self.stage.DefinePrim(path, "Xform")
        prim.GetReferences().AddReference(usd[len("file:"):] if usd.startswith("file:") else self.R + self.resolve(usd))
        x = UsdGeom.Xformable(prim)
        x.ClearXformOpOrder()
        q = yaw_quat(yaw) if quat is None else quat
        for op, val in (("translate", pos), ("orient", q), ("scale", scale)):
            if val is None:
                continue
            a = prim.GetAttribute(f"xformOp:{op}")
            if not a:
                a = {"translate": x.AddTranslateOp, "orient": x.AddOrientOp, "scale": x.AddScaleOp}[op](
                    *((UsdGeom.XformOp.PrecisionDouble,) if op != "scale" else ())).GetAttr()
            ty = str(a.GetTypeName())
            if op == "orient":
                a.Set((Gf.Quatf if ty == "quatf" else Gf.Quatd)(*map(float, val)))
            else:
                a.Set((Gf.Vec3f if ty == "float3" else Gf.Vec3d)(*map(float, val)))
        ops = [f"xformOp:{o}" for o in ("translate", "orient") + (("scale",) if scale is not None else ())]
        prim.GetAttribute("xformOpOrder").Set(ops)
        if instance:
            prim.SetInstanceable(True)
        self.n += 1
        return prim

    def asset(self, name, path, pos, yaw=0.0, instance=True, quat=None):
        return self.ref(f"file:{LINE_DIR}{name}.usd", path, pos, yaw, instance=instance, quat=quat)

    def node(self, path, pos=(0, 0, -30.0)):
        return XF(self.stage, path, pos)

    def arrow(self, path, x, y, yaw, color, size=0.42):
        for s, a in ((0, 2.5), (1, -2.5)):
            th = yaw + a
            self.strip(f"{path}_{s}", (x, y), (x + size * math.cos(th), y + size * math.sin(th)), 0.09, color, z=0.009)


def compose_door(stage):
    """완성 도어(패널 + 트림)를 USD 하나로 묶어 둔다. 모듈·스피커는 트림에 가려 보이지 않으므로 뺀다."""
    from pxr import Usd, UsdGeom
    for car in "ab":
        path = LINE_DIR + f"door_done_{car}.usda"
        if os.path.exists(path):
            continue
        st = Usd.Stage.CreateNew(path)
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(st, 1.0)
        r = UsdGeom.Xform.Define(st, "/door_done")
        st.SetDefaultPrim(r.GetPrim())
        for n in ("door_panel", f"trim_{car}"):
            st.DefinePrim(f"/door_done/{n}", "Xform").GetReferences().AddReference(f"./{n}.usd")
        st.Save()


def build_line_scene(stage, n_lines: int, assets_root: str, roof: bool = False):
    from .building import build_shell
    b = LineBuilder(stage, assets_root)
    stage.DefinePrim("/World", "Xform")
    compose_door(stage)
    X0, X1, Y0, Y1 = build_shell(b, -8.5, 51.0, -7.6, PITCH * (n_lines - 1) + 10.4, roof=roof, open_south=not roof)
    if not roof:                                         # 천장이 없으면 햇빛까지 들어와 바닥이 하얗게 뜬다 → 낮춘다
        for prim in stage.GetPrimAtPath("/World/Lights").GetChildren():
            a = prim.GetAttribute("inputs:intensity")
            a.Set({"Key": 700.0, "Dome": 420.0}.get(prim.GetName(), 1150.0))
    out = {"arms": {}, "bounds": (X0, X1, Y0, Y1), "tower": {}}
    for k in range(1, n_lines + 1):
        _line(b, k, PITCH * (k - 1), out)
    out["prims"] = b.n
    out["builder"] = b
    return out


def _line(b, k, oy, out):
    R = f"/World/L{k}"
    xe = ST_X["ST50"]
    # ---------- 바닥 구역·통로 ----------
    b.box(f"{R}/lane_proc", ((X_WEST + xe) / 2, oy + Y_PROC, 0.002), (xe - X_WEST + 1.3, 1.3, 0.003), BLUE_LANE)
    b.box(f"{R}/lane_ret", ((X_WEST + xe) / 2, oy + Y_RET, 0.002), (xe - X_WEST + 1.3, 1.3, 0.003), GREY_LANE)
    for i, x in enumerate((X_WEST, xe)):
        b.box(f"{R}/lane_side{i}", (x, oy + (Y_PROC + Y_RET) / 2, 0.0025), (1.3, Y_PROC - Y_RET, 0.003), GREY_LANE if i else BLUE_LANE)
    for i, y in enumerate((Y_SUP, Y_MKT)):
        b.box(f"{R}/lane_amr{i}", (13.2, oy + y, 0.002), (34.0, 1.6, 0.003), GREEN_LANE)
    for i, x in enumerate((-3.0, 29.4)):
        b.box(f"{R}/lane_amrs{i}", (x, oy + (Y_SUP + Y_MKT) / 2, 0.0025), (1.6, Y_MKT - Y_SUP, 0.003), GREEN_LANE)
    b.box(f"{R}/fork_zone", ((FENCE_X + 50.0) / 2, oy + 1.4, 0.0015), (50.0 - FENCE_X, 13.6, 0.003), TAN)
    for i, y in enumerate((Y_PROC, Y_RET)):
        for j in range(6):
            x = STEP_MID(j)
            b.arrow(f"{R}/arr{i}_{j}", x, oy + y, 0.0 if i == 0 else math.pi, (0.25, 0.55, 0.95) if i == 0 else (0.5, 0.57, 0.66))
    for i, (y, yaw) in enumerate(((Y_SUP, 0.0), (Y_MKT, math.pi))):
        for j in range(8):
            b.arrow(f"{R}/arm{i}_{j}", 0.5 + 4.0 * j, oy + y, yaw, (0.15, 0.75, 0.6))
    for i, y in enumerate((-0.68, 0.68)):
        b.strip(f"{R}/edge{i}", (X_WEST, oy + y), (xe + 0.6, oy + y), 0.06, YELLOW, z=0.006)

    # ---------- 공정 ----------
    for s in ST:
        x = ST_X[s]
        b.box(f"{R}/{s}/pad", (x + (0.15 if s != "ST50" else 0.0), oy + 1.55, 0.004), (4.3 if s != "ST50" else 2.4, 2.9 if s != "ST50" else 2.0, 0.003), PAD)
        b.asset(f"label_{s.lower()}", f"{R}/{s}/label", (x - (2.9 if s == "ST30" else 0.0), oy - 1.25, 0.008))
        for i, dx in enumerate((-2.55, 2.85)):           # 공정 사이 낮은 안전 난간
            if s == "ST50" and i:
                continue
            for j, y in enumerate((0.95, 2.95)):
                b.box(f"{R}/{s}/rp{i}{j}", (x + dx, oy + y, 0.5), (0.07, 0.07, 1.0), YELLOW)
            b.box(f"{R}/{s}/rr{i}", (x + dx, oy + 1.95, 0.98), (0.06, 2.0, 0.06), YELLOW)
            b.box(f"{R}/{s}/rm{i}", (x + dx, oy + 1.95, 0.52), (0.04, 2.0, 0.04), YELLOW)
    # 검사 게이트 + 신호등
    b.asset("vision_gate", f"{R}/ST30/gate", (ST_X["ST30"], oy, 0.0))
    tx, ty = ST_X["ST30"] - 1.35, oy + 0.95
    b.box(f"{R}/ST30/tower", (tx, ty, 2.50), (0.05, 0.05, 0.34), (0.3, 0.3, 0.32))
    for i, (c, z) in enumerate((((0.02, 0.16, 0.06), 2.72), ((0.22, 0.15, 0.01), 2.83), ((0.22, 0.02, 0.02), 2.94))):
        b.box(f"{R}/ST30/lamp{i}", (tx, ty, z), (0.12, 0.12, 0.10), c)
    out["tower"][k] = (tx, ty)
    # 불량 포켓과 적치대
    px, py = NG_POCKET[0], oy + NG_POCKET[1]
    b.box(f"{R}/ng_pad", (px + 1.35, py, 0.003), (4.2, 2.6, 0.003), NG_RED)
    b.asset("label_ng", f"{R}/ng_label", (px + 1.35, py - 1.02, 0.008))
    b.asset("ng_rack", f"{R}/ng_rack", (NG_RACK_X, py, 0.0), yaw=math.pi / 2)

    # ---------- 자재 슈퍼마켓: 앞줄은 랙 교환 칸(반납·출고), 뒷줄은 부품 선반 ----------
    my = oy + BAY_Y + 1.10
    b.asset("label_market", f"{R}/market_label", (-3.6, oy + BAY_Y + 0.2, 0.008))
    goods = {"module": "SM_CratePlastic_A_01.usd", "speaker": "SM_CratePlastic_C_01.usd", "screw": "SM_CratePlastic_B_01.usd",
             "trim": "SM_CardBoxB_01.usd"}
    for kind, x in MARKET_X.items():
        for i, dx in enumerate(BAY_DX):                  # 주황: 빈 랙 반납, 초록: 채운 랙 출고
            b.box(f"{R}/bay_{kind}/p{i}", (x + dx, oy + BAY_Y - 0.02, 0.004), (1.40, 1.36, 0.003), BAY_OUT if i else BAY_IN)
        for i, y in enumerate((-0.40, 0.40)):            # 랙을 옆 칸으로 미는 바닥 레일
            b.box(f"{R}/bay_{kind}/r{i}", (x, oy + BAY_Y + y, 0.012), (2.85, 0.05, 0.02), (0.45, 0.47, 0.5))
        if kind == "panel":                              # 도어 패널은 세워 둔 채 보관
            for i in range(2):
                px = x - 2.45 - 1.5 * i
                b.asset("pallet_rack", f"{R}/mk_{kind}/p{i}", (px, oy + BAY_Y + 0.45, 0.0))
                for j in range(9):
                    b.asset("door_panel", f"{R}/mk_{kind}/d{i}_{j}", (px, oy + BAY_Y + 1.10 - 0.17 * j, 0.16))
            continue
        for i, dx in enumerate((-2.0, 2.0)):
            b.ref(P + "SM_RackFrame_03.usd", f"{R}/mk_{kind}/f{i}", (x + dx, my, 0.0), instance=True)
        for lv, z in enumerate((0.75, 1.65, 2.55)):
            b.ref(P + "SM_RackShelf_01.usd", f"{R}/mk_{kind}/s{lv}", (x, my, z), instance=True)
            for c in range(5):
                if (lv * 5 + c) % 8 == 6:
                    continue
                b.ref(P + goods[kind], f"{R}/mk_{kind}/g{lv}_{c}", (x - 1.6 + 0.8 * c, my, z + 0.03), instance=True)

    # ---------- 정비 구역: 고장 난 공급 AMR을 통로 밖으로 뺀다 ----------
    for k_, (x, yaw) in SERVICE.items():
        sx = x + SERVICE_IN * math.cos(yaw)
        b.box(f"{R}/svc{k_}", (sx + 0.15 * math.cos(yaw), oy + SERVICE_Y, 0.004), (2.0, 1.9, 0.003), SERVICE_COL)
        for i, y in enumerate((-0.92, 0.92)):
            b.box(f"{R}/svc{k_}_e{i}", (sx + 0.15 * math.cos(yaw), oy + SERVICE_Y + y, 0.007), (2.0, 0.07, 0.003), YELLOW)
        b.asset("label_spare" if k_ == SPARE_BAY else "label_service", f"{R}/svc{k_}_label", (sx + 0.2 * math.cos(yaw), oy + SERVICE_Y - 1.35, 0.008))

    # ---------- 지게차 구역 ----------
    b.asset("label_forklift", f"{R}/fork_label", (39.6, oy - 4.4, 0.008))
    b.asset("label_fg", f"{R}/fg_label", (43.2, oy + 6.9, 0.008))
    for i, (x, y) in enumerate(FG_SLOTS + [EMPTY_SLOT]):
        b.box(f"{R}/slot{i}", (x, oy + y, 0.005), (2.0, 1.45, 0.003), (0.5, 0.38, 0.12) if i < 4 else (0.25, 0.27, 0.3))
    # 경계 울타리: 완성품 랙 두 자리(인계 지점)만 열려 있다
    gate = (PALLET_Y[0] - 0.75, PALLET_Y[1] + 0.75)
    for i, (y0, y1) in enumerate(((-5.4, gate[0]), (gate[1], 8.0))):
        b.box(f"{R}/fence{i}", (FENCE_X, oy + (y0 + y1) / 2, 0.62), (0.03, y1 - y0, 1.0), (0.30, 0.32, 0.35))
        b.box(f"{R}/fencerail{i}", (FENCE_X, oy + (y0 + y1) / 2, 1.16), (0.06, y1 - y0, 0.06), YELLOW)
        for j in range(int((y1 - y0) / 2) + 2):
            y = min(y1, y0 + 2 * j)
            b.box(f"{R}/fencepost{i}_{j}", (FENCE_X, oy + y, 0.6), (0.08, 0.08, 1.2), (0.16, 0.17, 0.19))
    for i, y in enumerate(gate):
        b.box(f"{R}/gatepost{i}", (FENCE_X, oy + y, 1.2), (0.10, 0.10, 2.4), YELLOW)
    b.box(f"{R}/gatebeam", (FENCE_X, oy + sum(gate) / 2, 2.36), (0.10, gate[1] - gate[0] + 0.1, 0.10), YELLOW)
    b.asset(f"label_line{k}", f"{R}/line_label", (-6.6, oy + 1.2, 0.008))

    # ---------- 로봇팔 ----------
    for (st, role), c in ARMS.items():
        x0 = ST_X["ST30"] if st == "NG" else ST_X[st]
        x, y = x0 + c["dx"], oy + c["y"]
        path = f"{R}/arm_{st}_{role}"
        b.box(f"{path}_ped", (x, y, c["h"] / 2), (0.30, 0.30, c["h"]), (0.16, 0.17, 0.19))
        b.box(f"{path}_foot", (x, y, 0.012), (0.46, 0.46, 0.024), (0.16, 0.17, 0.19))
        prim = b.ref("/Isaac/Robots/UniversalRobots/ur10e/ur10e.usd", path, (0, 0, 0))
        prim.GetVariantSet("Physics").SetVariantSelection("None")
        prim.GetVariantSet("Sensor").SetVariantSelection("None")
        b.asset(f"tool_{c['tool']}", f"{path}/wrist_3_link/tool", (0, 0, 0), instance=False)
        out["arms"][k, st, role] = path


def STEP_MID(j):
    return -1.6 + 6.5 * j


assert set(RACK_KINDS.values()) == set(MARKET_X)
