"""3라인(지그 AGV) 공장용 Blender 에셋: 도어 패널·모듈 A/B·스피커·트림 A/B, 지그 AGV, 부품 랙, 완성품 랙, NG 랙,
비전 게이트, 진공 그리퍼, 너트러너, 나사 상자.

실행 (둘 중 하나)
  - Blender MCP:  exec(compile(open(".../line_assets.py").read(), "line_assets.py", "exec"), {"__file__": "...", "__name__": "__main__"})
  - 백그라운드:    blender -b --python simulation/blender/line_assets.py

도어 내판·재질·도우미 함수는 door_assets.py 것을 쓴다. 결과는 simulation/assets/line/*.usd (미터, Z-up).

좌표 약속
  도어류(패널·모듈·스피커·트림): 폭 X, 높이 Z, 실내 쪽(로봇이 보는 앞면)이 +Y. 패널·트림 원점은 도어 아래 가운데,
  모듈·스피커 원점은 자기 중심(뒷면 y=0).
  랙: 앞(로봇이 집는 쪽)이 +Y. 지그 AGV: 앞이 +X, 도어 앞면은 +Y(진행 방향 왼쪽).
  로봇 공구: 원점이 플랜지, +Z가 공구 방향.
"""
import math
import os

import bmesh
import bpy
from mathutils import Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
_ns = {"__name__": "door_assets", "__file__": os.path.join(HERE, "door_assets.py"), "result": None}
os.environ["DOOR_OUT"] = os.path.join(HERE, "..", "assets", "line")
exec(compile(open(_ns["__file__"]).read(), _ns["__file__"], "exec"), _ns)
os.environ.pop("DOOR_OUT")
box, cyl, mat, join, export = _ns["box"], _ns["cyl"], _ns["mat"], _ns["join"], _ns["export"]
cutter_prism, boolean_cut, rounded_rect_xz = _ns["cutter_prism"], _ns["boolean_cut"], _ns["rounded_rect_xz"]
set_single_material, poly_face_object, OUT = _ns["set_single_material"], _ns["poly_face_object"], _ns["OUT"]
BELT, DOOR_W = _ns["BELT"], _ns["DOOR_W"]
FACE = (math.pi / 2, 0, 0)            # 원기둥 축을 Y로
JIG_Z, JIG_Y, JIG_TILT = 0.62, 0.15, math.radians(15.0)      # factory_twin/isaac/line_arms.py의 DOOR_Z, DOOR_Y, TILT와 같아야 한다


def root(name):
    o = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(o)
    return o


def prism(name, pts, y0, y1, material, parent=None, bevel=0.0):
    o = cutter_prism(name, pts, y0=y0, y1=y1)
    o.name = name
    set_single_material(o, material)
    if bevel:
        m = o.modifiers.new("bevel", "BEVEL")
        m.width, m.segments, m.limit_method = bevel, 3, "ANGLE"
    if parent:
        o.parent = parent
    return o


def outline(inset=0.0):
    pts = [(0.03, 0.0), (1.02, 0.0), (1.08, 0.06), (1.10, 0.50), (1.07, BELT), (0.12, BELT), (0.02, 0.54), (0.0, 0.06)]
    cx, cz = 0.55, 0.31
    return [(x - DOOR_W / 2 - math.copysign(inset, x - cx), z - math.copysign(inset, z - cz)) for x, z in pts]


def materials():
    _ns["materials"]()
    g = globals()
    for k in ("STEEL", "BLUE", "ALU", "BLACK", "DARK", "ORANGE", "WHITE", "PLATE"):
        g[k] = _ns[k]
    g["PAINT"] = mat("body_paint", (0.10, 0.20, 0.34), metallic=0.55, rough=0.25)
    g["GREEN"] = mat("module_green", (0.03, 0.42, 0.20), rough=0.55)
    g["TRIM_A"] = mat("trim_dark", (0.035, 0.035, 0.04), rough=0.65)
    g["TRIM_A2"] = mat("trim_dark_insert", (0.11, 0.10, 0.10), rough=0.8)
    g["TRIM_B"] = mat("trim_grey", (0.30, 0.29, 0.27), rough=0.65)
    g["TRIM_B2"] = mat("trim_grey_insert", (0.52, 0.48, 0.42), rough=0.8)
    g["AGVBODY"] = mat("agv_blue", (0.03, 0.17, 0.55), rough=0.4)
    g["SHELL"] = mat("agv_white", (0.82, 0.84, 0.86), rough=0.4)
    g["YEL"] = mat("safety_yellow", (0.95, 0.62, 0.04), rough=0.5)
    g["RED"] = mat("ng_red", (0.72, 0.05, 0.04), rough=0.5)
    g["RACK"] = mat("rack_navy", (0.05, 0.09, 0.17), metallic=0.3, rough=0.5)
    g["RUBBER"] = mat("rubber", (0.03, 0.03, 0.03), rough=0.9)
    g["LENS"] = mat("lens", (0.02, 0.05, 0.12), metallic=0.2, rough=0.08)
    m = mat("window_glass", (0.45, 0.62, 0.66), rough=0.05)
    m.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.28
    g["GLASS"] = m


