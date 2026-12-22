"""3라인 공장의 로봇팔 배치와 동작 계획 (Isaac 없이도 돌아서 도달 여부를 테스트할 수 있다).

모든 자세는 라인 기준 좌표의 4x4 행렬이다. 부품은 '표준 파지'로 잡는다: 공구 +Z가 부품 앞면(+Y)의 반대쪽,
공구 +Y가 위(+Z). 부품이 어디에 있든 같은 규칙으로 접근 자세가 나온다.
동작은 공정 시간표(Op)의 진행률 k(0~1)에 맞춘 관절 키프레임이다. 집기 완료 0.28, 놓기 완료 0.84.
"""
from __future__ import annotations

import math

import numpy as np

from ..line3 import NG_POCKET, PALLET_X, PALLET_Y, RACK_DX, RACK_DX_ST00, RACK_Y, SCREWS, ST_X
from .ur10e import fk, ik

TIP = {"vacuum": 0.16, "vacuum_s": 0.16, "nutrunner": 0.30}
DOOR_Z = 0.62                                   # 지그 받침 높이 (도어 원점)
TILT = math.radians(15.0)                       # 도어 윗부분을 로봇 반대쪽으로 눕힌 각도: 부품이 도어에 기대고, 미는 힘이 지그로 내려간다
DOOR_Y = 0.15                                   # 눕힌 도어의 무게중심이 차체 가운데 오도록 받침을 로봇 쪽으로 옮긴 거리
MODULE_AT = (0.04, 0.095, 0.33)                 # 도어 원점에서 본 모듈 중심
SPEAKER_AT = (-0.16, 0.107, 0.33)
GRASP = {"panel": (0.0, 0.087, 0.55), "module": (0.0, 0.030, 0.03), "speaker": (0.0, 0.018, 0.0),
         "trim": (0.04, 0.184, 0.46), "door": (0.04, 0.184, 0.46), "ngdoor": (0.0, 0.130, 0.55)}
# 랙 원점(바닥 중심)에서 본 맨 앞 부품 자리와 뒤로 물러나는 간격, 열(가로) 위치
RACK_ITEM = {"panel": (0.47, 0.415, 0.130, (0.0,)), "module": (0.47, 0.945, 0.170, (0.0,)),
             "speaker": (0.52, 0.850, 0.240, (-0.21, 0.0, 0.21)), "trim": (0.34, 0.415, 0.125, (0.0,))}
PALLET_ITEM = (0.65, 0.160, 0.190)              # 완성품 랙: 앞자리 y, z, 간격
NG_ITEM = (0.50, 0.430, 0.200)
NG_RACK_X = 21.95
FASTEN = {"ST10": [(0.04 - 0.29, 0.122, 0.47), (0.04 + 0.29, 0.122, 0.19), (0.04 + 0.29, 0.122, 0.47), (0.04 - 0.29, 0.122, 0.19)],
          "ST20": [(SPEAKER_AT[0] + 0.083 * math.cos(math.radians(a)), 0.124, SPEAKER_AT[2] + 0.083 * math.sin(math.radians(a)))
                   for a in (90, 210, 330)],
          "ST40": [(-0.20, 0.224, 0.33), (0.32, 0.224, 0.33)]}

