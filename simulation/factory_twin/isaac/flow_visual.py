"""자재 흐름 연출: 관제·생산 상태를 보고 부품·도어·상자를 실제 물체처럼 옮긴다.

흐름
  빈 도어(도어 탈거장)·모듈(모듈 창고) → AMR → 셀 입구: 입구 로봇팔이 컨베이어 머리에 놓음 → 작업 위치
  → 조립 로봇: 도어를 지그에 세움 → 차종에 맞는 모듈(A 파랑, B 초록) 장착 → 체결
  → 완성 도어를 지그에서 들어 컨베이어에 눕힘 → 출구 끝 → AMR → 도어 장착장(뗀 차에 다시 닮)
  나사 상자는 컨베이어를 타지 않는다: 입구 로봇팔이 AMR에서 셀 옆 선반으로 바로 옮기고, 나사는 자동 공급기가
  조립 로봇에 보낸다. 상자가 비면 입구 로봇팔이 빈 상자를 AMR에 실어 보낸다.

잡기
  모든 물체는 '표준 파지'로 잡는다: 그리퍼 축(tool z)이 물체의 앞면 법선(로컬 +Y)의 반대, tool x가 로컬 +X.
  그래서 물체가 어떤 자세에 있든 같은 규칙으로 접근 자세가 나오고, 잡은 동안 물체는 그리퍼에 고정돼
  그리퍼가 눕혀지면 같이 눕고 세워지면 같이 선다(눕힌 도어를 지그에 세우기, 그 반대).

물리가 아니라 보여주기용 운동학 연출이다. 수량·타이밍은 생산 모델이 정하고, 연출은 그 상태를 따라간다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..interlock import HS
from ..orchestrator import Phase
from .factory_scene import tint_module

AMR_TOP = 0.23
TIP = 0.155                      # UR10e tool0 → 2F-85 손가락 끝
BELT_SPEED = 0.6                 # m/s
SLOT = 1.25                      # 컨베이어 위 물체 간격
APPROACH = 0.22                  # 집기·놓기 전 접근 거리
ARM_A_SLOW = 0.75                # 조립 로봇 동작 속도 배율 (작을수록 빠름)
HOME = np.array([0.0, -1.4, 1.6, -1.8, -1.57, 0.0])


# ---------------------------------------------------------------- 회전 유틸 (w, x, y, z)
def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def qconj(q):
    return np.array([q[0], -q[1], -q[2], -q[3]])


def qz(a):
    return np.array([math.cos(a / 2), 0.0, 0.0, math.sin(a / 2)])


def qx(a):
    return np.array([math.cos(a / 2), math.sin(a / 2), 0.0, 0.0])


def qmat(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def mat2q(R):
    R = np.asarray(R, dtype=float)
    t = R[0, 0] + R[1, 1] + R[2, 2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = [0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [(R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s]
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    return q / np.linalg.norm(q)


def slerp(q0, q1, t):
    d = float(np.dot(q0, q1))
    if d < 0:
        q1, d = -q1, -d
    if d > 0.9995:
        q = q0 + t * (q1 - q0)
        return q / np.linalg.norm(q)
    th = math.acos(d)
    return (math.sin((1 - t) * th) * q0 + math.sin(t * th) * q1) / math.sin(th)


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- 물체 정의
FLAT = qx(math.pi / 2)                                    # 도어·모듈: 앞면(+Y)이 위(+Z)로 눕힘
CENTER = {"door": np.array([0.0, 0.05, 0.52]), "bare": np.array([0.0, 0.05, 0.52]),
          "module": np.array([0.04, 0.02, 0.0]), "klt": np.array([0.0, 0.0, 0.0])}
GRASP = {"door": np.array([0.04, 0.10, 0.40]), "bare": np.array([0.04, 0.10, 0.40]),
         "module": np.array([0.0, 0.05, 0.0]), "klt": np.array([0.0, 0.0, 0.16])}
Q_GRASP = qx(math.pi / 2)        # 표준 파지: 물체 좌표계에서 본 그리퍼 자세 (tool z = 로컬 -Y)
Q_GRASP_KLT = qx(math.pi)        # 상자는 위에서 수직으로 (tool z = 아래)


def flat_pose(kind, x, y, z_surface, yaw):
    """표면 위에 눕혀 놓은 자세 (상자는 그대로 세움)."""
    if kind == "klt":
        return np.array([x, y, z_surface]), qz(yaw)
    q = qmul(qz(yaw), FLAT)
    c = qmat(q) @ CENTER[kind]
    return np.array([x - c[0], y - c[1], z_surface - c[2] + 0.002]), q


def grasp_of(kind):
    return Q_GRASP_KLT if kind == "klt" else Q_GRASP


def tool_from_item(kind, p, q):
    """물체 자세 → 손끝 위치·그리퍼 자세."""
    tip = np.asarray(p) + qmat(q) @ GRASP[kind]
    return tip, qmul(q, grasp_of(kind))


@dataclass
class Item:
    kind: str
    prim: object
    car: str = ""                      # 모듈·완성 도어의 차종 (A | B)
    state: str = "hidden"
    data: dict = field(default_factory=dict)

    def put(self, pos, quat):
        self.prim.set_world_pose(position=np.asarray(pos, dtype=float), orientation=np.asarray(quat, dtype=float))

    def pose(self):
        p, q = self.prim.get_world_pose()
        return np.array(p), np.array(q)


class ArmScript:
    """키프레임 자세 사이를 보간하는 로봇팔 + 손끝 FK."""

    def __init__(self, art, base, yaw):
        from isaacsim.robot_motion.motion_generation import LulaKinematicsSolver, interface_config_loader

        self.art = art
        self.solver = LulaKinematicsSolver(**interface_config_loader.load_supported_lula_kinematics_solver_config("UR10e"))
        self.solver.set_robot_base_pose(np.array(base, dtype=float), qz(yaw))
        names = list(art.dof_names)
        self.idx = np.array([names.index(n) for n in ("shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint",
                                                      "wrist_1_joint", "wrist_2_joint", "wrist_3_joint")])
        self.finger = names.index("finger_joint") if "finger_joint" in names else None
        self.q = HOME.copy()
        self.grip = 0.0
        self.keys: list = []
        self.busy_until = -1.0

    def ik(self, tip, q_tool, seed=None):
        z = qmat(q_tool)[:, 2]
        target = np.asarray(tip) - z * TIP
        # 직전 자세에서 시작해 못 풀면 기본 자세에서 다시 (IK는 시작 자세에 따라 수렴이 갈린다)
        for start in (seed if seed is not None else self.q, HOME):
            q, ok = self.solver.compute_inverse_kinematics("tool0", target, np.asarray(q_tool), warm_start=start)
            if ok:
                return np.array(q)[:6]
        return None

    def tip_frame(self):
        p, R = self.solver.compute_forward_kinematics("tool0", self.q)
        R = np.asarray(R)
        return np.asarray(p) + R[:, 2] * TIP, mat2q(R)

    def play(self, now, keys):
        out, q = [], self.q.copy()
        for t, qq, g in keys:
            if qq is not None:
                q = qq
            out.append((now + t, q.copy(), g))
        self.keys = [(now, self.q.copy(), self.grip)] + out
        self.busy_until = out[-1][0]

    def update(self, now):
        from isaacsim.core.utils.types import ArticulationAction
        if self.keys:
            if now >= self.keys[-1][0]:
                _, self.q, self.grip = self.keys[-1]
                self.keys = []
            else:
                for (t0, q0, g0), (t1, q1, g1) in zip(self.keys, self.keys[1:]):
                    if t0 <= now < t1:
                        s = smooth((now - t0) / max(t1 - t0, 1e-6))
                        self.q = q0 + (q1 - q0) * s
                        self.grip = g0 + (g1 - g0) * s
                        break
        q_all, idx = self.q, self.idx
        if self.finger is not None:
            q_all = np.concatenate([self.q, [0.7 * self.grip]])
            idx = np.concatenate([self.idx, [self.finger]])
        # 순간이동만 하면 관절 드라이브가 예전 목표로 끌어당긴다 → 목표값도 같이
        self.art.set_joint_positions(q_all, joint_indices=idx)
        self.art.apply_action(ArticulationAction(joint_positions=q_all, joint_indices=idx))

    def free(self, now):
        return now >= self.busy_until and not self.keys


@dataclass
class CellState:
    jig: Item | None = None            # 지그 위 도어
    needs_install: bool = False        # 빈 도어 → 모듈 장착 필요 (1번 셀)
    fastened: bool = False
    fasten_end: float = -1.0           # 체결 동작이 끝나는 시각 (끝나면 생산 완료 보고)
    reported: bool = False
    staging: Item | None = None        # 대기 테이블 위 부품(모듈/부품 상자)
    pending_unload: int = 0            # 생산 모델이 알린 가공 완료 수
    car: str = "A"                     # 지그 위 도어에 달린 모듈의 차종
    hold: bool = False                 # HOLD(품번 불일치): 모듈은 불량 상자로, 빈 도어는 체결 없이 내보냄
    action: str = "idle"


class FlowVisualizer:
    def __init__(self, world, orch, prod, scene, layout, door_dir: str, pool=(12, 12, 24, 20), poses=None):
        from isaacsim.core.prims import SingleXFormPrim
        from isaacsim.core.utils.stage import add_reference_to_stage

        self.o, self.prod, self.L = orch, prod, layout
        self.geo = scene["cell_geo"]
        self._ref, self._xf = add_reference_to_stage, SingleXFormPrim
        self.door_dir = door_dir
        self.poses = poses            # PoseBuffer: 물체 자세를 화면 그릴 때만 몰아서 쓴다
        self.items: list[Item] = []
        self.stage = world.stage
        self.free = {k: [] for k in (("module", "A"), ("module", "B"), ("door", "A"), ("door", "B"), ("bare", ""), ("klt", ""))}
        self.n = {k: 0 for k in self.free}
        for key in self.free:          # pool: 차종마다 모듈·완성 도어, 그리고 빈 도어·나사 상자
            for _ in range(pool[("module", "door", "bare", "klt").index(key[0])]):
                self.free[key].append(self._new(*key))
        self.shelf = {k: [None] * len(g["shelf"]) for k, g in self.geo.items()}      # 나사 선반 칸 → 상자
        self.by_task: dict[str, Item] = {}
        self.queue_in = {k: [] for k in self.geo}
        self.queue_out = {k: [] for k in self.geo}
        self.cell = {k: CellState() for k in self.geo}
        self.made_prev = {c.k: c.produced for c in prod.cells}
        self.hs_seen: set = set()
        self.arms = {}
        for k, arms_ in scene["cell_arms"].items():
            g = self.geo[k]
            self.arms[k] = {"in": ArmScript(arms_[0], *g["arm_in"]), "a": ArmScript(arms_[1], *g["arm_a"])}
        self.stats = {"arm_in": 0, "to_jig": 0, "to_staging": 0, "installed": 0, "fastened": 0, "unloaded": 0,
                      "shipped": 0, "ik_fail": 0, "spawned": 0}
        self.fail_log: list = []
        self._bootstrap()

    # ---------------------------------------------------------------- 물체 풀
    def _new(self, kind, car=""):
        i = self.n[kind, car]
        self.n[kind, car] += 1
        path = f"/World/Items/{kind}{car}{i:03d}"
        if kind == "module":
            self._ref(self.door_dir + "door_module.usd", path)
        elif kind == "bare":
            self._ref(self.door_dir + "door_inner.usd", path)
        elif kind == "klt":
            from isaacsim.storage.native import get_assets_root_path
            self._ref(get_assets_root_path() + "/Isaac/Props/KLT_Bin/small_KLT_visual.usd", path)
        else:     # 모듈이 장착된 도어
            import omni.usd
            from pxr import UsdGeom
            UsdGeom.Xform.Define(omni.usd.get_context().get_stage(), path)
            self._ref(self.door_dir + "door_inner.usd", path + "/inner")
            self._ref(self.door_dir + "door_module.usd", path + "/module")
            self._xf(path + "/module", translation=np.array([0.04, 0.095, 0.33]))
        if car == "B":
            tint_module(self.stage, path)
        xf = self._xf(path, position=np.array([0.0, 0.0, -20.0]))
        return Item(kind, self.poses.wrap(xf) if self.poses is not None else xf, car)

    def take(self, kind, car=None) -> Item:
        key = (kind, (car or "A") if kind in ("module", "door") else "")
        it = self.free[key].pop() if self.free[key] else self._new(*key)
        it.state, it.data = "idle", {}
        self.items.append(it)
        return it

    def release(self, it: Item):
        it.state, it.data = "hidden", {}
        it.prim.set_world_pose(position=np.array([0.0, 0.0, -20.0]))
        if it in self.items:
            self.items.remove(it)
        for q in list(self.queue_in.values()) + list(self.queue_out.values()):
            if it in q:
                q.remove(it)
        self.free[it.kind, it.car].append(it)

    def _bootstrap(self):
        """웜 스타트: 이미 가공을 시작한 셀에는 지그 위 빈 도어와 컨베이어 위 모듈을, 선반에는 나사 상자를 놓는다."""
        for c in self.prod.cells:
            if hasattr(self.prod, "screw_state"):
                for si in range(min(self.prod.screw_state(c)["boxes"], len(self.shelf[c.k]))):
                    box = self.shelf[c.k][si] = self.take("klt")
                    box.put(*self.shelf_pose(c.k, si))
                    box.state = "shelved"
            ready = all(getattr(c, a_, 0) >= 1 for a_ in ("door", "module"))
            if c.busy_until < 0 and not ready:
                continue
            k, g, st = c.k, self.geo[c.k], self.cell[c.k]
            door = self.take("bare")
            p, yaw = g["jig_door"]
            door.put(np.array(p), qz(yaw))
            door.state = "on_jig"
            st.jig, st.needs_install, st.fastened = door, True, False
            unit = getattr(c, "current", None) or next(iter(getattr(c, "plan", ())), None)
            self._to_belt(self.take("module", unit.car_type if unit else None), k, g["work_y"], "in")
            self.stats["spawned"] += 2

    # ---------------------------------------------------------------- 자세 도우미
    def amr_pose(self, agent, kind):
        x, y = agent.robot.position()
        return flat_pose(kind, x, y, AMR_TOP, agent.robot.heading())

    def belt_pose(self, k, kind, y):
        g = self.geo[k]
        return flat_pose(kind, g["conv_x"], y, g["belt_z"], math.pi / 2)

    def shelf_pose(self, k, slot):
        x, y, z = self.geo[k]["shelf"][slot]
        return flat_pose("klt", x, y, z, 0.0)

    def _to_belt(self, it, k, y, which):
        it.put(*self.belt_pose(k, it.kind, y))
        it.state, it.data = f"belt_{which}", {"k": k, "y": y}
        (self.queue_in if which == "in" else self.queue_out)[k].append(it)

    def lerp(self, it, p1, q1, t0, t1, then, arc=0.0):
        p0, q0 = it.pose()
        it.state = "lerp"
        it.data = {"p0": p0, "q0": q0, "p1": np.array(p1), "q1": np.array(q1), "t0": t0, "t1": t1, "then": then,
                   "arc": arc}

    @staticmethod
    def _item_kind(t, geo):
        # 병렬 셀: 빈 도어(blank) → 도어 내판, 모듈 → 파란 모듈, 나사 상자(새것·빈 것) → KLT 상자, 완성품 → 모듈 달린 도어
        return {"blank": "bare", "module": "module", "screws": "klt", "finished": "door", "return": "klt", "hold": "bare",
                "semi": "door", "supply": "module"}[t.kind]

    # ---------------------------------------------------------------- 집기·놓기 (범용)
    def pick_place(self, arm, it, place_p, place_q, now, then, slow=1.0) -> bool:
        p0, q0 = it.pose()
        tip0, qt0_ = tool_from_item(it.kind, p0, q0)
        tip1, qt1_ = tool_from_item(it.kind, place_p, place_q)
        appr = 0.10 if it.kind == "klt" else APPROACH      # 상자는 위에서 수직 접근이라 짧게 (팔 길이 한계)
        # 그리퍼는 축(tool z)을 중심으로 돌려 잡아도 같은 파지 → 0, 180, ±90도를 차례로 시도
        for spin in (0.0, math.pi, math.pi / 2, -math.pi / 2):
            qt0, qt1 = qmul(qt0_, qz(spin)), qmul(qt1_, qz(spin))
            z0, z1 = qmat(qt0)[:, 2], qmat(qt1)[:, 2]
            a0 = arm.ik(tip0 - z0 * appr, qt0)
            g0 = arm.ik(tip0, qt0, a0) if a0 is not None else None
            a1 = arm.ik(tip1 - z1 * appr, qt1, a0) if g0 is not None else None
            g1 = arm.ik(tip1, qt1, a1) if a1 is not None else None
            if g1 is not None:
                break
        if any(v is None for v in (a0, g0, a1, g1)):
            self.stats["ik_fail"] += 1
            self.fail_log.append({"kind": it.kind, "then": then[0], "ok": [v is not None for v in (a0, g0, a1, g1)]})
            return False
        s = slow
        keys = [(1.4 * s, a0, 0.0), (2.2 * s, g0, 0.0), (2.6 * s, None, 1.0), (3.4 * s, a0, 1.0),
                (5.4 * s, a1, 1.0), (6.2 * s, g1, 1.0), (6.6 * s, None, 0.0), (7.4 * s, a1, 0.0)]
        arm.play(now, keys)
        follow = it.data.get("agent") if it.state == "on_amr" else None
        it.state = "wait_grip"
        it.data = {"arm": arm, "grab": now + 2.6 * s, "drop": now + 6.6 * s, "agent": follow,
                   "place": (np.array(place_p), np.array(place_q)), "then": then}
        return True

    def go_home(self, arm, now):
        if np.max(np.abs(arm.q - HOME)) > 0.05:
            arm.play(now, [(1.8, HOME, 0.0)])

    # ---------------------------------------------------------------- 매 프레임
    def update(self, now, dt):
        self._watch_agents(now)
        self._watch_production()
        for k in self.geo:
            self._cell_brain(k, now)
        for arms in self.arms.values():
            for a in arms.values():
                a.update(now)
        for it in list(self.items):
            self._step_item(it, now, dt)

    def _watch_production(self):
        pass    # 병렬 셀: 생산 완료는 연출(로봇 체결 끝)이 생산 모델에 알린다

    def _watch_agents(self, now):
        for a in self.o.agents.values():
            t = a.task
            if t is None:
                continue
            it = self.by_task.get(t.id)
            node = self.L.nodes[a.robot.node]
            if a.phase == Phase.LOADING and it is None:
                kind = self._item_kind(t, self.geo)
                if t.kind == "return" and self._empty_to_amr(t, a, now):
                    continue
                it = self._pickup_source(t, kind, t.car_type)
                if it is None:      # 창고: 도크 옆 이송대에서 AMR로 옆으로 밀어 올림 (롤러 이송)
                    it = self.take(kind, t.car_type)
                    it.put(*flat_pose(kind, node.x - 1.25, node.y + 0.2, AMR_TOP, 0.0))
                self.lerp(it, *self.amr_pose(a, kind), now, max(a.until, now + 0.5), ("on_amr", a.id))
                self.by_task[t.id] = it
            elif a.phase == Phase.UNLOADING and it is not None and it.state == "on_amr":
                if node.kind == "fg":
                    p, q = flat_pose(it.kind, node.x - 1.25, node.y - 0.2, AMR_TOP, 0.0)
                    self.stats["shipped"] += 1
                else:
                    p, q = flat_pose(it.kind, node.x - 1.25, node.y + 0.2, AMR_TOP, 0.0)
                self.lerp(it, p, q, now, max(a.until, now + 0.5), ("vanish", now + 12.0))
                del self.by_task[t.id]
            elif a.phase == Phase.DOCKED and a.handshake and a.handshake.state == HS.BUSY_ON and it is not None \
                    and it.state == "on_amr" and (t.id, a.handshake.attempts) not in self.hs_seen:
                k = next((kk for kk, g in self.geo.items() if g["in_dock"] == t.dropoff), None)
                if k is None:
                    continue
                self.hs_seen.add((t.id, a.handshake.attempts))
                g = self.geo[k]
                arm = self.arms[k]["in"]
                if it.kind == "klt":        # 나사 상자: 컨베이어가 아니라 셀 옆 선반의 빈칸으로
                    slot = self.shelf[k].index(None) if None in self.shelf[k] else len(self.shelf[k]) - 1
                    if self.shelf[k][slot] is not None:
                        self.release(self.shelf[k][slot])
                    self.shelf[k][slot] = it
                    place, then = self.shelf_pose(k, slot), ("shelved",)
                    self.stats["shelved"] = self.stats.get("shelved", 0) + 1
                else:
                    place, then = self.belt_pose(k, it.kind, g["head_y"]), ("belt_in", k)
                if self.pick_place(arm, it, *place, now, then, slow=a.handshake.station.transfer_sec / 9.0):
                    self.stats["arm_in"] += 1
                else:                       # 못 닿으면 롤러 이송처럼 밀어 넣는다
                    self.lerp(it, *place, now, now + 6.0, then)
                del self.by_task[t.id]

    def _empty_to_amr(self, t, a, now) -> bool:
        """빈 나사 상자 회수: 입구 로봇팔이 선반에서 가장 먼저 들어온 상자를 AMR에 싣는다."""
        k = next((kk for kk, g in self.geo.items() if g["in_dock"] == t.pickup), None)
        boxes = [b for b in self.shelf[k] if b is not None and b.state == "shelved"] if k is not None else []
        if not boxes:
            return False
        box = min(boxes, key=lambda b: b.data.get("at", -1.0))
        self.shelf[k][self.shelf[k].index(box)] = None
        self.by_task[t.id] = box
        sec, arm, pose = max(a.until - now, 0.5), self.arms[k]["in"], self.amr_pose(a, "klt")
        if not (arm.free(now) and self.pick_place(arm, box, *pose, now, ("on_amr", a.id), slow=sec / 6.8)):
            self.lerp(box, *pose, now, now + sec, ("on_amr", a.id), arc=0.3)
        self.stats["empties"] = self.stats.get("empties", 0) + 1
        return True

    def _pickup_source(self, t, kind, car=None):
        k = next((kk for kk, g in self.geo.items() if g["out_dock"] == t.pickup), None)
        if k is None:
            return None
        g = self.geo[k]
        if kind in ("door", "bare"):
            # 출구 끝에 도착한 도어, 없으면 아직 컨베이어 위를 가는 중인 도어(가장 앞선 것)를 가져간다
            # (bare = HOLD로 체결 없이 나가는 빈 도어)
            if self.queue_out[k]:
                it = min(self.queue_out[k], key=lambda x: x.data["y"])
                self.queue_out[k].remove(it)
                return it
            self.stats["spawned"] += 1
        it = self.take(kind, car)
        it.put(*(self.belt_pose(k, kind, g["out_y"]) if kind in ("door", "bare") else
                 flat_pose(kind, g["conv_x"] + 0.9, g["out_y"], 0.0, 0.0)))
        return it

    # ---------------------------------------------------------------- 셀: 조립 로봇이 다음 동작을 고른다
    def _head(self, k):
        g = self.geo[k]
        q = self.queue_in[k]
        if q and q[0].state == "belt_in" and abs(q[0].data["y"] - g["work_y"]) < 0.03:
            return q[0]
        return None

    def _cell_brain(self, k, now):
        """병렬 셀: 빈 도어를 지그에 → 모듈 장착 → 체결(나사는 자동 공급기) → (체결 끝 = 생산 완료 보고) → 완성 도어 반출."""
        arm, st, g = self.arms[k]["a"], self.cell[k], self.geo[k]
        # 체결이 끝나면 생산 모델에 완료를 알린다 (로봇 작업 완료 = 생산 완료)
        if st.fastened and not st.reported and now >= st.fasten_end:
            if getattr(self.prod, "external_completion", False):
                self.prod.complete(k)
            st.reported = True
        if not arm.free(now):
            return
        head = self._head(k)
        jp, jyaw = g["jig_door"]
        # 0) HOLD(웹이 품번 불일치로 보류): 모듈은 장착하지 않고 불량 상자로, 빈 도어는 체결 없이 출구로
        held = getattr(self.prod, "is_held", None) is not None and self.prod.is_held(k)
        if held and st.jig is not None and st.jig.state == "on_jig" and not st.fastened:
            if st.needs_install:
                mod = head if head is not None and head.kind == "module" else \
                    (st.staging if st.staging is not None and st.staging.kind == "module" else None)
                if mod is None:
                    st.action = "hold_wait"          # 모듈이 아직 안 왔다
                    self.go_home(arm, now)
                    return
                self._reject(k, mod, now)
                st.needs_install = False
            elif st.jig.kind == "door" and not st.hold:
                # 품번 확인(AT_STATION)은 마지막 부품이 온 뒤라 모듈이 이미 달려 있다 → 떼어 불량 상자로
                p, q = st.jig.pose()
                self.release(st.jig)
                bare = self.take("bare")
                bare.put(p, q)
                bare.state = "on_jig"
                st.jig = bare
                mp, myaw = g["module_mount"]
                mod = self.take("module", st.car)
                mod.put(np.array(mp), qz(myaw))
                self._reject(k, mod, now)
            st.hold = True
            if self._drop_clear(k) and self.pick_place(arm, st.jig, *self.belt_pose(k, st.jig.kind, g["drop_y"]),
                                                       now, ("belt_out", k), slow=ARM_A_SLOW):
                st.jig, st.hold, st.fastened, st.reported, st.action = None, False, False, False, "hold_out"
                self.prod.hold(k)
                self.stats["held"] = self.stats.get("held", 0) + 1
            return
        # 1) 완성 → 도어를 지그에서 들어 컨베이어에 눕힘
        if st.jig is not None and st.fastened and st.reported and self._drop_clear(k):
            if self.pick_place(arm, st.jig, *self.belt_pose(k, "door", g["drop_y"]), now, ("belt_out", k),
                               slow=ARM_A_SLOW):
                st.jig, st.fastened, st.reported, st.action = None, False, False, "unload"
                self.stats["unloaded"] += 1
                return
        # 2) 지그가 비었고 빈 도어가 왔으면 → 지그에 세움
        if st.jig is None and head is not None and head.kind in ("bare", "door"):
            if self.pick_place(arm, head, np.array(jp), qz(jyaw), now, ("on_jig", k), slow=ARM_A_SLOW):
                self.queue_in[k].remove(head)
                st.jig, st.needs_install, st.fastened, st.action = head, head.kind == "bare", False, "to_jig"
                self.stats["to_jig"] += 1
                return
        # 3) 모듈이 왔으면 → 도어가 기다리면 바로 장착, 아니면 대기 테이블
        if head is not None and head.kind == "module":
            if st.jig is not None and st.needs_install and st.jig.state == "on_jig":
                if self._install(k, head, now):
                    self.queue_in[k].remove(head)
                    return
            elif st.staging is None and self._stage(k, head, now):
                return
        # 4) 대기 테이블의 모듈을 도어에 장착
        if st.jig is not None and st.needs_install and st.jig.state == "on_jig" \
                and st.staging is not None and st.staging.kind == "module" and st.staging.state == "staged":
            staged = st.staging
            if self._install(k, staged, now):
                st.staging = None
                return
        # 5) 체결: 모듈 달린 도어 (생산 모델이 이 대수의 조립을 시작했을 때만 — 나사가 떨어지면 시작하지 않는다)
        if st.jig is not None and st.jig.state == "on_jig" and not st.needs_install and not st.fastened \
                and self.prod.cells[k - 1].busy_until >= 0:
            keys = self._fastening_keys(arm, k)
            if keys:
                keys.append((keys[-1][0] + 1.6, HOME, 0.0))
                arm.play(now, keys)
                st.fasten_end = now + keys[-1][0]
            else:
                st.fasten_end = now
            st.fastened, st.reported, st.action = True, False, "fasten"
            self.stats["fastened"] += 1
            return
        st.action = "idle"
        self.go_home(arm, now)

    def _stage(self, k, item, now) -> bool:
        st, g = self.cell[k], self.geo[k]
        sx, sy, sz = g["staging"]
        if self.pick_place(self.arms[k]["a"], item, *flat_pose(item.kind, sx, sy, sz, math.pi / 2), now, ("staged", k),
                           slow=ARM_A_SLOW):
            self.queue_in[k].remove(item)
            st.staging, st.action = item, "to_staging"
            self.stats["to_staging"] += 1
            return True
        return False

    def _reject(self, k, module, now):
        """HOLD된 모듈을 컨베이어 옆 불량 상자로 밀어낸다 (팔 없이 이송, 12초 뒤 치움)."""
        if module in self.queue_in[k]:
            self.queue_in[k].remove(module)
        st = self.cell[k]
        if st.staging is module:
            st.staging = None
        rx, ry, rz = self.geo[k]["reject"]
        self.lerp(module, *flat_pose(module.kind, rx, ry, rz, math.pi / 2), now, now + 1.6, ("vanish", now + 14.0),
                  arc=0.25)
        self.stats["rejected"] = self.stats.get("rejected", 0) + 1

    def _drop_clear(self, k):
        g = self.geo[k]
        return all(abs(it.data.get("y", 99) - g["drop_y"]) > SLOT * 0.9 for it in self.queue_out[k])

    def _install(self, k, module, now) -> bool:
        g = self.geo[k]
        mp, myaw = g["module_mount"]
        if self.pick_place(self.arms[k]["a"], module, np.array(mp), qz(myaw), now, ("installed", k), slow=ARM_A_SLOW):
            self.cell[k].action = "install"
            self.stats["installed"] += 1
            return True
        return False

    def _fastening_keys(self, arm, k):
        """도어 앞면 네 곳을 차례로 누르고 손목을 돌려 체결."""
        st = self.cell[k]
        p, q = st.jig.pose()
        keys, t = [], 0.0
        for gx, gz in ((-0.25, 0.20), (0.30, 0.46)):
            pt = p + qmat(q) @ np.array([gx, 0.13, gz])          # 도어 로컬 앞면 위의 점
            qt = qmul(q, Q_GRASP)
            zt = qmat(qt)[:, 2]
            near = arm.ik(pt - zt * 0.12, qt)
            press = arm.ik(pt, qt, near) if near is not None else None
            if near is None or press is None:
                continue
            spun = press.copy()
            spun[5] += 2.5
            keys += [(t + 0.9, near, 0.0), (t + 1.4, press, 0.0), (t + 2.2, spun, 0.0), (t + 2.7, near, 0.0)]
            t += 2.7
        return keys

    # ---------------------------------------------------------------- 물체 한 개 진행
    def _step_item(self, it, now, dt):
        s, d = it.state, it.data
        if s == "lerp":
            u = smooth((now - d["t0"]) / max(d["t1"] - d["t0"], 1e-6))
            p = d["p0"] + (d["p1"] - d["p0"]) * u
            p[2] += d["arc"] * math.sin(math.pi * u)
            it.put(p, slerp(d["q0"], d["q1"], u))
            if now >= d["t1"]:
                self._enter(it, d["then"])
        elif s == "on_amr":
            it.put(*self.amr_pose(self.o.agents[d["agent"]], it.kind))
        elif s == "wait_grip":
            if d.get("agent") is not None:
                it.put(*self.amr_pose(self.o.agents[d["agent"]], it.kind))
            if now >= d["grab"]:
                tip, qt = d["arm"].tip_frame()
                p, q = it.pose()
                d["rel_p"] = qmat(qconj(qt)) @ (p - tip)       # 잡는 순간의 상대 자세 (그리퍼 좌표계)
                d["rel_q"] = qmul(qconj(qt), q)
                it.state = "gripped"
        elif s == "gripped":
            tip, qt = d["arm"].tip_frame()
            it.put(tip + qmat(qt) @ d["rel_p"], qmul(qt, d["rel_q"]))
            if now >= d["drop"]:
                it.put(*d["place"])
                self._enter(it, d["then"])
        elif s in ("belt_in", "belt_out"):
            k = d["k"]
            g = self.geo[k]
            q = self.queue_in[k] if s == "belt_in" else self.queue_out[k]
            i = q.index(it) if it in q else 0
            target = (g["work_y"] + i * SLOT) if s == "belt_in" else (g["out_y"] + i * SLOT)
            if d["y"] > target:
                d["y"] = max(target, d["y"] - BELT_SPEED * dt)
                it.put(*self.belt_pose(k, it.kind, d["y"]))
        elif s == "vanish_wait":
            if now >= d["at"]:
                self.release(it)

    def _enter(self, it, then):
        kind = then[0]
        if kind == "on_amr":
            it.state, it.data = "on_amr", {"agent": then[1]}
        elif kind in ("belt_in", "belt_out"):
            k = then[1]
            g = self.geo[k]
            y = g["head_y"] if kind == "belt_in" else g["drop_y"]
            it.put(*self.belt_pose(k, it.kind, y))
            it.state, it.data = kind, {"k": k, "y": y}
            (self.queue_in if kind == "belt_in" else self.queue_out)[k].append(it)
        elif kind == "on_jig":
            it.state, it.data = "on_jig", {}
        elif kind == "shelved":
            it.state, it.data = "shelved", {"at": self.o.now}
        elif kind == "staged":
            it.state, it.data = "staged", {}
        elif kind == "installed":          # 모듈이 도어에 붙음 → 모듈 달린 도어로 교체
            k = then[1]
            st = self.cell[k]
            st.car = it.car
            self.release(it)
            if st.jig is not None:
                p, q = st.jig.pose()
                self.release(st.jig)
                door = self.take("door", st.car)
                door.put(p, q)
                door.state = "on_jig"
                st.jig, st.needs_install = door, False
        elif kind == "vanish":
            it.state, it.data = "vanish_wait", {"at": then[1]}