# ------------------------------------------------------------------ 도어 부품
def make_panel():
    """내판(강판) + 도장된 외판 + 창틀 + 미리 끼운 유리."""
    r = root("door_panel")
    inner = _ns["make_door_inner"]()
    inner.parent = r
    prism("outer_skin", outline(-0.004), -0.030, -0.004, PAINT, r, bevel=0.010)
    fr = [(0.13, BELT), (0.16, 0.70), (0.34, 0.99), (0.98, 1.04), (1.06, 0.96), (1.06, BELT)]
    prism("glass", [(x - DOOR_W / 2, z) for x, z in fr], 0.012, 0.018, GLASS, r)
    box("belt_molding", (0.94, 0.02, 0.022), (0.02, -0.03, BELT + 0.004), BLACK, r, bevel=0.004)
    box("outer_handle", (0.17, 0.025, 0.03), (0.38, -0.045, 0.50), DARK, r, bevel=0.008)
    return r


def make_module(name, color):
    """캐리어 + 레귤레이터 + 모터 + 하네스. 스피커는 따로 달기 때문에 자리(구멍 테두리)만 있다."""
    m = _ns["make_door_module"]()
    m.name = name
    for c in list(m.children):
        if c.name.startswith("speaker"):
            bpy.data.objects.remove(c, do_unlink=True)
        elif color is not BLUE and c.data.materials and c.data.materials[0] == BLUE:
            c.data = c.data.copy()
            c.data.materials.clear()
            c.data.materials.append(color)
    cyl(f"{name}_seat", 0.088, 0.008, (-0.20, 0.008, 0.0), DARK, rot=FACE, parent=m)
    cyl(f"{name}_hole", 0.070, 0.004, (-0.20, 0.0135, 0.0), BLACK, rot=FACE, parent=m)
    for i, (x, z) in enumerate(((-0.29, 0.14), (0.29, -0.14), (0.29, 0.14), (-0.29, -0.14))):
        cyl(f"{name}_boss{i}", 0.017, 0.012, (x, 0.018, z), ALU, rot=FACE, parent=m, verts=16)
    return m


def make_speaker():
    r = root("speaker")
    cyl("spk_frame", 0.086, 0.014, (0, 0.007, 0), BLACK, rot=FACE, parent=r, verts=40)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.066, minor_radius=0.008, location=(0, 0.015, 0), rotation=FACE,
                                     major_segments=40, minor_segments=8)
    t = bpy.context.active_object
    t.name = "spk_surround"
    t.data.materials.append(RUBBER)
    t.parent = r
    cyl("spk_cone", 0.060, 0.004, (0, 0.0155, 0), DARK, rot=FACE, parent=r, verts=40)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.024, location=(0, 0.012, 0), segments=20, ring_count=10)
    d = bpy.context.active_object
    d.name = "spk_cap"
    d.data.materials.append(ALU)
    d.parent = r
    for i in range(3):
        a = math.radians(90 + 120 * i)
        cyl(f"spk_ear{i}", 0.014, 0.012, (0.083 * math.cos(a), 0.010, 0.083 * math.sin(a)), ALU, rot=FACE, parent=r, verts=16)
    box("spk_socket", (0.03, 0.02, 0.018), (0.0, 0.012, -0.093), WHITE, r, bevel=0.002)
    return r