# 로봇 밑동: 공정 중심 기준 (dx, y, 높이), 공구, 대기 방향(rad), 어깨·손목 자세 계열, 대기할 때 뻗는 거리와 높이
# 팔이 두 대인 공정은 한 팔이 일하는 동안 쉬는 팔과 15 cm 이상 떨어지도록 자리와 대기 자세를 정했다 (clearance.py로 확인)
ARMS = {
    ("ST00", "handler"): dict(dx=0.0, y=1.00, h=0.55, tool="vacuum", home=math.pi, cfg=(1, 1)),
    ("ST10", "handler"): dict(dx=-0.50, y=1.05, h=0.55, tool="vacuum", home=2.9, cfg=(1, 1), rest=(0.62, 1.50)),
    ("ST10", "driver"): dict(dx=0.75, y=0.94, h=0.55, tool="nutrunner", home=-1.3, cfg=(1, -1)),
    ("ST20", "handler"): dict(dx=-0.50, y=1.05, h=0.55, tool="vacuum_s", home=2.9, cfg=(1, 1), rest=(0.62, 1.50)),
    ("ST20", "driver"): dict(dx=0.75, y=0.94, h=0.55, tool="nutrunner", home=-1.3, cfg=(1, -1)),
    ("ST40", "handler"): dict(dx=-0.50, y=1.05, h=0.55, tool="vacuum", home=2.9, cfg=(1, 1), rest=(0.62, 1.50)),
    ("ST40", "driver"): dict(dx=0.75, y=0.94, h=0.55, tool="nutrunner", home=-1.3, cfg=(1, -1)),
    ("ST50", "handler"): dict(dx=0.66, y=0.96, h=0.55, tool="vacuum", home=math.pi / 2, cfg=(1, 1)),
    ("NG", "handler"): dict(dx=0.95, y=NG_POCKET[1], h=0.55, tool="vacuum", home=math.pi / 2, cfg=(1, 1)),
}


def pose(x, y, z, yaw=0.0) -> np.ndarray:
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0, x], [s, c, 0, y], [0, 0, 1, z], [0, 0, 0, 1.0]])


FACE = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float)       # 부품 좌표계에서 본 공구 자세


def flange_at(M, kind, tool) -> np.ndarray:
    """부품 자세 M을 표준 파지로 잡는 플랜지 자세."""
    G = np.eye(4)
    G[:3, :3] = FACE
    G[:3, 3] = np.array(GRASP[kind]) + np.array([0, TIP[tool], 0])
    return M @ G


def held(flange, kind, tool) -> np.ndarray:
    """플랜지에 붙어 있는 부품의 자세 (flange_at의 역)."""
    G = np.eye(4)
    G[:3, :3] = FACE
    G[:3, 3] = np.array(GRASP[kind]) + np.array([0, TIP[tool], 0])
    return flange @ np.linalg.inv(G)


def back(F, d) -> np.ndarray:
    """공구 축을 따라 d만큼 물러난 자세."""
    T = F.copy()
    T[:3, 3] -= T[:3, 2] * d
    return T


def tilted(angle) -> np.ndarray:
    """X축으로 angle만큼 눕히는 자세 (윗부분이 -Y로 간다)."""
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1.0]])


DOOR_ON_AGV = pose(0.0, DOOR_Y, DOOR_Z) @ tilted(TILT)      # 지그 AGV 기준 도어 자세


def door_on(x, y, yaw=0.0) -> np.ndarray:
    """(x, y)에 선 지그 AGV 위의 도어."""
    return pose(x, y, 0.0, yaw) @ DOOR_ON_AGV


def part_on_door(door, kind) -> np.ndarray:
    at = {"module": MODULE_AT, "speaker": SPEAKER_AT}.get(kind)
    return door if at is None else door @ pose(*at)


