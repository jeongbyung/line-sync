"""자재 흐름 연출: 관제·생산 상태를 보고 부품/반제품/빈 상자를 실제 물체처럼 움직인다.

  창고 팔레트 ─(적재)→ AMR ─(운반)→ 셀 입구: 입구 로봇팔이 집어 컨베이어 머리에 놓음
  → 컨베이어를 따라 작업 위치 → 셀 가공 시작: 반제품 도어는 지그로, 조립 로봇이 도어 모듈을 도어에 장착
  → 가공 끝: 완성 도어가 컨베이어로 내려와 출구 끝으로 → 출구 도크 AMR에 적재 → 다음 셀 / 완성품 창고

물리 시뮬레이션이 아니라 '보여주기'용 운동학 연출이다. 생산 수량과 타이밍은 관제·생산 모델이 정하고,
이 모듈은 그 상태(AMR 단계, 인터록 단계, 셀 가공 여부)를 매 프레임 읽어 물체 위치를 맞춘다.
로봇팔은 Lula IK로 미리 구한 자세 사이를 보간하고, 잡은 물체는 FK로 구한 손끝 위치를 따라간다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..dispatcher import TaskState
from ..interlock import HS
from ..orchestrator import Phase

AMR_TOP = 0.23
TIP = 0.155                      # UR10e tool0 → 2F-85 손가락 끝
BELT_SPEED = 0.6                 # m/s
SLOT = 1.25                      # 컨베이어 위 물체 간격
DOWN = np.array([0.0, 1.0, 0.0, 0.0])                     # 그리퍼가 아래를 봄
TOWARD_NEG_X = np.array([math.cos(-math.pi / 4), 0.0, math.sin(-math.pi / 4), 0.0])   # 그리퍼가 -x(도어 면)를 봄
HOME = np.array([0.0, -1.4, 1.6, -1.8, -1.57, 0.0])


# ---------------------------------------------------------------- 회전 유틸 (w, x, y, z)
def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def qz(a):
    return np.array([math.cos(a / 2), 0.0, 0.0, math.sin(a / 2)])


def qx(a):
    return np.array([math.cos(a / 2), math.sin(a / 2), 0.0, 0.0])


def qrot(q, v):
    w, x, y, z = q
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return R @ np.asarray(v, dtype=float)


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


# 물체를 눕힐 때의 회전과 '중심' (원점 기준 로컬 좌표)
FLAT = qx(math.pi / 2)                   # 도어·모듈: 실내 면(+Y)이 위(+Z)로
CENTER = {"door": np.array([0.0, 0.05, 0.52]), "module": np.array([0.04, 0.02, 0.0]),
          "klt": np.array([0.0, 0.0, 0.0])}
HEIGHT = {"door": 0.11, "module": 0.06, "klt": 0.0}


def flat_pose(kind, x, y, z_surface, yaw):
    """표면 위에 눕혀 놓은 자세: (위치, 회전)."""
    if kind == "klt":
        return np.array([x, y, z_surface]), qz(yaw)
    q = qmul(qz(yaw), FLAT)
    c = qrot(q, CENTER[kind])
    return np.array([x - c[0], y - c[1], z_surface - c[2] + 0.002]), q


@dataclass
class Item:
    kind: str
    prim: object
    state: str = "hidden"
    data: dict = field(default_factory=dict)

    def put(self, pos, quat):
        self.prim.set_world_pose(position=np.asarray(pos, dtype=float), orientation=np.asarray(quat, dtype=float))

    def hide(self):
        self.state = "hidden"
        self.prim.set_world_pose(position=np.array([0.0, 0.0, -20.0]))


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
        self.keys: list[tuple[float, np.ndarray, float]] = []
        self.busy_until = -1.0
        self.cache: dict = {}

    def ik(self, tip, seed=None, orient=DOWN):
        key = (tuple(np.round(tip, 2)), tuple(np.round(orient, 3)))
        if key in self.cache:
            return self.cache[key]
        tool_z = qrot(orient, [0, 0, 1])                       # 손끝은 tool0에서 tool z 방향으로 TIP 앞
        q, ok = self.solver.compute_inverse_kinematics("tool0", np.asarray(tip) - tool_z * TIP, orient,
                                                       warm_start=seed if seed is not None else self.q)
        q = np.array(q)[:6] if ok else None
        self.cache[key] = q
        return q

    def tip(self):
        return self.tip_frame()[0]

    def tip_frame(self):
        p, R = self.solver.compute_forward_kinematics("tool0", self.q)
        R = np.asarray(R)
        return np.asarray(p) + R[:, 2] * TIP, R

    def play(self, now, keys):
        """keys: [(상대 시간, 관절 or None(유지), 그리퍼 0~1)]"""
        out, q = [], self.q.copy()
        for t, qq, g in keys:
            if qq is not None:
                q = qq
            out.append((now + t, q.copy(), g))
        self.keys = [(now, self.q.copy(), self.grip)] + out
        self.busy_until = out[-1][0]

    def update(self, now):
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
        q_all = self.q
        idx = self.idx
        if self.finger is not None:
            q_all = np.concatenate([self.q, [0.7 * self.grip]])
            idx = np.concatenate([self.idx, [self.finger]])
        # 순간이동만 하면 관절 드라이브가 예전 목표로 끌어당겨 팔이 허우적거린다 → 목표값도 같이 맞춘다
        from isaacsim.core.utils.types import ArticulationAction
        self.art.set_joint_positions(q_all, joint_indices=idx)
        self.art.apply_action(ArticulationAction(joint_positions=q_all, joint_indices=idx))

    def tracking_error(self) -> float:
        return float(np.max(np.abs(self.art.get_joint_positions()[self.idx] - self.q)))

    def free(self, now):
        return now >= self.busy_until


class FlowVisualizer:
    def __init__(self, world, orch, prod, scene, layout, door_dir: str, pool=(36, 36, 14)):
        from isaacsim.core.prims import SingleXFormPrim
        from isaacsim.core.utils.stage import add_reference_to_stage

        self.o, self.prod, self.L = orch, prod, layout
        self.geo = scene["cell_geo"]
        self._ref, self._xf = add_reference_to_stage, SingleXFormPrim
        self.door_dir = door_dir
        self.items: list[Item] = []
        self.free = {"module": [], "door": [], "klt": []}
        self.n = {"module": 0, "door": 0, "klt": 0}
        for kind, cnt in zip(("module", "door", "klt"), pool):
            for _ in range(cnt):
                self.free[kind].append(self._new(kind))
        self.by_task: dict[str, Item] = {}
        self.queue_in = {k: [] for k in self.geo}     # 컨베이어 머리 → 작업 위치
        self.queue_out = {k: [] for k in self.geo}    # 작업 위치 → 출구 끝
        self.mounted = {k: None for k in self.geo}    # 지그 도어에 장착된 모듈
        self.busy_prev = {c.k: (c.produced, -1.0) for c in prod.cells}
        self.hs_seen: set = set()
        self.arms = {}
        for k, arms_ in scene["cell_arms"].items():
            arm_in, arm_a = arms_[:2]
            g = self.geo[k]
            self.arms[k] = {"in": ArmScript(arm_in, *g["arm_in"]), "a": ArmScript(arm_a, *g["arm_a"])}
        # 지그 위 도어: 도어가 지그에 있을 때만 보인다 (완성 도어가 떠나면 숨김)
        from pxr import UsdGeom
        self.jig_door = {k: UsdGeom.Imageable(self._stage().GetPrimAtPath(g["jig_door_prim"])) for k, g in self.geo.items()}
        self.jig_has_door = {k: True for k in self.geo}
        self.stats = {"picked_by_arm": 0, "installed": 0, "to_out": 0, "shipped": 0, "fallback_in": 0, "fallback_a": 0,
                      "max_track_err": 0.0}
        self.fail_log: list = []

    # ---------------------------------------------------------------- 물체 풀
    def _new(self, kind):
        i = self.n[kind]
        self.n[kind] += 1
        path = f"/World/Items/{kind}{i:03d}"
        if kind == "module":
            self._ref(self.door_dir + "door_module.usd", path)
        elif kind == "klt":
            self._ref(self.o_assets_root() + "/Isaac/Props/KLT_Bin/small_KLT_visual.usd", path)
        else:   # 도어 = 내판 + 장착된 모듈 (원점: 도어 아래 가운데)
            from pxr import UsdGeom
            UsdGeom.Xform.Define(self._stage(), path)
            self._ref(self.door_dir + "door_inner.usd", path + "/inner")
            self._ref(self.door_dir + "door_module.usd", path + "/module")
            self._xf(path + "/module", translation=np.array([0.04, 0.095, 0.33]))
        it = Item(kind, self._xf(path, position=np.array([0.0, 0.0, -20.0])))
        return it

    def _stage(self):
        import omni.usd
        return omni.usd.get_context().get_stage()

    @staticmethod
    def o_assets_root():
        from isaacsim.storage.native import get_assets_root_path
        return get_assets_root_path()

    def take(self, kind) -> Item:
        it = self.free[kind].pop() if self.free[kind] else self._new(kind)
        it.state, it.data = "idle", {}
        self.items.append(it)
        return it

    def release(self, it: Item):
        it.hide()
        if it in self.items:
            self.items.remove(it)
        self.free[it.kind].append(it)

    # ---------------------------------------------------------------- 상태 전이 도우미
    def lerp(self, it, p1, q1, t0, t1, then, **data):
        p0, q0 = it.prim.get_world_pose()
        it.state = "lerp"
        it.data = {"p0": np.array(p0), "q0": np.array(q0), "p1": np.array(p1), "q1": np.array(q1),
                   "t0": t0, "t1": t1, "then": then, "arc": data.pop("arc", 0.25), **data}

    def amr_pose(self, agent, kind):
        x, y = agent.robot.position()
        return flat_pose(kind, x, y, AMR_TOP, agent.robot.heading())

    def belt_pose(self, k, kind, y):
        g = self.geo[k]
        return flat_pose(kind, g["conv_x"], y, g["belt_z"], math.pi / 2)

    # ---------------------------------------------------------------- 매 프레임
    def update(self, now, dt):
        self._watch_agents(now)
        self._watch_cells(now)
        for k, arms in self.arms.items():
            for a in arms.values():
                a.update(now)
                if a.keys:
                    self.stats["max_track_err"] = max(self.stats["max_track_err"], round(a.tracking_error(), 3))
        for it in list(self.items):
            self._step_item(it, now, dt)

    def _watch_agents(self, now):
        for a in self.o.agents.values():
            t = a.task
            if t is None:
                continue
            it = self.by_task.get(t.id)
            node = self.L.nodes[a.robot.node]
            # 적재 시작
            if a.phase == Phase.LOADING and it is None:
                kind = {"supply": "module", "semi": "door", "finished": "door", "return": "klt"}[t.kind]
                src = self._pickup_source(t, kind, now)
                it = src if src is not None else self.take(kind)
                if src is None:      # 창고 팔레트 위에서 나타나 AMR로 올라감
                    px, py = node.x - 1.6, node.y + 0.9
                    p, q = flat_pose(kind, px, py, 0.66, 0.0)
                    it.put(p, q)
                p1, q1 = self.amr_pose(a, kind)
                self.lerp(it, p1, q1, now, max(a.until, now + 0.5), ("on_amr", a.id))
                self.by_task[t.id] = it
            # 일반 도크 하역 (창고 회수·완성품)
            elif a.phase == Phase.UNLOADING and it is not None and it.state == "on_amr":
                if node.kind == "fg":
                    stack = self.stats["shipped"] % 4
                    p, q = flat_pose(it.kind, node.x + (stack % 2 - 0.5) * 0.4, node.y - 1.6, 0.21 + 0.12 * (stack // 2),
                                     0.0)
                    self.stats["shipped"] += 1
                else:
                    p, q = flat_pose(it.kind, node.x - 1.6, node.y + 0.9, 0.66, 0.0)
                self.lerp(it, p, q, now, max(a.until, now + 0.5), ("vanish", now + 25.0))
                del self.by_task[t.id]
            # 셀 입구 인계: 인터록 이송(BUSY_ON) 시작 시 입구 팔이 집어 간다
            elif a.phase == Phase.DOCKED and a.handshake and a.handshake.state == HS.BUSY_ON and it is not None \
                    and (t.id, a.handshake.attempts) not in self.hs_seen:
                self.hs_seen.add((t.id, a.handshake.attempts))
                k = next((kk for kk, g in self.geo.items() if g["in_dock"] == t.dropoff), None)
                if k is not None:
                    self._arm_in_transfer(k, it, a, now, a.handshake.station.transfer_sec)
                    del self.by_task[t.id]

    def _pickup_source(self, t, kind, now):
        """셀 출구에서 집는 경우: 컨베이어 출구 끝에 기다리는 제품을 넘겨준다."""
        k = next((kk for kk, g in self.geo.items() if g["out_dock"] == t.pickup), None)
        if k is None:
            return None
        if kind == "door" and self.queue_out[k]:
            it = self.queue_out[k].pop(0)
            return it
        it = self.take(kind)
        g = self.geo[k]
        p, q = self.belt_pose(k, kind, g["out_y"]) if kind == "door" else flat_pose(kind, g["conv_x"] + 0.9, g["out_y"],
                                                                                     0.0, 0.0)
        it.put(p, q)
        return it

    def _arm_in_transfer(self, k, it, agent, now, T):
        g, arm = self.geo[k], self.arms[k]["in"]
        x, y = agent.robot.position()
        hgt = HEIGHT[it.kind] + 0.02
        above_amr = arm.ik(np.array([x, y, AMR_TOP + hgt + 0.25]))
        at_amr = arm.ik(np.array([x, y, AMR_TOP + hgt]), above_amr)
        above_head = arm.ik(np.array([g["conv_x"], g["head_y"], g["belt_z"] + hgt + 0.25]))
        at_head = arm.ik(np.array([g["conv_x"], g["head_y"], g["belt_z"] + hgt]), above_head)
        if any(v is None for v in (above_amr, at_amr, above_head, at_head)):      # 못 닿으면 물체만 옮긴다
            self.stats["fallback_in"] += 1
            p, q = self.belt_pose(k, it.kind, g["head_y"])
            self.lerp(it, p, q, now, now + T * 0.8, ("conveyor_in", k), arc=0.6)
            return
        s = T / 12.0
        arm.play(now, [(2.0 * s, above_amr, 0.0), (3.0 * s, at_amr, 0.0), (3.6 * s, None, 1.0),
                       (4.6 * s, above_amr, 1.0), (7.6 * s, above_head, 1.0), (8.6 * s, at_head, 1.0),
                       (9.2 * s, None, 0.0), (10.0 * s, above_head, 0.0), (11.8 * s, HOME, 0.0)])
        it.state = "wait_grip"
        it.data = {"arm": arm, "grab": now + 3.6 * s, "drop": now + 9.2 * s, "agent": agent,
                   "then": ("conveyor_in", k)}
        self.stats["picked_by_arm"] += 1

    def _watch_cells(self, now):
        """생산 모델은 가공이 끝난 같은 tick에 다음 가공을 시작할 수 있어 '가공→대기' 변화가 안 보일 때가 있다.
        그래서 생산 개수(끝)와 가공 종료 시각(시작)의 변화로 감지한다."""
        for c in self.prod.cells:
            k = c.k
            made_prev, until_prev = self.busy_prev[k]
            if c.produced > made_prev:
                self._finish_process(k, now)
            if c.busy_until >= 0 and c.busy_until != until_prev:
                self._start_process(k, now, c.busy_until)
            self.busy_prev[k] = (c.produced, c.busy_until)

    def set_jig_door(self, k, on: bool):
        if self.jig_has_door[k] != on:
            (self.jig_door[k].MakeVisible if on else self.jig_door[k].MakeInvisible)()
            self.jig_has_door[k] = on

    def _start_process(self, k, now, until):
        g = self.geo[k]
        q_in = self.queue_in[k]
        door = next((it for it in q_in if it.kind == "door"), None)
        module = next((it for it in q_in if it.kind == "module"), None)
        if door is not None:                       # 반제품 도어 → 지그에 세워짐 (도착하면 지그 도어로 바뀜)
            q_in.remove(door)
            p, q = g["jig_door"]
            self.lerp(door, np.array(p), qz(q), now, now + 3.0, ("on_jig", k), arc=0.5)
        else:                                      # 1번 셀(또는 연출 보충): 새 도어 내판이 지그에 놓여 있음
            self.set_jig_door(k, True)
        if module is None:                         # 연출이 생산 모델보다 늦을 때 보충
            module = self.take("module")
            module.put(*self.belt_pose(k, "module", g["work_y"]))
        else:
            q_in.remove(module)
        arm = self.arms[k]["a"]
        mp, myaw = g["module_mount"]
        above_work = arm.ik(np.array([g["conv_x"], g["work_y"], g["belt_z"] + 0.33]))
        at_work = arm.ik(np.array([g["conv_x"], g["work_y"], g["belt_z"] + 0.08]), above_work)
        # 장착: 그리퍼를 눕혀 도어 면(-x)을 정면으로 보고 밀어 넣는다
        near_door = arm.ik(np.array([mp[0] + 0.30, mp[1], mp[2]]), orient=TOWARD_NEG_X)
        at_door = arm.ik(np.array([mp[0] + 0.07, mp[1], mp[2]]), near_door, orient=TOWARD_NEG_X)
        mount_q = qz(myaw)
        if any(v is None for v in (above_work, at_work, near_door, at_door)):
            self.stats["fallback_a"] += 1
            self.fail_log.append({k_: (v is not None) for k_, v in (("above_work", above_work), ("at_work", at_work),
                                                                    ("near_door", near_door), ("at_door", at_door))})
            self.lerp(module, np.array(mp), mount_q, now, now + 6.0, ("mounted", k), arc=0.4)
        else:
            keys = [(2.0, above_work, 0.0), (3.0, at_work, 0.0), (3.6, None, 1.0), (4.6, above_work, 1.0),
                    (7.0, near_door, 1.0), (8.2, at_door, 1.0), (8.8, None, 0.0), (9.6, near_door, 0.0)]
            keys += self._fastening_keys(arm, mp, near_door, t0=9.6, t_end=max(10.0, until - now - 2.5))
            keys.append((keys[-1][0] + 2.0, HOME, 0.0))
            arm.play(now, keys)
            module.state = "wait_grip"
            module.data = {"arm": arm, "grab": now + 3.6, "drop": now + 8.8, "agent": None, "mount": (mp, mount_q),
                           "then": ("mounted", k)}
        self.stats["installed"] += 1

    def _fastening_keys(self, arm, mp, near_door, t0, t_end):
        """모듈 네 귀퉁이 클립을 차례로 눌러 체결 (손목을 돌려 나사 조이는 동작)."""
        keys, t = [], t0
        pts = [(-0.25, 0.13), (0.25, 0.13), (0.25, -0.13), (-0.25, -0.13)]
        i = 0
        while t + 2.6 <= t_end:
            dy, dz = pts[i % len(pts)]
            i += 1
            near = arm.ik(np.array([mp[0] + 0.16, mp[1] + dy, mp[2] + dz]), near_door, orient=TOWARD_NEG_X)
            press = arm.ik(np.array([mp[0] + 0.065, mp[1] + dy, mp[2] + dz]), near, orient=TOWARD_NEG_X) \
                if near is not None else None
            if near is None or press is None:
                if i > 8:
                    break
                continue
            spun = press.copy()
            spun[5] += 2.5
            keys += [(t + 0.8, near, 0.0), (t + 1.3, press, 0.0), (t + 2.1, spun, 0.0), (t + 2.6, near, 0.0)]
            t += 2.6
        return keys

    def _finish_process(self, k, now):
        g = self.geo[k]
        self.set_jig_door(k, False)                # 완성 도어가 지그를 떠난다
        m = self.mounted[k]
        if m is not None:
            self.release(m)
            self.mounted[k] = None
        door = self.take("door")
        p, yaw = g["jig_door"]
        door.put(np.array(p), qz(yaw))
        bp, bq = self.belt_pose(k, "door", g["work_y"])
        self.lerp(door, bp, bq, now, now + 3.0, ("conveyor_out", k), arc=0.5)
        self.stats["to_out"] += 1

    # ---------------------------------------------------------------- 물체 한 개 진행
    def _step_item(self, it, now, dt):
        s = it.state
        d = it.data
        if s == "lerp":
            u = smooth((now - d["t0"]) / max(d["t1"] - d["t0"], 1e-6))
            p = d["p0"] + (d["p1"] - d["p0"]) * u
            p[2] += d["arc"] * math.sin(math.pi * u)
            it.put(p, slerp(d["q0"], d["q1"], u))
            if now >= d["t1"]:
                self._enter(it, d["then"], now)
        elif s == "on_amr":
            a = self.o.agents[d["agent"]]
            it.put(*self.amr_pose(a, it.kind))
        elif s == "wait_grip":
            if d.get("agent") is not None:
                it.put(*self.amr_pose(d["agent"], it.kind))
            if now >= d["grab"]:
                it.state = "gripped"
                _, q = it.prim.get_world_pose()
                d["q_start"] = np.array(q)
        elif s == "gripped":
            arm = d["arm"]
            tip, R = arm.tip_frame()
            if "mount" in d:     # 도어에 세워 붙이도록 잡은 동안 회전
                u = smooth((now - d["grab"]) / max(d["drop"] - d["grab"], 1e-6))
                q = slerp(d["q_start"], d["mount"][1], u)
            else:
                q = d["q_start"]
            # 물체 중심을 그리퍼 방향(tool z)으로 두께 절반만큼 앞에 매단다
            center = tip + R[:, 2] * (HEIGHT[it.kind] / 2 + 0.01)
            it.put(center - qrot(q, CENTER[it.kind]), q)
            if now >= d["drop"]:
                if "mount" in d:
                    it.put(np.array(d["mount"][0]), d["mount"][1])
                self._enter(it, d["then"], now)
        elif s in ("belt_in", "belt_out"):
            k = d["k"]
            g = self.geo[k]
            q = self.queue_in[k] if s == "belt_in" else self.queue_out[k]
            i = q.index(it) if it in q else 0
            target = (g["work_y"] + i * SLOT) if s == "belt_in" else (g["out_y"] + i * SLOT)
            y = d["y"]
            if y > target:
                y = max(target, y - BELT_SPEED * dt)
            d["y"] = y
            it.put(*self.belt_pose(k, it.kind, y))
        elif s == "vanish_wait":
            if now >= d["at"]:
                self.release(it)

    def _enter(self, it, then, now):
        kind = then[0]
        if kind == "on_amr":
            it.state, it.data = "on_amr", {"agent": then[1]}
        elif kind == "conveyor_in":
            k = then[1]
            it.state, it.data = "belt_in", {"k": k, "y": self.geo[k]["head_y"]}
            self.queue_in[k].append(it)
        elif kind == "conveyor_out":
            k = then[1]
            it.state, it.data = "belt_out", {"k": k, "y": self.geo[k]["work_y"]}
            self.queue_out[k].append(it)
        elif kind == "mounted":
            it.state, it.data = "mounted", {}
            old = self.mounted[then[1]]
            if old is not None and old is not it:
                self.release(old)
            self.mounted[then[1]] = it
        elif kind == "vanish":
            it.state, it.data = "vanish_wait", {"at": then[1]}
        elif kind == "on_jig":                     # 반제품 도어가 지그에 안착 → 지그 도어로 교체
            self.set_jig_door(then[1], True)
            self.release(it)