def make_trim(name, base, insert):
    """도어 트림: 벨트라인 아래 전체를 덮는 마감판 + 암레스트 + 핸들 + 스위치 + 스피커 그릴."""
    r = root(name)
    prism(f"{name}_base", outline(0.012), 0.105, 0.175, base, r, bevel=0.022)
    prism(f"{name}_insert", rounded_rect_xz(0.04, 0.46, 0.86, 0.15, 0.04), 0.172, 0.182, insert, r, bevel=0.004)
    box(f"{name}_arm", (0.66, 0.055, 0.07), (0.06, 0.195, 0.33), base, r, bevel=0.022)
    box(f"{name}_pull", (0.20, 0.02, 0.03), (-0.02, 0.218, 0.345), DARK, r, bevel=0.008)
    box(f"{name}_handle", (0.12, 0.018, 0.03), (0.33, 0.190, 0.49), ALU, r, bevel=0.008)
    for i in range(4):
        box(f"{name}_sw{i}", (0.03, 0.012, 0.018), (-0.20 + 0.04 * i, 0.215, 0.370), BLACK, r, bevel=0.003)
    cyl(f"{name}_grille", 0.088, 0.008, (-0.34, 0.177, 0.16), DARK, rot=FACE, parent=r, verts=40)
    for i in range(3):
        bpy.ops.mesh.primitive_torus_add(major_radius=0.03 + 0.022 * i, minor_radius=0.002, location=(-0.34, 0.182, 0.16),
                                         rotation=FACE, major_segments=32, minor_segments=6)
        t = bpy.context.active_object
        t.data.materials.append(base)
        t.parent = r
    prism(f"{name}_pocket", rounded_rect_xz(0.12, 0.12, 0.50, 0.12, 0.03), 0.172, 0.200, base, r, bevel=0.012)
    return r


# ------------------------------------------------------------------ 설비
def make_agv():
    """지그 AGV: 낮은 차체 위에 도어를 15도 눕혀 고정하는 지그. 도어 받침 윗면 z=0.62."""
    r = root("agv_jig")
    L, W = 1.70, 0.92
    box("chassis", (L, W, 0.20), (0, 0, 0.17), AGVBODY, r, bevel=0.035)
    box("skirt", (L - 0.10, W - 0.10, 0.05), (0, 0, 0.055), RUBBER, r)
    box("deck", (L - 0.16, W - 0.12, 0.05), (0, 0, 0.295), SHELL, r, bevel=0.015)
    for sx in (-1, 1):
        box(f"bumper{sx}", (0.06, W - 0.16, 0.09), (sx * (L / 2 + 0.01), 0, 0.13), YEL, r, bevel=0.02)
        box(f"lidar{sx}", (0.09, 0.09, 0.05), (sx * (L / 2 - 0.09), -sx * (W / 2 - 0.10), 0.345), BLACK, r, bevel=0.015)
        for sy in (-1, 1):
            cyl(f"wheel{sx}{sy}", 0.075, 0.05, (sx * 0.52, sy * (W / 2 - 0.05), 0.075), RUBBER, rot=FACE, parent=r, verts=24)
    box("light_front", (0.012, 0.42, 0.018), (L / 2 + 0.002, 0, 0.225), mat("agv_led", (0.2, 0.9, 1.0), rough=0.3), r)
    # 지그 프레임: 수평 받침틀 + 로봇 반대쪽으로 15도 누운 도어 틀 + 뒤 버팀대
    P = 0.05
    for y in (-0.36, 0.21):
        box(f"jrail{y}", (1.36, P, P), (0, y, 0.345), ALU, r, bevel=0.004)
    tilt = Matrix.Translation((0, JIG_Y, JIG_Z)) @ Matrix.Rotation(JIG_TILT, 4, "X") @ Matrix.Translation((0, 0, -JIG_Z))

    def lean(o):
        """도어와 같은 각도로 눕힌다."""
        o.matrix_basis = tilt @ o.matrix_basis
    for sx in (-1, 1):
        box(f"jbrace{sx}", (0.05, 0.60, 0.05), (sx * 0.655, -0.075, 0.345), ALU, r, bevel=0.004)
        lean(box(f"jpost{sx}", (0.07, 0.07, 0.72), (sx * 0.655, -0.02, 0.68), DARK, r, bevel=0.006))
        lean(box(f"clamp{sx}", (0.12, 0.10, 0.10), (sx * 0.625, 0.01, 1.00), ORANGE, r, bevel=0.012))
        lean(box(f"jaw{sx}", (0.05, 0.075, 0.045), (sx * 0.563, 0.02, 1.00), BLACK, r, bevel=0.006))
        lean(cyl(f"clampcyl{sx}", 0.026, 0.13, (sx * 0.655, 0.01, 1.11), ALU, parent=r, verts=20))
        y0, z0, y1, z1 = -0.36, 0.35, 0.02, 0.88         # 뒤 버팀대: 미는 힘을 차체 뒤쪽으로 내려보낸다
        st = box(f"strut{sx}", (0.05, 0.05, math.hypot(y1 - y0, z1 - z0)), (0, 0, 0), ALU, r, bevel=0.004)
        st.matrix_basis = (Matrix.Translation((sx * 0.655, (y0 + y1) / 2, (z0 + z1) / 2))
                           @ Matrix.Rotation(-math.atan2(y1 - y0, z1 - z0), 4, "X"))
        box(f"valve{sx}", (0.10, 0.08, 0.12), (sx * 0.52, -0.33, 0.43), YEL, r, bevel=0.01)
        lean(box(f"pad{sx}", (0.10, 0.022, 0.07), (sx * 0.34, -0.043, 0.92), RUBBER, r, bevel=0.004))
    lean(box("backrail", (1.26, 0.04, 0.05), (0, -0.074, 0.92), ALU, r, bevel=0.004))      # 도어 뒤받침
    for i, x in enumerate((-0.36, 0.0, 0.36)):
        box(f"support{i}", (0.07, 0.07, 0.22), (x, JIG_Y + 0.02, 0.47), ALU, r, bevel=0.004)
        lean(box(f"locator{i}", (0.15, 0.13, 0.05), (x, 0.02, 0.595), BLACK, r, bevel=0.010))
    return r


