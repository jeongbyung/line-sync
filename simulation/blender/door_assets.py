"""Blender로 도어 조립 셀 에셋을 만든다: 도어 내판, 도어 모듈, 도어 지그.

실행 (둘 중 하나)
  - Blender MCP / 텍스트 에디터:  exec(open(".../door_assets.py").read())
  - 백그라운드:  blender -b --python simulation/blender/door_assets.py

결과
  simulation/assets/door/{door_inner,door_module,door_jig}.usd  (미터 단위, Z-up)
  simulation/assets/door/door_assets.blend

치수는 실제 승용차 앞문을 단순화한 값 (폭 약 1.1m, 높이 약 1.05m).
좌표: 도어는 XZ 평면(폭 X, 높이 Z), 실내 쪽이 +Y. 원점은 도어 아래 가운데.
"""
import math
import os

import bmesh
import bpy

OUT = os.environ.get("DOOR_OUT") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "/home/neil/13-pjt/simulation/blender",
    "..", "assets", "door")
OUT = os.path.abspath(OUT)
os.makedirs(OUT, exist_ok=True)


# ------------------------------------------------------------------ 공통
def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    for coll in (bpy.data.meshes, bpy.data.curves, bpy.data.materials):
        for d in list(coll):
            if d.users == 0:
                coll.remove(d)


def mat(name, color, metallic=0.0, rough=0.5):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = rough
    return m


def box(name, size, loc, material, parent=None, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    if bevel:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments = bevel, 2
    o.data.materials.append(material)
    if parent:
        o.parent = parent
    return o


def cyl(name, r, depth, loc, material, rot=(0, 0, 0), parent=None, verts=32):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=depth, location=loc, rotation=rot, vertices=verts)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(material)
    if parent:
        o.parent = parent
    return o