def rack_item_local(kind, j, taken=0) -> tuple[float, float, float]:
    """랙 기준 부품 자리 (앞이 +Y). j는 채울 때 매긴 번호, taken은 이미 나간 개수.
    앞에서 하나를 집으면 같은 열의 뒤 부품이 한 칸씩 밀려 나와서, 집는 자리가 늘 같다."""
    y0, z, pitch, cols = RACK_ITEM[kind]
    n = len(cols)
    return cols[j % n], y0 - pitch * ((j - taken) // n), z


def rack_pose(st, slot) -> np.ndarray:
    dx = (RACK_DX_ST00 if st == "ST00" else RACK_DX)[slot]
    return pose(ST_X[st] + dx, RACK_Y, 0.0, math.pi)


def pallet_pose(i) -> np.ndarray:
    return pose(PALLET_X, PALLET_Y[i], 0.0, math.pi / 2)


NG_RACK = pose(NG_RACK_X, NG_POCKET[1], 0.0, math.pi / 2)


class Arm:
    """로봇팔 한 대: 밑동, 공구, 지금 관절 각도, 키프레임."""

    def __init__(self, st, role):
        c = ARMS[st, role]
        x0 = ST_X["ST30"] if st == "NG" else ST_X[st]
        self.st, self.role, self.tool = st, role, c["tool"]
        self.cfg = c.get("cfg", (1, 1))         # 어깨·손목 자세 계열을 고정해 동작 중에 팔이 뒤집히지 않게 한다
        self.xyz = (x0 + c["dx"], c["y"], c["h"])
        self.base = pose(*self.xyz)
        self.home_dir = c["home"]
        self.rest = c.get("rest", (0.42 if role == "handler" else 0.32, 1.30))
        self.q = np.array([self.home_dir - math.pi, -1.9, 2.2, -0.3 - math.pi / 2 + 1.27, -math.pi / 2, 0.0])
        h = ik(self.home_flange(), self.base, self.q, self.cfg)
        self.home_q = self.q = h if h is not None else self.q
        self.keys: list = []
        self.op = None

    def radial(self, ang, r, z) -> np.ndarray:
        """밑동에서 ang 방향을 바라보는 플랜지 자세. r은 밑동 축에서 플랜지까지 거리."""
        c, s = math.cos(ang), math.sin(ang)
        T = np.eye(4)
        T[:3, 2], T[:3, 1], T[:3, 0] = (c, s, 0), (0, 0, 1), (-s, c, 0)
        T[:3, 3] = self.xyz[0] + c * r, self.xyz[1] + s * r, z
        return T

    def home_flange(self):
        return self.radial(self.home_dir, *self.rest)

    def solve(self, poses):
        """(진행률, 플랜지 자세, 정지 여부) 목록 → 관절 키프레임. 못 닿으면 None."""
        keys, seed = [], self.q
        for k, F, stop in poses:
            q = ik(F, self.base, seed, self.cfg)
            if q is None:
                return None
            keys.append((k, q, stop))
            seed = q
        return keys

    def _home_key(self, k, seed):
        """대기 자세로 돌아갈 때 관절이 한 바퀴 더 돌지 않게 가까운 각으로."""
        q = self.home_q
        return (k, seed + (q - seed + math.pi) % (2 * math.pi) - math.pi, True)

    def pick_place(self, M0, M1, kind, sweep) -> bool:
        """M0에 있는 부품을 M1로. sweep: 도는 각(부호 있는 rad)의 방향 +1/-1."""
        F0, F1 = flange_at(M0, kind, self.tool), flange_at(M1, kind, self.tool)
        a0, a1 = (math.atan2(F[1, 2], F[0, 2]) for F in (F0, F1))
        d = (a1 - a0) % (2 * math.pi)
        if sweep < 0:
            d -= 2 * math.pi
        zc = max(F0[2, 3], F1[2, 3]) + 0.06
        n = max(1, round(abs(d) / 1.1))
        vias = [(0.40 + 0.30 * (i + 0.5) / n, self.radial(a0 + d * (i + 0.5) / n, 0.46, zc), False) for i in range(n)]
        seq = [(0.13, back(F0, 0.24), False), (0.23, F0, True), (0.28, F0, True), (0.38, back(F0, 0.27), False), *vias,
               (0.72, back(F1, 0.24), False), (0.81, F1, True), (0.85, F1, True), (0.92, back(F1, 0.22), False)]
        keys = self.solve(seq)
        if keys is None:
            return False
        self.keys = [(0.0, self.q.copy(), True), *keys, self._home_key(1.0, keys[-1][1])]
        return True

    def _facing(self, D, p) -> np.ndarray:
        """도어 D 위의 점 p를 면에 수직으로 마주 보는 플랜지 자세 (도어가 누워 있으면 공구도 같이 기운다)."""
        G = np.eye(4)
        G[:3, :3] = FACE
        G[:3, 3] = np.array(p) + np.array([0, TIP[self.tool], 0])
        return D @ G

    def screw(self, D, p, last) -> bool:
        """도어 D 위의 점 p를 조인다."""
        F = self._facing(D, p)
        keys = self.solve([(0.30, back(F, 0.09), False), (0.42, F, True)])
        if keys is None:
            return False
        on = keys[-1][1]
        spun = on + np.array([0, 0, 0, 0, 0, 2 * math.pi])
        off = ik(back(F, 0.09), self.base, on, self.cfg)
        self.keys = [(0.0, self.q.copy(), True), *keys, (0.80, spun, True)]
        off = off + np.array([0, 0, 0, 0, 0, 2 * math.pi])
        self.keys += [(0.90, off, False), self._home_key(1.0, off)] if last else [(1.0, off, False)]
        return True

    def press(self, D, p) -> bool:
        """커넥터처럼 한 점을 눌렀다 떼고 돌아온다."""
        F = self._facing(D, p)
        keys = self.solve([(0.32, back(F, 0.10), False), (0.45, F, True), (0.65, F, True), (0.75, back(F, 0.12), False)])
        if keys is None:
            return False
        self.keys = [(0.0, self.q.copy(), True), *keys, self._home_key(1.0, keys[-1][1])]
        return True

    def at(self, k) -> np.ndarray:
        """진행률 k의 관절 각도. 멈추는 키에서는 속도 0, 나머지는 흐르듯 지나간다 (에르미트 보간)."""
        K = self.keys
        if not K:
            return self.q
        if k >= K[-1][0]:
            self.q = K[-1][1]
            return self.q
        for i in range(len(K) - 1):
            k0, q0, s0 = K[i]
            k1, q1, s1 = K[i + 1]
            if k0 <= k < k1:
                h = k1 - k0
                v0 = 0.0 if s0 or i == 0 else (q1 - K[i - 1][1]) / (k1 - K[i - 1][0])
                v1 = 0.0 if s1 or i + 2 >= len(K) else (K[i + 2][1] - q0) / (K[i + 2][0] - k0)
                t = (k - k0) / h
                t2, t3 = t * t, t * t * t
                self.q = (2 * t3 - 3 * t2 + 1) * q0 + (t3 - 2 * t2 + t) * h * v0 + (3 * t2 - 2 * t3) * q1 + (t3 - t2) * h * v1
                return self.q
        return self.q

    def links(self):
        return fk(self.q, self.base)


SWEEP = {("ST00", 0): 1, ("ST00", 1): 1, "ST10": 1, "ST20": 1, "ST40": 1, ("ST50", 0): -1, ("ST50", 1): -1, "NG": -1}


def plan(arm: Arm, op, agv_pose=None) -> bool:
    """공정 동작 하나(Op)를 팔 동작으로 바꾼다. 처음 볼 때 한 번 부른다."""
    st, d = arm.st, op.data
    if op.name == "pick":
        part, slot = d["part"], d["rack"]
        M0 = rack_pose(st, slot) @ pose(*rack_item_local(part, d.get("taken", 0), d.get("taken", 0)))
        M1 = part_on_door(door_on(ST_X[st], 0.0), part)
        return arm.pick_place(M0, M1, part, SWEEP.get((st, slot), SWEEP.get(st)))
    if op.name == "screw":
        return arm.screw(door_on(ST_X[st], 0.0), FASTEN[st][d["i"]], d["i"] == d["n"] - 1)
    if op.name == "connector":
        return arm.press(door_on(ST_X[st], 0.0), (SPEAKER_AT[0], 0.13, SPEAKER_AT[2] - 0.093))
    if op.name == "unload":
        y0, z, _ = PALLET_ITEM
        return arm.pick_place(door_on(ST_X[st], 0.0), pallet_pose(d["pallet"]) @ pose(0.0, y0, z), "door",
                              SWEEP[st, d["pallet"]])
    if op.name == "ng_unload":
        y0, z, _ = NG_ITEM
        return arm.pick_place(door_on(*NG_POCKET, -math.pi / 2), NG_RACK @ pose(0.0, y0, z), "ngdoor", SWEEP[st])
    return False


assert set(SCREWS) == set(FASTEN) and all(len(FASTEN[s]) == n for s, n in SCREWS.items())