def rack_frame(name, w, d, h, deck, color, under=0.34, guard=True):
    """AMR이 밑으로 들어가 들 수 있는 랙. 앞(+Y)은 열려 있고 부품은 경사 레일로 앞까지 밀려 나온다."""
    r = root(name)
    P = 0.05
    for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        top = h if sy < 0 else deck + 0.10
        box(f"{name}_post{i}", (P, P, top), (sx * (w - P) / 2, sy * (d - P) / 2, top / 2), color, r, bevel=0.004)
        box(f"{name}_foot{i}", (0.09, 0.09, 0.012), (sx * (w - P) / 2, sy * (d - P) / 2, 0.006), DARK, r)
    for lv, z in enumerate({under + 0.02, deck - 0.03}):
        for sx in (-1, 1):
            box(f"{name}_ry{lv}{sx}", (P, d, P), (sx * (w - P) / 2, 0, z), color, r, bevel=0.004)
        for sy in (-1, 1):
            box(f"{name}_rx{lv}{sy}", (w, P, P), (0, sy * (d - P) / 2, z), color, r, bevel=0.004)
    box(f"{name}_deck", (w - 0.06, d - 0.04, 0.012), (0, 0, deck - 0.006), PLATE, r)
    for sx in (-1, 0, 1):
        box(f"{name}_guide{sx}", (0.03, d - 0.08, 0.02), (sx * w * 0.32, 0, deck + 0.002), YEL if guard else ALU, r)
    box(f"{name}_back", (w, 0.03, 0.05), (0, -(d - P) / 2, h - 0.03), color, r, bevel=0.004)
    for sx in (-1, 1):
        box(f"{name}_side{sx}", (0.03, d, 0.04), (sx * (w - P) / 2, 0, deck + 0.10), YEL if guard else color, r, bevel=0.004)
    return r


def make_pallet():
    """완성품 랙(팔레트): 도어 8짝을 앞(+Y)에서 밀어 넣는다. 지게차 포크는 뒤(-Y)에서 들어온다."""
    r = root("pallet_rack")
    W, D = 1.30, 1.80
    for i, x in enumerate((-0.52, 0.0, 0.52)):
        box(f"skid{i}", (0.12, D, 0.13), (x, 0, 0.065), YEL, r, bevel=0.006)
    for i in range(9):
        box(f"slat{i}", (W, 0.13, 0.025), (0, -D / 2 + 0.10 + i * (D - 0.20) / 8, 0.143), ALU, r, bevel=0.004)
    for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        box(f"ppost{i}", (0.06, 0.06, 0.95), (sx * (W / 2 - 0.03), sy * (D / 2 - 0.03), 0.60), YEL, r, bevel=0.006)
    for z in (0.62, 1.05):
        for sx in (-1, 1):
            box(f"prail{z}{sx}", (0.04, D, 0.04), (sx * (W / 2 - 0.03), 0, z), YEL, r, bevel=0.005)
        box(f"pback{z}", (W, 0.04, 0.04), (0, -(D / 2 - 0.03), z), YEL, r, bevel=0.005)
    for sx in (-1, 1):
        box(f"pguide{sx}", (0.03, D - 0.1, 0.03), (sx * 0.36, 0, 0.17), RUBBER, r)
    return r