def poly_face_object(name, pts_xz, y=0.0):
    """XZ 평면 다각형 면 하나짜리 메시."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    vs = [bm.verts.new((x, y, z)) for x, z in pts_xz]
    bm.faces.new(vs)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    return o


def boolean_cut(target, cutter):
    mod = target.modifiers.new(f"cut_{cutter.name}", "BOOLEAN")
    mod.operation, mod.object, mod.solver = "DIFFERENCE", cutter, "EXACT"
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)


def rounded_rect_xz(cx, cz, w, h, r, n=6):
    pts = []
    for (ox, oz, a0) in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180),
                         (w / 2 - r, -h / 2 + r, 270)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + ox + r * math.cos(a), cz + oz + r * math.sin(a)))
    return pts


def cutter_prism(name, pts_xz, y0=-0.3, y1=0.3):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    a = [bm.verts.new((x, y0, z)) for x, z in pts_xz]
    b = [bm.verts.new((x, y1, z)) for x, z in pts_xz]
    bm.faces.new(a[::-1])
    bm.faces.new(b)
    n = len(pts_xz)
    for i in range(n):
        bm.faces.new((a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]))
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    return o


def set_single_material(o, material):
    """불리언으로 딸려 온 빈 재질 칸을 없애고 모든 면을 한 재질로."""
    o.data.materials.clear()
    o.data.materials.append(material)
    for p in o.data.polygons:
        p.material_index = 0


def join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    for o in objs:
        for m in list(o.modifiers):
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    return o


def export(objs, filename):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
        for c in o.children_recursive:
            c.select_set(True)
    path = os.path.join(OUT, filename)
    bpy.ops.wm.usd_export(filepath=path, selected_objects_only=True, export_materials=True,
                          export_animation=False, evaluation_mode="RENDER")
    return path


STEEL = BLUE = ALU = BLACK = DARK = ORANGE = WHITE = PLATE = None


def materials():
    global STEEL, BLUE, ALU, BLACK, DARK, ORANGE, WHITE, PLATE
    STEEL = mat("steel_bare", (0.62, 0.63, 0.65), metallic=1.0, rough=0.32)
    BLUE = mat("module_blue", (0.04, 0.22, 0.72), rough=0.55)
    ALU = mat("aluminium", (0.78, 0.79, 0.8), metallic=1.0, rough=0.28)
    BLACK = mat("black_plastic", (0.02, 0.02, 0.02), rough=0.45)
    DARK = mat("dark_metal", (0.12, 0.12, 0.13), metallic=0.8, rough=0.4)
    ORANGE = mat("clamp_orange", (0.95, 0.38, 0.03), rough=0.45)
    WHITE = mat("white_plastic", (0.85, 0.85, 0.83), rough=0.5)
    PLATE = mat("jig_plate", (0.28, 0.29, 0.31), metallic=0.6, rough=0.45)


# ------------------------------------------------------------------ 1. 도어 내판
DOOR_W = 1.10
BELT = 0.62


def make_door_inner():
    # 하단 몸체 외곽 (원점 = 아래 가운데)
    ox = -DOOR_W / 2
    outline = [(0.03, 0.0), (1.02, 0.0), (1.08, 0.06), (1.10, 0.50), (1.07, BELT), (0.12, BELT), (0.02, 0.54),
               (0.0, 0.06)]
    outline = [(x + ox, z) for x, z in outline]
    body = poly_face_object("door_body", outline)
    # 테두리 플랜지 인셋 → 안쪽을 실내 방향(+Y)으로 눌러 '팬' 모양
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.faces.ensure_lookup_table()
    f = bm.faces[0]
    res = bmesh.ops.inset_individual(bm, faces=[f], thickness=0.045, depth=0.0)
    inner = [f]
    ext = bmesh.ops.extrude_face_region(bm, geom=inner)
    vs = [e for e in ext["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=vs, vec=(0, 0.085, 0))
    bm.normal_update()
    bm.to_mesh(body.data)
    bm.free()
    sol = body.modifiers.new("thick", "SOLIDIFY")
    sol.thickness, sol.offset = 0.004, 0.0
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.modifier_apply(modifier="thick")
    # 서비스 홀 (모듈이 덮는 큰 구멍), 스피커 홀, 작은 구멍들
    cuts = [cutter_prism("c_service", rounded_rect_xz(0.04, 0.33, 0.56, 0.28, 0.05)),
            cutter_prism("c_speaker", [(-0.30 + 0.075 * math.cos(a), 0.20 + 0.075 * math.sin(a))
                                       for a in [i * math.tau / 32 for i in range(32)]])]
    for i, (hx, hz, hr) in enumerate([(0.38, 0.12, 0.025), (0.38, 0.50, 0.02), (-0.15, 0.08, 0.02),
                                      (0.20, 0.08, 0.018), (-0.42, 0.45, 0.022)]):
        cuts.append(cutter_prism(f"c_h{i}", [(hx + hr * math.cos(a), hz + hr * math.sin(a))
                                             for a in [k * math.tau / 20 for k in range(20)]]))
    for c in cuts:
        boolean_cut(body, c)
    body.data.materials.append(STEEL)
    # 경첩 보강판 (앞쪽 모서리)
    parts = [body]
    for zh in (0.14, 0.44):
        parts.append(box(f"hinge_{zh}", (0.05, 0.10, 0.12), (ox + 0.03, 0.05, zh), STEEL, bevel=0.005))
    # 도어 래치 보강 (뒤쪽)
    parts.append(box("latch", (0.04, 0.08, 0.10), (ox + 1.07, 0.04, 0.32), STEEL, bevel=0.004))
    # 벨트라인 보강 레일
    parts.append(box("belt_rail", (0.92, 0.02, 0.03), (0.0, 0.01, BELT - 0.02), STEEL, bevel=0.003))
    # 창틀 (A필러 경사 → 지붕 → 뒤쪽 수직)
    frame_pts = [(0.13, BELT), (0.16, 0.70), (0.34, 0.99), (0.98, 1.04), (1.06, 0.96), (1.06, BELT)]
    cu = bpy.data.curves.new("frame_curve", "CURVE")
    cu.dimensions = "3D"
    sp = cu.splines.new("POLY")
    sp.points.add(len(frame_pts) - 1)
    for i, (x, z) in enumerate(frame_pts):
        sp.points[i].co = (x + ox, 0.02, z, 1)
    cu.bevel_depth, cu.bevel_resolution = 0.016, 3
    fo = bpy.data.objects.new("window_frame", cu)
    bpy.context.collection.objects.link(fo)
    bpy.context.view_layer.objects.active = fo
    fo.select_set(True)
    bpy.ops.object.convert(target="MESH")
    fo.data.materials.append(STEEL)
    parts.append(fo)
    door = join(parts, "door_inner")
    set_single_material(door, STEEL)
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35))
    return door


# ------------------------------------------------------------------ 2. 도어 모듈
def make_door_module():
    root = bpy.data.objects.new("door_module", None)
    bpy.context.collection.objects.link(root)
    # 파란 캐리어 판 (서비스 홀보다 조금 크게) + 테두리 립
    plate = cutter_prism("carrier", rounded_rect_xz(0.0, 0.0, 0.64, 0.36, 0.05), y0=0.0, y1=0.004)
    plate.name = "carrier_plate"
    plate.data.materials.append(BLUE)
    plate.parent = root
    lip_out = cutter_prism("lip", rounded_rect_xz(0.0, 0.0, 0.64, 0.36, 0.05), y0=0.0, y1=0.018)
    lip_in = cutter_prism("lip_in", rounded_rect_xz(0.0, 0.0, 0.60, 0.32, 0.04), y0=-0.1, y1=0.1)
    boolean_cut(lip_out, lip_in)
    lip_out.name = "carrier_lip"
    set_single_material(lip_out, BLUE)
    lip_out.parent = root
    # 보강 리브
    for i, x in enumerate((-0.18, 0.0, 0.18)):
        box(f"rib{i}", (0.012, 0.012, 0.30), (x, 0.01, 0.0), BLUE, root)
    # 윈도우 레귤레이터 레일 2개 (위로 길게) + 캐리어 블록
    for i, x in enumerate((-0.14, 0.14)):
        box(f"rail{i}", (0.03, 0.012, 0.56), (x, 0.016, 0.08), ALU, root, bevel=0.002)
        box(f"slider{i}", (0.05, 0.025, 0.05), (x, 0.03, 0.22), WHITE, root, bevel=0.004)
        box(f"rail_clip_top{i}", (0.04, 0.02, 0.02), (x, 0.02, 0.35), BLACK, root)
    # 레귤레이터 케이블 (X자)
    for i, (a, b) in enumerate((((-0.14, -0.18), (0.14, 0.32)), ((0.14, -0.18), (-0.14, 0.32)))):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        cyl(f"cable{i}", 0.0025, L, ((a[0] + b[0]) / 2, 0.022, (a[1] + b[1]) / 2), DARK,
            rot=(0, math.pi / 2 - ang, 0), parent=root, verts=8)
    # 모터 + 기어박스
    cyl("motor", 0.035, 0.07, (0.05, 0.05, -0.10), BLACK, rot=(math.pi / 2, 0, 0), parent=root)
    box("gearbox", (0.09, 0.035, 0.07), (0.05, 0.022, -0.10), DARK, root, bevel=0.006)
    # 스피커 (테두리 + 콘 + 자석)
    cyl("speaker_ring", 0.085, 0.012, (-0.20, 0.012, 0.0), BLACK, rot=(math.pi / 2, 0, 0), parent=root)
    bpy.ops.mesh.primitive_cone_add(radius1=0.075, radius2=0.02, depth=0.035, location=(-0.20, 0.025, 0.0),
                                    rotation=(-math.pi / 2, 0, 0), vertices=32)
    cone = bpy.context.active_object
    cone.name = "speaker_cone"
    cone.data.materials.append(DARK)
    cone.parent = root
    cyl("speaker_magnet", 0.03, 0.03, (-0.20, 0.05, 0.0), DARK, rot=(math.pi / 2, 0, 0), parent=root)
    # 배선 하네스 + 커넥터
    box("harness", (0.30, 0.012, 0.012), (0.10, 0.02, -0.15), BLACK, root)
    box("connector", (0.04, 0.025, 0.03), (0.26, 0.02, -0.15), WHITE, root, bevel=0.003)
    # 고정 클립
    for i, (x, z) in enumerate(((-0.29, 0.14), (0.29, 0.14), (-0.29, -0.14), (0.29, -0.14))):
        cyl(f"clip{i}", 0.01, 0.015, (x, 0.012, z), WHITE, rot=(math.pi / 2, 0, 0), parent=root, verts=12)
    return root


# ------------------------------------------------------------------ 3. 도어 지그
def make_door_jig():
    root = bpy.data.objects.new("door_jig", None)
    bpy.context.collection.objects.link(root)
    W, D, H, P = 1.30, 0.55, 0.72, 0.045      # 폭, 깊이, 높이, 프로파일 단면
    for i, (x, y) in enumerate(((-W / 2, -D / 2), (W / 2, -D / 2), (-W / 2, D / 2), (W / 2, D / 2))):
        box(f"leg{i}", (P, P, H), (x, y, H / 2), ALU, root, bevel=0.003)
        box(f"foot{i}", (0.08, 0.08, 0.015), (x, y, 0.0075), DARK, root)
    for z in (0.12, H - P / 2):
        for i, y in enumerate((-D / 2, D / 2)):
            box(f"railx_{z}_{i}", (W, P, P), (0, y, z), ALU, root, bevel=0.003)
        for i, x in enumerate((-W / 2, W / 2)):
            box(f"raily_{z}_{i}", (P, D, P), (x, 0, z), ALU, root, bevel=0.003)
    box("top_plate", (W + 0.06, D + 0.06, 0.02), (0, 0, H + 0.01), PLATE, root, bevel=0.004)
    # 도어 받침 (검정 V블록) + 위치결정 핀
    for i, x in enumerate((-0.38, 0.0, 0.38)):
        box(f"locator{i}", (0.16, 0.12, 0.06), (x, 0.0, H + 0.05), BLACK, root, bevel=0.01)
    for i, x in enumerate((-0.25, 0.25)):
        cyl(f"pin{i}", 0.008, 0.05, (x, 0.0, H + 0.105), ALU, parent=root, verts=12)
    # 주황 클램프 기둥 + 토글 손잡이 (도어 양 끝을 잡음)
    for i, x in enumerate((-0.52, 0.52)):
        box(f"clamp_body{i}", (0.09, 0.09, 0.22), (x, 0.0, H + 0.13), ORANGE, root, bevel=0.008)
        box(f"clamp_jaw{i}", (0.05, 0.06, 0.04), (x - math.copysign(0.05, x), 0.0, H + 0.21), ORANGE, root,
            bevel=0.004)
        cyl(f"toggle{i}", 0.012, 0.16, (x, 0.09, H + 0.18), BLACK, rot=(math.pi / 2.6, 0, 0), parent=root, verts=12)
        cyl(f"knob{i}", 0.02, 0.04, (x, 0.16, H + 0.24), BLACK, rot=(math.pi / 2.6, 0, 0), parent=root, verts=16)
    return root


# ------------------------------------------------------------------ 실행
def build_all(export_usd=True):
    clear_scene()
    materials()
    door = make_door_inner()
    module = make_door_module()
    jig = make_door_jig()
    paths = {}
    if export_usd:
        paths["door_inner"] = export([door], "door_inner.usd")
        paths["door_module"] = export([module], "door_module.usd")
        paths["door_jig"] = export([jig], "door_jig.usd")
    # 미리보기 배치: 지그 위에 도어, 그 앞에 모듈
    door.location = (0, 0.0, 0.72 + 0.08)
    module.location = (0.04, 0.35, 1.13)
    jig.location = (0, 0, 0)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "door_assets.blend"))
    return {"out": OUT, "paths": paths,
            "polys": sum(len(o.data.polygons) for o in bpy.data.objects if o.type == "MESH")}


if __name__ == "__main__" or "result" not in globals():
    result = build_all()