def make_ng_rack():
    """불량 도어 적치대: 앞(+Y)에서 6짝까지 밀어 넣는다."""
    r = rack_frame("ng_rack", 1.26, 1.40, 1.30, 0.42, RED, guard=False)
    box("ng_sign", (0.62, 0.02, 0.22), (0, -0.69, 1.42), RED, r, bevel=0.006)
    box("ng_sign_in", (0.54, 0.024, 0.14), (0, -0.69, 1.42), WHITE, r, bevel=0.004)
    return r


def make_gantry():
    """비전 검사 게이트: 문형 프레임 + 카메라 2대 + 조명 바. AGV(폭 0.92)가 안팎으로 지나간다. 앞면(+Y)에서 본다."""
    r = root("vision_gate")
    W, H, Y = 2.70, 2.30, 0.95
    for sx in (-1, 1):
        box(f"gpost{sx}", (0.10, 0.10, H), (sx * W / 2, Y, H / 2), DARK, r, bevel=0.008)
        box(f"gfoot{sx}", (0.26, 0.26, 0.02), (sx * W / 2, Y, 0.01), YEL, r)
        box(f"gmark{sx}", (0.106, 0.106, 0.30), (sx * W / 2, Y, 0.45), YEL, r)
    box("gbeam", (W + 0.1, 0.12, 0.14), (0, Y, H), DARK, r, bevel=0.01)
    box("gcamrail", (1.50, 0.06, 0.06), (0, Y, 1.62), ALU, r, bevel=0.004)
    for sx in (-1, 1):
        box(f"ghang{sx}", (0.05, 0.05, H - 1.62), (sx * 0.72, Y, (H + 1.62) / 2), ALU, r)
        box(f"gcam{sx}", (0.09, 0.15, 0.09), (sx * 0.34, Y - 0.04, 1.54), BLACK, r, bevel=0.012)
        cyl(f"glens{sx}", 0.032, 0.07, (sx * 0.34, Y - 0.14, 1.54), LENS, rot=FACE, parent=r, verts=24)
    box("glight", (1.30, 0.05, 0.05), (0, Y - 0.05, 1.76), WHITE, r, bevel=0.01)
    box("gbox", (0.42, 0.24, 0.62), (W / 2 + 0.02, Y + 0.22, 1.05), SHELL, r, bevel=0.015)
    box("gscreen", (0.34, 0.012, 0.24), (W / 2 + 0.02, Y + 0.095, 1.18), LENS, r)
    return r


def make_vacuum():
    """진공 그리퍼: 흡착컵 끝 z=0.16."""
    r = root("tool_vacuum")
    cyl("vflange", 0.045, 0.03, (0, 0, 0.015), ALU, parent=r)
    cyl("vneck", 0.03, 0.05, (0, 0, 0.05), DARK, parent=r)
    box("vframe_x", (0.30, 0.04, 0.03), (0, 0, 0.085), ALU, r, bevel=0.004)
    for sx in (-1, 1):
        box(f"vframe_y{sx}", (0.04, 0.17, 0.03), (sx * 0.12, 0, 0.085), ALU, r, bevel=0.004)
        for sy in (-1, 1):
            cyl(f"vrod{sx}{sy}", 0.008, 0.04, (sx * 0.12, sy * 0.065, 0.115), DARK, parent=r, verts=12)
            bpy.ops.mesh.primitive_cone_add(radius1=0.016, radius2=0.030, depth=0.028, vertices=24,
                                            location=(sx * 0.12, sy * 0.065, 0.146))
            c = bpy.context.active_object
            c.name = f"vcup{sx}{sy}"
            c.data.materials.append(ORANGE)
            c.parent = r
    return r


def make_vacuum_small():
    """스피커용 소형 그리퍼: 흡착컵 하나, 끝 z=0.16."""
    r = root("tool_vacuum_s")
    cyl("sflange", 0.045, 0.03, (0, 0, 0.015), ALU, parent=r)
    cyl("sneck", 0.022, 0.09, (0, 0, 0.075), DARK, parent=r)
    bpy.ops.mesh.primitive_cone_add(radius1=0.018, radius2=0.040, depth=0.040, vertices=28, location=(0, 0, 0.140))
    c = bpy.context.active_object
    c.name = "scup"
    c.data.materials.append(ORANGE)
    c.parent = r
    return r


FONT = next((f for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                         "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf") if os.path.exists(f)), None)
# 바닥 글자 (공정 이름, 라인 번호 등)와 검사 결과판
LABELS = {"st00": "ST00 패널 투입", "st10": "ST10 모듈", "st20": "ST20 스피커", "st30": "ST30 검사", "st40": "ST40 트림",
          "st50": "ST50 적재", "ng": "NG 재작업", "market": "자재 슈퍼마켓", "forklift": "지게차 전용", "fg": "완성품 창고",
          "service": "AS 대기", "spare": "예비 AMR", "line1": "LINE 1", "line2": "LINE 2", "line3": "LINE 3"}


def text_mesh(name, text, size, material, depth=0.002, parent=None):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body, cu.size, cu.extrude, cu.align_x, cu.align_y = text, size, depth, "CENTER", "CENTER"
    cu.resolution_u = 3
    if FONT:
        cu.font = bpy.data.fonts.load(FONT, check_existing=True)
    o = bpy.data.objects.new(name, cu)
    bpy.context.collection.objects.link(o)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.convert(target="MESH")
    o = bpy.context.active_object
    o.name = name
    o.data.materials.clear()
    o.data.materials.append(material)
    o.parent = parent
    return o


def make_label(key):
    r = root(f"label_{key}")
    text_mesh(f"txt_{key}", LABELS[key], 0.62 if not key.startswith("line") else 1.3,
              mat("floor_text", (0.86, 0.88, 0.90), rough=0.7), parent=r)
    return r


def make_result(name, text, color):
    """검사 결과판. 앞면이 -Y (남쪽 카메라 쪽)와 +Y 양쪽."""
    r = root(name)
    m = mat(f"{name}_panel", color, rough=0.4)
    m.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (*color, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.5
    box(f"{name}_board", (1.15, 0.05, 0.50), (0, 0, 0), m, r, bevel=0.02)
    for sy, rz in ((-1, 0.0), (1, math.pi)):
        t = text_mesh(f"{name}_t{sy}", text, 0.56, WHITE, depth=0.004, parent=r)
        t.rotation_euler = (math.pi / 2, 0, rz)
        t.location = (0, sy * 0.030, -0.01)
    return r


def make_beacon(name, text, color):
    """AMR 위에 띄우는 상태 표시등. 네 방향에서 글자가 보인다."""
    r = root(name)
    m = mat(f"{name}_panel", color, rough=0.4)
    m.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (*color, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 0.35
    white = mat("beacon_text", (1.0, 1.0, 1.0), rough=0.4)
    white.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (1, 1, 1, 1)
    white.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 4.0
    box(f"{name}_body", (0.86, 0.86, 0.42), (0, 0, 0), m, r, bevel=0.03)
    for i in range(4):
        a = i * math.pi / 2
        t = text_mesh(f"{name}_t{i}", text, 0.38, white, depth=0.004, parent=r)
        t.rotation_euler = (math.pi / 2, 0, a)
        t.location = (math.sin(a) * 0.435, -math.cos(a) * 0.435, -0.01)
    return r


def make_nutrunner():
    """너트러너(전동 체결기): 비트 끝 z=0.30."""
    r = root("tool_nutrunner")
    cyl("nflange", 0.045, 0.03, (0, 0, 0.015), ALU, parent=r)
    box("nbracket", (0.09, 0.07, 0.05), (0, 0, 0.05), DARK, r, bevel=0.006)
    cyl("nmotor", 0.034, 0.12, (0, 0, 0.125), YEL, parent=r)
    cyl("nhead", 0.026, 0.05, (0, 0, 0.205), DARK, parent=r)
    cyl("nbit", 0.009, 0.075, (0, 0, 0.2625), ALU, parent=r, verts=12)
    box("nfeeder", (0.03, 0.05, 0.09), (0.045, 0, 0.17), BLACK, r, bevel=0.006)
    return r


def make_bin():
    r = root("screw_bin")
    W, D, H, T = 0.27, 0.40, 0.17, 0.012
    box("bbase", (W, D, T), (0, 0, T / 2), AGVBODY, r)
    for sx in (-1, 1):
        box(f"bx{sx}", (T, D, H), (sx * (W - T) / 2, 0, H / 2), AGVBODY, r, bevel=0.003)
    for sy in (-1, 1):
        box(f"by{sy}", (W, T, H), (0, sy * (D - T) / 2, H / 2), AGVBODY, r, bevel=0.003)
    box("bfill", (W - 0.03, D - 0.03, 0.10), (0, 0, 0.06), STEEL, r, bevel=0.01)
    return r


def dup_tree(src, name, loc):
    """부모 빈 오브젝트 아래 메시를 데이터 공유로 복제한다."""
    r = root(name)
    r.location = loc
    for c in src.children:
        o = bpy.data.objects.new(f"{name}_{c.name}", c.data)
        bpy.context.collection.objects.link(o)
        o.matrix_world = c.matrix_world.copy()
        for m in c.modifiers:
            if m.type == "BEVEL":
                n = o.modifiers.new(m.name, "BEVEL")
                n.width, n.segments, n.limit_method = m.width, m.segments, m.limit_method
        o.parent = r
    return r


def build_all():
    _ns["clear_scene"]()
    materials()
    made = {
        "door_panel": make_panel(), "module_a": make_module("module_a", BLUE), "module_b": make_module("module_b", GREEN),
        "speaker": make_speaker(), "trim_a": make_trim("trim_a", TRIM_A, TRIM_A2), "trim_b": make_trim("trim_b", TRIM_B, TRIM_B2),
        "agv_jig": make_agv(), "rack_low": rack_frame("rack_low", 1.24, 1.16, 1.25, 0.40, SHELL),
        "rack_high": rack_frame("rack_high", 1.24, 1.16, 1.25, 0.74, SHELL),
        "pallet_rack": make_pallet(), "ng_rack": make_ng_rack(), "vision_gate": make_gantry(),
        "tool_vacuum": make_vacuum(), "tool_nutrunner": make_nutrunner(), "screw_bin": make_bin(),
        "tool_vacuum_s": make_vacuum_small(), "result_ok": make_result("result_ok", "OK", (0.02, 0.55, 0.20)),
        "result_ng": make_result("result_ng", "NG", (0.80, 0.04, 0.03)),
        "beacon_fault": make_beacon("beacon_fault", "고장", (0.80, 0.03, 0.02)),
        "beacon_service": make_beacon("beacon_service", "정비", (0.85, 0.32, 0.01)),
        **{f"label_{k}": make_label(k) for k in LABELS},
    }
    bpy.context.view_layer.update()
    paths = {k: export([o], f"{k}.usd") for k, o in made.items()}
    # 미리보기: 조립된 지그 AGV와 나머지 부품을 늘어놓는다
    door = Matrix.Translation((0, JIG_Y, JIG_Z)) @ Matrix.Rotation(JIG_TILT, 4, "X")
    for k, at in (("door_panel", (0, 0, 0)), ("module_a", (0.04, 0.095, 0.33)), ("speaker", (-0.16, 0.107, 0.33))):
        made[k].matrix_basis = door @ Matrix.Translation(at)
    spots = {"trim_a": (-1.6, 0, 0.0), "trim_b": (-3.0, 0, 0.0), "module_b": (-1.6, 0, 1.1), "rack_low": (1.9, 0, 0),
             "rack_high": (3.4, 0, 0), "pallet_rack": (5.1, 0, 0), "ng_rack": (6.8, 0, 0), "vision_gate": (0, -3.2, 0),
             "tool_vacuum": (-2.6, 0, 1.0), "tool_nutrunner": (-3.1, 0, 1.0), "screw_bin": (-3.6, 0, 1.0)}
    spots.update({k: (-6 + 1.5 * i, -7 - (i % 3), 0.0) for i, k in enumerate(k for k in made if k.startswith(("label", "result", "beacon")))},
                 tool_vacuum_s=(-2.1, 0, 1.0))
    for k, p in spots.items():
        made[k].location = p
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "line_assets.blend"))
    return {"out": OUT, "n": len(paths), "polys": sum(len(o.data.polygons) for o in bpy.data.objects if o.type == "MESH")}


if __name__ == "__main__":
    result = build_all()
