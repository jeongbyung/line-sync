"""3라인 지그 AGV 도어 조립 공장 (물리 엔진 없이 도는 관제·생산 모델).

라인마다 물류 경로가 셋으로 나뉘어 서로 만나지 않는다.
  - 지그 AGV 8대: 도어를 지그에 고정한 채 ST00 → ST50을 한 방향으로 돌고, 빈 몸으로 복귀 통로를 돌아온다.
  - 공급 AMR 3대: 빈 랙을 자재 슈퍼마켓에서 채운 랙과 교환해 같은 자리에 놓는다(공정마다 랙 2개).
  - 지게차 1대: 완성 도어 8짝이 찬 랙을 완성품 창고로 옮기고 빈 랙을 가져다 놓는다.

공정
  ST00 패널 투입 → ST10 모듈 + 나사 4 → ST20 스피커 + 나사 3 + 커넥터 → ST30 검사
  → (정상) ST40 트림 + 나사 2 → ST50 완성품 랙 적재
  → (불량) 재작업 포켓으로 빠져 불량 적치대에 도어를 내려놓고, 빈 AGV는 복귀 통로로 합류

순서 공급(JIS): 모듈 랙을 슈퍼마켓에서 채울 때 만들 차량이 정해지고(웹 주문이 먼저), 그 순서대로 패널이 투입된다.
트림 랙은 이미 정해진 차량 순서대로 채운다. 검사에서 빠진 차량의 트림은 랙에서 건너뛴다.

검사(ST30)는 카메라 영상을 분석하지 않는다. 웹 차량은 웹의 체결 판정(실측 파형 + 학습 모델)과 품번 확인 결과를,
시뮬레이션 자체 차량(S001…)은 정해 둔 간격으로 넣은 불량 데이터를 그대로 판정으로 쓴다.

좌표(라인 기준, 미터): x는 진행 방향, 공정 통로 y=0, 복귀 통로 y=-4.6, 공급 통로 y=4.4, 슈퍼마켓 쪽 통로 y=6.9.
라인 L의 월드 y = 라인 y + PITCH·(L-1).
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field

from .events import EventBus
from .production import Unit

PITCH = 15.2
STEP = 6.5
ST = ("ST00", "ST10", "ST20", "ST30", "ST40", "ST50")
ST_NAME = {"ST00": "패널 투입", "ST10": "모듈 · 나사 4", "ST20": "스피커 · 나사 3", "ST30": "검사",
           "ST40": "트림 · 나사 2", "ST50": "완성품 적재"}
ST_X = {s: STEP * i for i, s in enumerate(ST)}
Y_PROC, Y_RET, Y_SUP, Y_MKT = 0.0, -4.6, 4.4, 6.9
X_WEST = -4.4
RACK_Y = 2.42                       # 공정 랙 중심
RACK_DX = (-1.02, 0.30)             # 공정 중심 기준 랙 두 개의 x (취급 로봇이 둘 다 닿는 자리)
RACK_DX_ST00 = (-0.66, 0.66)
NG_POCKET = (ST_X["ST30"], -2.3)
PALLET_X, PALLET_Y = 34.80, (0.30, 1.70)       # 완성품 랙 두 자리 (중심)
FG_SLOTS = [(46.0, y) for y in (-2.6, -0.9, 0.8, 2.5)]
EMPTY_SLOT = (46.0, 5.2)
FORK_HOME = (41.0, 5.2)
FORK_R = 1.6                        # 포크를 끝까지 넣었을 때 지게차 중심과 랙 중심 거리
FENCE_X = 33.75                     # 조립 구역과 지게차 구역의 경계

RACK_KINDS = {"ST00": "panel", "ST10": "module", "ST20": "speaker", "ST30": "screw", "ST40": "trim"}
RACK_CAP = {"panel": 8, "module": 6, "speaker": 12, "trim": 6, "screw": 4}
SCREWS_PER_BIN = 45                 # 나사 통 하나. 랙 하나(4통) = 180개 = 도어 20짝
SCREWS = {"ST10": 4, "ST20": 3, "ST40": 2}
KIND_KO = {"panel": "도어 패널", "module": "도어 모듈", "speaker": "스피커", "trim": "도어 트림", "screw": "나사"}
MARKET_X = {"panel": 3.0, "module": 8.5, "speaker": 14.0, "screw": 19.5, "trim": 25.0}
PALLET_CAP, NG_CAP = 8, 6
# 랙 교환: 슈퍼마켓에서 부품마다 칸이 둘 있다. AMR은 먼저 지나는 반납 칸에 빈 랙을 놓고, 다음 출고 칸에서 채운 랙을 든다.
# 반납 칸의 랙은 그 자리에서 채운 뒤 출고 칸으로 밀어 놓는다. 부품마다 여분 랙이 하나씩 있다
BAY_DX, BAY_Y = (0.75, -0.75), 8.35
BAY_SHIFT = 3.0                     # 채운 랙을 출고 칸으로 미는 시간(초)
# 차량 순서대로 담는 부품. 모듈은 미리 못 채우고 AMR이 빈 랙을 가지러 갈 때 주문을 받아 채운다(미리 채우면 급한 주문을 못 끼운다).
# 트림은 모듈이 정해지면 순서가 나오므로, 한 랙 분이 모이는 대로 미리 채운다
SEQ_KINDS = ("module", "trim")


@dataclass
class Params:
    pick_place: float = 11.0        # 부품 하나를 랙에서 집어 도어에 붙이기까지
    screw: float = 3.0              # 나사 하나
    connector: float = 2.5
    inspect: float = 7.0
    clamp: float = 1.2              # 지그 클램프 열고 닫기
    market_load: float = 5.0        # 슈퍼마켓에서 랙 채우기
    lift: float = 1.3               # AMR이 랙 들기·내리기
    agv_v: float = 0.9
    amr_v: float = 1.8
    fork_v: float = 1.3
    accel: float = 0.7              # AGV·지게차
    amr_accel: float = 1.1
    amr_turn: float = 1.9
    turn: float = 1.3               # rad/s
    agv_gap: float = 2.75           # AGV 중심 사이 최소 거리 (통로를 따라)
    amr_gap: float = 3.2
    verdict_wait: float = 20.0      # 웹 판정을 기다리는 최대 시간(시뮬 초). 넘으면 '판정 없음'으로 불량 적치대에 뺀다
    ng_every: int = 9               # 자체 차량 n대마다 한 대에 불량 데이터를 넣는다 (0이면 안 넣음)
    # 아래는 KPI 실험용 변동 (기본은 끔: 시연은 늘 같게 돈다)
    op_spread: float = 0.0          # 공정 작업 시간의 표준편차 비율
    load_delay: object = None       # 랙 채울 때 더할 지연(초)을 뽑는 함수 (난수 생성기) -> float
    amr_mtbf: float = 0.0           # 공급 AMR 평균 고장 간격(초). 0이면 저절로 고장 나지 않는다
    amr_mttr: float = 300.0         # 관제가 조치하지 않을 때, 현장에서 알아채고 복구하기까지 (초)
    hard_ratio: float = 0.3         # 고장 가운데 원격 재시도로 안 풀리는 것의 비율
    react: float | None = None      # 사람 대신 이 시간(초) 뒤에 조치하는 관제 (KPI 실험용). None이면 명령을 기다린다
    retry_sec: float = 5.0          # 원격 재시도에 걸리는 시간
    call_sec: float = 45.0          # 작업자가 도착하는 시간
    fix_sec: float = 15.0           # 경로를 벗어난 AMR을 작업자가 그 자리에서 바로잡는 시간
    manual_v: float = 1.0           # 작업자가 수동으로 모는 속도 (m/s)
    slow_v: float = 0.3             # 작업자가 통로에 나와 있을 때 가까운 AMR의 속도 (m/s)
    slow_r: float = 6.0             # 이 거리(m) 안에 작업자가 있으면 감속한다
    spare: bool = True              # 라인마다 예비 AMR 한 대를 서쪽 정비 구역에 세워 둔다
    n_agv: int = 8
    n_amr: int = 3
    swap: bool = True               # 빈 랙을 채운 랙과 교환한다. False면 AMR이 랙을 채우는 동안 옆에서 기다린다 (예전 방식)


# ====================================================================================== 경로와 이동
def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class Ring:
    """한 방향으로 도는 닫힌 꺾은선. 위치는 둘레 거리 s로 나타낸다."""

    def __init__(self, pts):
        self.pts = pts
        self.cum = [0.0]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            self.cum.append(self.cum[-1] + math.dist(a, b))
        self.L = self.cum[-1]

    def seg(self, s: float) -> int:
        s %= self.L
        for i in range(len(self.pts)):
            if s < self.cum[i + 1] - 1e-9:
                return i
        return len(self.pts) - 1

    def xy(self, s: float):
        s %= self.L
        i = self.seg(s)
        a, b = self.pts[i], self.pts[(i + 1) % len(self.pts)]
        t = (s - self.cum[i]) / (self.cum[i + 1] - self.cum[i])
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    def yaw(self, s: float) -> float:
        i = self.seg(s)
        a, b = self.pts[i], self.pts[(i + 1) % len(self.pts)]
        return math.atan2(b[1] - a[1], b[0] - a[0])

    def ahead(self, s0: float, s1: float) -> float:
        """s0에서 앞으로 s1까지 거리."""
        return (s1 - s0) % self.L

    def to_corner(self, s: float) -> float:
        i = self.seg(s)
        return self.cum[i + 1] - s % self.L

    def at(self, x: float, y: float) -> float:
        """통로 위의 점 (x, y)의 s."""
        for i, a in enumerate(self.pts):
            b = self.pts[(i + 1) % len(self.pts)]
            L = math.dist(a, b)
            t = ((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / L
            d = abs((x - a[0]) * (b[1] - a[1]) - (y - a[1]) * (b[0] - a[0])) / L
            if d < 1e-6 and -1e-6 <= t < L - 1e-6:
                return self.cum[i] + max(t, 0.0)
        raise ValueError((x, y))


class Vehicle:
    """제자리 회전 + 직진만 하는 차량. 통로 위에서는 앞차와 간격을 지키고, 통로 밖 동작은 script로 한다."""

    def __init__(self, vid: str, kind: str, line: int, vmax: float, p: Params):
        self.id, self.kind, self.line, self.vmax, self.p = vid, kind, line, vmax, p
        self.accel, self.w = (p.amr_accel, p.amr_turn) if kind == "amr" else (p.accel, p.turn)
        self.x = self.y = self.yaw = self.v = 0.0
        self.ring: Ring | None = None
        self.s = 0.0                    # 통로 위 위치 (통로 밖에 있어도 진출한 자리를 차지한다)
        self.stop_s: float | None = None
        self.script: deque = deque()
        self.moving = False

    def place(self, ring: Ring, s: float) -> None:
        self.ring, self.s = ring, s % ring.L
        self.x, self.y = ring.xy(s)
        self.yaw = ring.yaw(s)

    # ---- 통로 밖 동작: ("turn", yaw) ("drive", 부호 있는 거리) ("wait", 초) ("call", 함수)
    def do(self, *steps) -> None:
        self.script.extend(list(s) for s in steps)

    def _ramp(self, left: float, dt: float) -> float:
        """남은 거리 left에서 멈출 수 있는 속도로 가감속한다. 속도 제한이 갑자기 낮아져도 서서히 줄인다."""
        a = self.accel
        target = min(max(self.vmax, self.v - a * dt), math.sqrt(max(0.0, 2 * a * left)))
        self.v = min(target, self.v + a * dt)
        return min(left, self.v * dt)

    def _turn(self, yaw: float, dt: float) -> bool:
        d = wrap(yaw - self.yaw)
        step = self.w * dt
        if abs(d) <= step:
            self.yaw = wrap(yaw)
            return True
        self.yaw = wrap(self.yaw + math.copysign(step, d))
        return False

    def run_script(self, dt: float) -> bool:
        """한 동작을 진행한다. 할 동작이 있었으면 True."""
        while self.script and self.script[0][0] == "call":
            self.script.popleft()[1]()
        if not self.script:
            return False
        st = self.script[0]
        if st[0] == "turn":
            if self._turn(st[1], dt):
                self.script.popleft()
        elif st[0] == "wait":
            st[1] -= dt
            if st[1] <= 0:
                self.script.popleft()
        elif st[0] == "drive":
            left = abs(st[1])
            d = self._ramp(left, dt)
            sg = math.copysign(1.0, st[1])
            self.x += math.cos(self.yaw) * d * sg
            self.y += math.sin(self.yaw) * d * sg
            self.moving = d > 1e-6
            st[1] = sg * (left - d)
            if left - d < 1e-4:
                self.v = 0.0
                self.script.popleft()
        else:
            raise ValueError(st[0])
        return True

    def follow(self, dt: float, room: float) -> bool:
        """통로를 따라 최대 room까지 간다. stop_s에 도착하면 True."""
        r = self.ring
        if self.stop_s is not None and min(r.ahead(self.s, self.stop_s), r.ahead(self.stop_s, self.s)) < 1e-3:
            self.v = 0.0                                 # 도착 (모서리에 있는 공정이면 돌기 전에 선다)
            return True
        want = r.yaw(self.s)
        if abs(wrap(want - self.yaw)) > 1e-3:           # 모서리: 멈춰서 돌고 간다
            self.v = 0.0
            self._turn(want, dt)
            return False
        left = room
        corner = r.to_corner(self.s)
        left = min(left, corner)
        if self.stop_s is not None:
            left = min(left, r.ahead(self.s, self.stop_s))
        if left <= 1e-6:
            self.v = 0.0
            return False
        d = self._ramp(left, dt)
        self.moving = d > 1e-6
        self.s = (self.s + d) % r.L
        if abs(corner - d) < 1e-6:                       # 모서리 바로 위에서 다음 구간으로 넘어간다
            self.s = r.cum[(r.seg(self.s - 1e-6) + 1)] % r.L
        self.x, self.y = r.xy(self.s)
        return False


# ====================================================================================== 생산 요소
@dataclass
class Rack:
    """공정 옆 랙. slots는 앞(로봇이 집는 쪽)부터의 부품. at은 랙이 놓인 곳(None이면 AMR 위)."""
    kind: str
    st: str
    slot: int
    items: list = field(default_factory=list)       # 부품마다 dict(car=, unit=)
    screws: int = 0
    present: bool = True            # 공정 자리에 놓여 있는가
    claimed: str | None = None      # 가지러 오는(또는 들고 있는) AMR
    fill_t: float | None = None     # 채우기 시작한 시각
    fill_end: float = 0.0

    @property
    def level(self) -> int:
        return math.ceil(self.screws / SCREWS_PER_BIN) if self.kind == "screw" else len(self.items)

    @property
    def empty(self) -> bool:
        return self.level == 0


# 공급 AMR 고장. 등급 이름과 뜻은 AGV 통신 표준 VDA 5050의 errorLevel을 따른다
#   CRITICAL: 지금 작업은 못 이어 가지만 원격 조치로 풀 수 있다 · FATAL: 사람이 가야 한다
FAULTS = {"path": ("주행 경로 이탈", "CRITICAL"), "drive": ("구동부 이상", "FATAL")}
SERVICE = {"E": (29.4, 0.0), "W": (-3.0, math.pi)}      # 정비 구역으로 빠지는 통로 x와 방향 (공급 통로 양 끝)
SERVICE_Y, SERVICE_IN = 5.65, 2.0
# 구동부가 나간 AMR은 동쪽 칸으로 빼서 AS를 기다리게 하고, 서쪽 칸에 세워 둔 예비 AMR이 대신 들어온다.
# 그 자리에서 고칠 수 없는 고장이라 그날은 돌아오지 않는다. 라인마다 한 번까지만 다룬다 (예비차가 또 고장 나는 경우는 다루지 않음)
OUT_BAY, SPARE_BAY = "E", "W"
WORKER_HOME, WORKER_V = (31.4, 8.2), 1.4        # 작업자 대기 자리와 걷는 속도 (m/s)
CROSS_X, CROSS_Y = (28.4, 28.0, 27.5, 27.0), 8.2     # 작업자가 슈퍼마켓 쪽 AMR 통로를 건너는 자리들과 건너기 전에 서는 y
AISLE = (-1.6, 28.0)                            # 두 AMR 통로 사이 작업자 길의 x 범위 (y는 SERVICE_Y)


@dataclass
class Fault:
    """down → (retry → down …) → called → 경로 이탈: onsite → done · 구동부: manual → swap → done. 재시도로 풀리면 바로 done."""
    id: int
    robot: str
    line: int
    code: str
    t0: float
    phase: str                      # 고장 났을 때 하던 일
    loaded: bool                    # 랙을 들고 있었는가
    state: str = "down"
    since: float = 0.0              # 지금 상태가 된 시각
    tries: int = 0
    first_action: float | None = None        # 첫 조치까지 걸린 시간
    stop_sec: float | None = None   # 고장 난 자리에 서 있던 시간 (수동 운전을 시작하면 끝)
    max_blocked: int = 0            # 뒤에 가장 많이 막혔을 때의 AMR 수
    resolution: str = ""

    @property
    def name(self) -> str:
        return FAULTS[self.code][0]

    @property
    def level(self) -> str:
        return FAULTS[self.code][1]


@dataclass
class Bay:
    """슈퍼마켓의 부품별 교환 칸."""
    kind: str
    back: Rack | None = None        # 반납 칸 (여기서 채운다)
    out: Rack | None = None         # 출고 칸 (다 채운 랙)
    calls: list = field(default_factory=list)      # AMR이 가지러 온 시각. 모듈은 채우기 시작할 때, 트림은 들고 갈 때 지운다
    shift_t: float | None = None    # 출고 칸으로 밀기 시작한 시각


@dataclass
class Op:
    """공정에서 일어나는 동작 하나. 화면(로봇팔)은 이 시간표를 그대로 따라 움직인다."""
    name: str                       # clamp | pick | screw | connector | inspect | unload | ng_unload
    t0: float
    dur: float
    arm: str = ""                   # handler | driver | ""
    data: dict = field(default_factory=dict)
    fired: bool = False


class Worker:
    """라인마다 한 명 있는 보전 작업자. 두 AMR 통로 사이 길로 걸어가 고장 난 AMR을 바로잡거나 밀어서 뺀다."""

    def __init__(self, oy: float):
        self.home = (WORKER_HOME[0], oy + WORKER_HOME[1])
        self.aisle = oy + SERVICE_Y
        self.x, self.y = self.home
        self.yaw, self.mode = -math.pi / 2, "idle"      # idle | walk | push | work
        self.soon = False
        self.held = 0.0
        self.cross: tuple | None = None                 # 건너는 중이면 도착할 자리
        self.jobs: list = []                            # 맡은 AMR. 맨 뒤가 지금 하는 일

    @property
    def job(self):
        return self.jobs[-1] if self.jobs else None

    @property
    def out(self) -> bool:
        """통로에 나와 있거나 곧 나간다 (나가기 3초 전부터 주변 AMR을 미리 늦춘다)."""
        return self.soon or math.dist((self.x, self.y), self.home) > 0.05

    def beside(self, a) -> tuple:
        """AMR a 곁의 설 자리. 로봇이 도는 공정 쪽에는 들어가지 않는다."""
        return min(max(a.x, AISLE[0]), AISLE[1]), self.aisle

    def travel(self, a) -> float:
        """a 곁까지 걷는 시간. 통로를 건너기 전에 살피는 시간 5초를 더한다."""
        to, at = self.beside(a), (self.x, self.y)
        if self._outside(at):
            g = (CROSS_X[0], self.aisle - SERVICE_Y + CROSS_Y)
            return (math.dist(at, g) + CROSS_Y - SERVICE_Y + math.dist((g[0], self.aisle), to)) / WORKER_V + 5.0
        return math.dist(at, to) / WORKER_V

    def _outside(self, p) -> bool:
        """AMR이 도는 고리의 바깥(북쪽·동쪽)인가."""
        return p[1] > self.aisle + 1.9 or p[0] > 29.95

    def _clear(self, x: float, amrs) -> bool:
        """x에서 슈퍼마켓 쪽 통로를 건너도 되는가: 차체가 걸치지 않고, 다가오는 차도 멈출 거리가 있다."""
        lane = self.aisle - SERVICE_Y + Y_MKT
        for b in amrs:
            far = b.x - x + (max(0.0, lane - b.y) if b.x > 29.0 else 0.0)          # 동쪽 통로에서 올라오는 차까지
            if not b.off and (b.x > 29.0 or abs(b.y - lane) < 1.6) and -1.3 < far < 1.45 + 2.5 * b.v:
                return False
        return True

    @staticmethod
    def _hits(p, b) -> bool:
        """p에 서면 차 b(실은 랙 포함)에 몸이 닿는가."""
        dx, dy, c, n = p[0] - b.x, p[1] - b.y, math.cos(b.yaw), math.sin(b.yaw)
        return abs(dx * c + dy * n) < 0.95 and abs(dy * c - dx * n) < (0.87 if b.rack else 0.67)

    def _via(self, to, amrs) -> tuple:
        """to로 가기 위해 지금 향할 자리. 고리 안팎을 오갈 때는 통로 앞에 서서 비었는지 보고 곧게 건넌다."""
        at = (self.x, self.y)
        if self.cross is None:
            if self._outside(at) == self._outside(to):      # 정비 구역에 넣은 차를 돌아서 자리로 간다
                return (min(self.x, 30.1), self.home[1]) if to == self.home and self.x < 30.6 and self.y < self.home[1] - .05 else to
            north, south = self.aisle - SERVICE_Y + CROSS_Y, self.aisle
            here, there = (north, south) if self._outside(at) else (south, north)
            x = next((x for x in CROSS_X if self._clear(x, amrs)), None)
            if x is None:
                return (at if abs(self.y - here) < 0.05 else (CROSS_X[0], here))
            if math.dist(at, (x, here)) > 0.02:
                return x, here
            self.cross = (x, there)
        return self.cross

    def tick(self, dt: float, now: float, p: Params, amrs) -> None:
        a = self.job
        self.soon = a is not None and (a.fault.state != "called" or p.call_sec - (now - a.fault.since) <= self.travel(a) + 5.0)
        pushing = a is not None and (a.fault.state == "manual" and not a.script or a.phase == "SERVICE")
        if a is None:
            to, face = self.home, None
        elif a.fault.state == "called":                 # 정해진 시각에 닿도록 출발한다
            to = self.beside(a) if p.call_sec - (now - a.fault.since) <= self.travel(a) + 2.0 else (self.x, self.y)
            face = (a.x, a.y)
        elif pushing:                                   # 통로에서는 뒤에서 민다
            c, n = math.cos(a.yaw), math.sin(a.yaw)
            to, face = (a.x - 1.3 * c, a.y - 1.3 * n), (a.x, a.y)
            along, side = (self.x - a.x) * c + (self.y - a.y) * n, (self.y - a.y) * c - (self.x - a.x) * n
            if along > -0.97 and abs(side) < 2.5:       # 옆에 있으면 차체를 돌아 뒤로 간다
                side = math.copysign(max(1.1, min(1.25, abs(side))), side)
                to = (a.x - c - side * n, a.y - n + side * c)
        else:
            to, face = self.beside(a), (a.x, a.y)
            if abs(self.y - self.aisle) > 0.3 and not self._outside((self.x, self.y)):       # 차 뒤에 있었으면 옆으로 먼저 비켜선다
                to = (self.x, self.aisle)
        goal = to
        at = (self.x, self.y)
        if self.cross or not pushing or (self._outside(at) and math.dist(at, (a.x, a.y)) > 3.0):      # 건너던 중이면 마저 건넌다
            to = self._via(to, amrs)
        d, step = math.dist((self.x, self.y), to), WORKER_V * dt
        walking = d > 1e-3
        if walking:
            want = math.atan2(to[1] - self.y, to[0] - self.x)
            k = min(1.0, step / d)
            nxt = self.x + (to[0] - self.x) * k, self.y + (to[1] - self.y) * k
            if any(b is not a and self._hits(nxt, b) and not self._hits((self.x, self.y), b) for b in amrs):
                walking = False                         # 다른 차가 지나갈 때까지 기다린다
                self.held += dt
                if self.cross and self.held > 1.5:      # 건너다 막히면 오던 쪽으로 물러나 길을 내준다
                    n, m = self.aisle - SERVICE_Y + CROSS_Y, self.aisle
                    self.cross, self.held = (self.x, m if self.cross[1] == n else n), 0.0
            else:
                self.held = 0.0
                self.x, self.y = nxt
        if self.cross and math.dist((self.x, self.y), self.cross) < 1e-3:
            self.cross = None
        push = pushing and d < 0.4 and math.dist((self.x, self.y), (a.x, a.y)) < 1.5
        if (push or not walking) and face is not None:
            want = math.atan2(face[1] - self.y, face[0] - self.x)
        elif not walking:
            want = -math.pi / 2
        self.yaw = wrap(self.yaw + max(-5.0 * dt, min(5.0 * dt, wrap(want - self.yaw))))
        idle = a is None or a.fault.state == "called" or math.dist((self.x, self.y), goal) > 0.05
        self.mode = ("push" if push else "walk") if walking else "idle" if idle else "work"


@dataclass
class Station:
    name: str
    line: int
    agv: "Vehicle | None" = None
    ops: list = field(default_factory=list)
    state: str = "idle"             # idle | wait_part | busy | done | blocked | verdict
    done: int = 0
    t_busy: float = 0.0
    t_wait: float = 0.0
    arrived: float = 0.0
    use: int = 0                    # 지금 쓰는 랙 (다 쓰면 반대쪽)


@dataclass
class Pallet:
    items: list = field(default_factory=list)        # 완성 도어(Unit)
    present: bool = True


class Line:
    def __init__(self, fac: "Factory", k: int):
        self.f, self.k, p = fac, k, fac.p
        oy = PITCH * (k - 1)
        self.oy = oy
        xe = ST_X["ST50"]
        self.agv_ring = Ring([(X_WEST, oy), (xe, oy), (xe, oy + Y_RET), (X_WEST, oy + Y_RET)])
        self.amr_ring = Ring([(-3.0, oy + Y_SUP), (29.4, oy + Y_SUP), (29.4, oy + Y_MKT), (-3.0, oy + Y_MKT)])
        self.st = {s: Station(s, k) for s in ST}
        self.st_s = {s: self.agv_ring.at(ST_X[s], oy) for s in ST}
        self.merge_s = self.agv_ring.at(ST_X["ST30"], oy + Y_RET)
        self.racks: dict[tuple, Rack] = {}
        for s, kind in RACK_KINDS.items():
            for i in (0, 1):
                self.racks[s, i] = Rack(kind, s, i)
        self.bays: dict[str, Bay] = {}
        if p.swap:
            for (s, i), rk in self.racks.items():
                if i == 0:
                    self.bays[rk.kind] = Bay(rk.kind, back=Rack(rk.kind, s, -1))
        self.plan: deque[Unit] = deque()        # 모듈 랙에 실려 순서가 정해졌고 아직 패널을 투입하지 않은 차량
        self.trim_queue: deque[Unit] = deque()  # 트림을 아직 싣지 않은 차량 (투입 순서)
        self.dropped: set[str] = set()          # 검사에서 빠진 차량 (트림을 건너뛴다)
        self.pallets = [Pallet(), Pallet()]
        self.fill = 0                           # 지금 채우는 완성품 랙
        self.stored: list[list] = [[] for _ in FG_SLOTS]     # 완성품 창고 칸마다 도어 목록
        self.stored_t = [0.0] * len(FG_SLOTS)   # 칸에 넣은 시각 (오래된 것부터 출하)
        self.shipped = 0
        self.ng: list[Unit] = []                # 불량 적치대의 도어
        self.ng_total = 0
        self.ng_cleared = 0
        self.ng_swap: float | None = None       # 가득 찬 적치대를 작업자가 비우는 시각
        self.ng_agv: Vehicle | None = None
        self.ng_ops: list[Op] = []
        self.finished = 0
        self.last: dict | None = None           # 마지막 검사 결과
        self.agvs = [Vehicle(f"AGV{(k - 1) * p.n_agv + i + 1:02d}", "agv", k, p.agv_v, p) for i in range(p.n_agv)]
        self.amrs = [Vehicle(f"AMR{(k - 1) * p.n_amr + i + 1:02d}", "amr", k, p.amr_v, p) for i in range(p.n_amr)]
        self.fork = Vehicle(f"FL{k:02d}", "fork", k, p.fork_v, p)
        self.fork_job: str | None = None
        for a in self.agvs:
            a.unit, a.parts, a.at, a.phase, a.clamped = None, set(), None, "RETURN", False
            a.next_st = "ST00"                           # 다음에 설 공정
            a.announced, a.ng_reason, a.merging, a.want_merge = False, None, False, False
        self.spare = Vehicle(f"AMR-S{k}", "amr", k, p.amr_v, p) if p.spare else None      # 예비차
        self.drive_down = False                          # 구동부 고장을 이미 한 번 겪었는가
        self.worker = Worker(oy)
        for a in self.amrs + ([self.spare] if self.spare else []):
            a.rack, a.job, a.phase, a.fault, a.off = None, None, "IDLE", None, False     # off: 통로 밖(정비 구역)에 있다
        if self.spare:
            a, (x, yaw) = self.spare, SERVICE[SPARE_BAY]
            a.off, a.phase, a.yaw = True, "SPARE", yaw
            a.ring, a.s = self.amr_ring, self.amr_ring.at(x, oy + SERVICE_Y)
            a.x, a.y = x + SERVICE_IN * math.cos(yaw), oy + SERVICE_Y
        self.fork.load, self.fork.phase = None, "IDLE"        # load: ("full", 도어목록) | ("empty", None)
        self.fork.x, self.fork.y, self.fork.yaw = FORK_HOME[0], oy + FORK_HOME[1], math.pi
        self._warm_start()
        if self.spare:
            self.amrs.append(self.spare)

    # -------------------------------------------------------------------------------- 시작 상태
    def _warm_start(self) -> None:
        """라인마다 조금씩 다른 진행 상태에서 시작한다 (빈 공장에서 시작하면 첫 완성까지 볼 게 없다)."""
        f, r = self.f, self.agv_ring
        parts_at = {"ST00": set(), "ST10": {"panel"}, "ST20": {"panel", "module"}, "ST30": {"panel", "module", "speaker"},
                    "ST40": {"panel", "module", "speaker"}, "ST50": {"panel", "module", "speaker", "trim"}}
        wip = {s: f.own_unit(inject=False) for s in reversed(ST[1:])}
        for a, s in zip(self.agvs, reversed(ST)):
            a.place(r, self.st_s[s] - 0.6 - 0.25 * self.k)        # 도착 직전
            a.parts = set(parts_at[s])
            a.unit = wip.get(s)
            a.clamped = bool(a.parts)
            a.phase, a.next_st = "PROCESS", s
        spare = self.agvs[len(ST):]
        for i, a in enumerate(spare):                    # 나머지는 복귀 통로에. 3대부터는 촘촘히 세운다
            a.place(r, r.at(24.0 - 12.0 * i - 1.5 * self.k if len(spare) <= 2 else 30.0 - 3.2 * i, self.oy + Y_RET))
        for (s, i), rk in self.racks.items():
            if rk.kind == "module":
                continue
            if rk.kind == "screw":
                rk.screws = (70 + 25 * self.k) if i == 0 else SCREWS_PER_BIN * RACK_CAP["screw"]
            elif rk.kind != "trim":
                n = RACK_CAP[rk.kind]
                n = max(2, n - 2 * self.k) if i == 0 else n
                rk.items = [{} for _ in range(n)]
        # 모듈 랙: 하나는 ST10에 온 차량 것부터 순서대로 들어 있고, 다른 하나는 AMR이 막 채우러 간 참이다.
        # 그래서 시작하자마자 웹 주문이 이 랙에 실린다
        seq = [wip["ST10"]] + [f.own_unit() for _ in range(2)]
        self.racks["ST10", 0].items = [{"car": u.car_type, "unit": u} for u in seq]
        self.plan.extend(seq[1:])
        trims = [wip["ST40"], wip["ST30"], wip["ST20"]] + seq
        self.racks["ST40", 0].items = [{"car": u.car_type, "unit": u} for u in trims[:3]]
        self.racks["ST40", 1].items = [{"car": u.car_type, "unit": u} for u in trims[3:]]
        self.pallets[0].items = [f.own_unit(inject=False) for _ in range(3 + self.k)]
        for i in range(self.k % 3 + 1):
            self.stored[i] = [f.own_unit(inject=False) for _ in range(PALLET_CAP)]
        span = 13.0 if self.bays else 24.0               # 교환 방식에서는 마지막 차가 모듈 반납 칸에 막 닿기 전에 선다
        for i, a in enumerate(self.amrs):
            a.place(self.amr_ring, self.amr_ring.at(26.0 - min(13.0, span / max(1, len(self.amrs) - 1)) * i - self.k, self.oy + Y_MKT))
        for b in self.bays.values():                     # 순서와 상관없는 부품은 여분 랙이 이미 채워져 있다
            if b.kind not in SEQ_KINDS:
                self._load(b.back)
                b.out, b.back = b.back, None
        a, rk = self.amrs[-1], self.racks["ST10", 1]
        a.job, rk.claimed = rk, a.id
        self._lift(a)
        self._go_market(a)
        if self.bays:
            self.bays["module"].calls.append(f.now + 5.0)

    # -------------------------------------------------------------------------------- 한 스텝
    def tick(self, dt: float) -> None:
        for a in self.agvs + self.amrs + [self.fork]:
            a.moving = False
        for s in reversed(ST):
            self._station(self.st[s], dt)
        self._ng_pocket(dt)
        for b in self.bays.values():
            self._bay(b)
        for a in self.agvs:
            self._agv(a, dt)
        self.worker.tick(dt, self.f.now, self.f.p, self.amrs)
        for a in self.amrs:
            self._amr(a, dt)
        self._swap_in()
        self._forklift(dt)

    # -------------------------------------------------------------------------------- 지그 AGV
    def _agv_room(self, a) -> float:
        """앞차까지 남은 거리. 포켓에서 합류하려는 차가 있으면 합류 지점을 비워 준다."""
        r, gap, room = self.agv_ring, self.f.p.agv_gap, 99.0
        for b in self.agvs:
            if b is a:
                continue
            if b is self.ng_agv and not b.merging:       # 포켓에 들어간 차는 통로를 비운 것. 들어가는 중이면 아직 ST30
                if b.y > self.oy - 1.9:
                    room = min(room, r.ahead(a.s, self.st_s["ST30"]) - gap)
                continue
            s = b.s
            if b is self.ng_agv:
                s = self.merge_s
            room = min(room, r.ahead(a.s, s) - gap)
        return max(0.0, room)

    def _agv(self, a, dt: float) -> None:
        if a is self.ng_agv or a.run_script(dt):
            return
        if a.at is not None:                            # 공정에 서 있는 동안은 공정이 보내 줄 때까지
            return
        r, nxt = self.agv_ring, a.next_st
        a.stop_s = self.st_s[nxt]
        if a.follow(dt, self._agv_room(a)) and self.st[nxt].agv is None:
            st = self.st[nxt]
            st.agv, a.at, st.arrived = a, nxt, self.f.now
            st.state, st.ops = "wait_part", []
        a.phase = "RETURN" if a.y < self.oy - 0.5 or (not a.parts and a.at is None) else "PROCESS"

    def _release(self, st: Station) -> None:
        a = st.agv
        st.done += 1
        st.agv, st.state, st.ops = None, "idle", []
        a.at, a.next_st = None, ST[(ST.index(st.name) + 1) % len(ST)]

    # -------------------------------------------------------------------------------- 공정
    def _rack_with_part(self, st: Station) -> Rack | None:
        for i in (0, 1):                                # 검사에서 빠진 차량의 트림은 두 랙 모두에서 건너뛴다 (한쪽만 보면 공정이 멈춘다)
            rk = self.racks[st.name, i]
            if rk.kind == "trim" and rk.present:
                while rk.items and rk.items[0]["unit"].vehicle in self.dropped:
                    rk.items.pop(0)
        for i in (st.use, 1 - st.use):
            rk = self.racks[st.name, i]
            if rk.present and not rk.empty and rk.claimed is None:
                if i != st.use:
                    st.use = i
                return rk
        return None

    def _part_ready(self, st: Station, unit: Unit | None) -> Rack | None:
        """이 차량에 쓸 부품이 랙 맨 앞에 있으면 그 랙. 순서 공급 부품은 차량까지 맞아야 한다."""
        rk = self._rack_with_part(st)
        if rk is None or rk.kind in ("panel", "speaker", "screw"):
            return rk
        if rk.items[0]["unit"] is unit:
            return rk
        other = self.racks[st.name, 1 - rk.slot]
        if other.present and other.claimed is None and other.items and other.items[0]["unit"] is unit:
            st.use = other.slot
            return other
        return None

    def screws_left(self) -> int:
        return sum(self.racks["ST30", i].screws for i in (0, 1) if self.racks["ST30", i].present)

    def _use_screws(self, n: int) -> None:
        st = self.st["ST30"]
        for i in (st.use, 1 - st.use):
            rk = self.racks["ST30", i]
            if rk.present and rk.claimed is None and rk.screws > 0:
                st.use = i
                k = min(n, rk.screws)
                rk.screws -= k
                n -= k
                if n == 0:
                    return

    def _plan_ops(self, st: Station, unit: Unit | None, rack: Rack | None) -> list[Op]:
        p, t = self.f.p, self.f.now
        ops: list[Op] = []

        def add(name, dur, arm="", **d):
            nonlocal t
            if p.op_spread:
                dur *= max(0.7, self.f.rng.gauss(1.0, p.op_spread))
            ops.append(Op(name, t, dur, arm, d))
            t += dur

        if st.name == "ST00":
            add("pick", p.pick_place, "handler", part="panel", rack=rack.slot, taken=RACK_CAP["panel"] - len(rack.items))
            add("clamp", p.clamp)
        elif st.name in ("ST10", "ST20", "ST40"):
            part = {"ST10": "module", "ST20": "speaker", "ST40": "trim"}[st.name]
            add("pick", p.pick_place, "handler", part=part, rack=rack.slot, taken=RACK_CAP[part] - len(rack.items))
            if st.name == "ST20":
                add("connector", p.connector, "handler")
            for i in range(SCREWS[st.name]):
                add("screw", p.screw, "driver", i=i, n=SCREWS[st.name])
        elif st.name == "ST30":
            add("inspect", p.inspect)
        elif st.name == "ST50":
            add("clamp", p.clamp, open=True)
            add("unload", p.pick_place, "handler", pallet=self.fill)
        return ops

    def _station(self, st: Station, dt: float) -> None:
        a, f = st.agv, self.f
        if a is None:
            st.state = "idle"
            return
        if st.ops:                                       # 작업 중
            st.t_busy += dt
            for op in st.ops:
                self._fire(st, a, op)
            if f.now < st.ops[-1].t0 + st.ops[-1].dur:
                st.state = "busy"
                return
            st.ops = []
            self._finish_station(st, a)
            return
        if st.state == "verdict":
            self._judge(st, a)
            return
        if st.state in ("done", "blocked"):
            self._leave(st, a)
            return
        # ---- 시작 조건
        st.t_wait += dt
        st.state = "wait_part"
        rack = None
        if st.name == "ST00":
            if a.parts:                                  # 빈 AGV만 패널을 받는다 (정상이라면 없는 경우)
                self._release(st)
                return
            rack = self._rack_with_part(st)
            if rack is None or not self.plan:
                return
            a.unit = self.plan.popleft()
        elif not a.parts:                                # 빈 AGV가 지나가는 경우: 그냥 통과
            self._release(st)
            return
        elif st.name in ("ST10", "ST20", "ST40"):
            if st.name == "ST10":                        # 품번 확인: 웹 차량이면 AT_STATION을 보내고 답을 기다린다
                if not a.announced:
                    if self._part_ready(st, a.unit) is None:     # 모듈이 랙에 와 있어야 품번을 볼 수 있다
                        return
                    a.announced = True
                    f.bus.emit(f.now, "CELL_START", cell=self.k, external_id=a.unit.external_id, vehicle=a.unit.vehicle)
                ans = f.part_check(a.unit)
                if ans is None and f.now - st.arrived < f.p.verdict_wait:
                    return
                if ans == "hold":
                    a.ng_reason = "품번 불일치"
                    self._skip_module(a.unit)
            if a.ng_reason:                              # 품번이 틀린 차량은 손대지 않고 검사로 보낸다
                st.state = "done"
                self._leave(st, a)
                return
            if self.screws_left() < SCREWS[st.name]:
                return
            rack = self._part_ready(st, a.unit)
            if rack is None:
                return
        elif st.name == "ST50":
            pl = self.pallets[self.fill]
            if not pl.present or len(pl.items) >= PALLET_CAP:
                self.fill = 1 - self.fill
                pl = self.pallets[self.fill]
                if not pl.present or len(pl.items) >= PALLET_CAP:
                    return
        st.ops = self._plan_ops(st, a.unit, rack)
        st.state = "busy"

    def _skip_module(self, unit: Unit) -> None:
        """품번이 틀린 모듈은 랙에서 빼 둔다(다음 차량 모듈이 앞으로 온다)."""
        for i in (0, 1):
            rk = self.racks["ST10", i]
            rk.items = [it for it in rk.items if it["unit"] is not unit]

    def _fire(self, st: Station, a, op: Op) -> None:
        """동작의 '효과'가 나는 시점에 상태를 바꾼다. 집기는 40% 지점, 붙이기는 80% 지점."""
        f, d = self.f, op.data
        k = (f.now - op.t0) / op.dur
        if op.name == "pick":
            rk = self.racks[st.name, d["rack"]]
            if k >= 0.28 and "item" not in d:
                d["item"] = rk.items.pop(0)
                if d["part"] == "module" and d["item"]["unit"] is not a.unit:
                    raise AssertionError(f"JIS 순서가 어긋남: {d['item']['unit'].vehicle} != {a.unit.vehicle}")
            if k >= 0.84 and not op.fired:
                op.fired = True
                a.parts.add(d["part"])
        elif op.name == "screw" and k >= 0.7 and not op.fired:
            op.fired = True
            self._use_screws(1)
        elif op.name == "clamp" and k >= 1.0 and not op.fired:
            op.fired = True
            a.clamped = not d.get("open")
        elif op.name == "unload":
            pl = self.pallets[d["pallet"]]
            if k >= 0.28 and "unit" not in d:
                d["unit"], a.parts, a.unit = a.unit, set(), None
            if k >= 0.84 and not op.fired:
                op.fired = True
                pl.items.insert(0, d["unit"])

    def _finish_station(self, st: Station, a) -> None:
        f, u = self.f, a.unit
        # 끝난 순간에 못 다 한 효과가 있으면 마저 한다 (dt가 커도 상태가 새지 않게)
        if st.name == "ST20":                            # 모듈·스피커 체결 완료 → 웹이 체결 결과를 판정한다
            f.bus.emit(f.now, "CELL_DONE", cell=self.k, external_id=u.external_id, vehicle=u.vehicle)
        if st.name == "ST30":
            st.state = "verdict"
            st.asked = f.now
            self._judge(st, a)
            return
        if st.name == "ST50":
            self.finished += 1
            pl = self.pallets[self.fill]
            u = pl.items[0]
            f.bus.emit(f.now, "UNIT_FINISHED", line=self.k, vehicle=u.vehicle, external_id=u.external_id)
            if len(pl.items) >= PALLET_CAP:
                f.bus.emit(f.now, "PALLET_FULL", line=self.k, pallet=self.fill)
            a.announced, a.ng_reason = False, None
        st.state = "done"
        self._leave(st, a)

    def _judge(self, st: Station, a) -> None:
        f, u = self.f, a.unit
        reason = a.ng_reason
        verdict = "ng" if reason else f.verdict(u)
        if verdict is None:
            if f.now - st.asked < f.p.verdict_wait:
                return                                   # 웹 판정을 기다린다
            verdict = "none"
        if verdict == "none":                            # 확인 못 한 차량을 합격으로 내보내지 않는다
            f.bus.emit(f.now, "VERDICT_TIMEOUT", line=self.k, vehicle=u.vehicle)
            a.ng_reason = "판정 없음 (웹 응답 없음)"
        elif verdict == "ng":
            a.ng_reason = reason or f.ng_reason(u)
        self.last = {"vehicle": u.vehicle, "result": "NG" if verdict == "ng" else "OK" if verdict == "ok" else "판정 없음",
                     "reason": a.ng_reason or "", "t": f.now}
        f.bus.emit(f.now, "INSPECT_OK" if verdict == "ok" else "INSPECT_NG", line=self.k, vehicle=u.vehicle,
                   external_id=u.external_id, reason=self.last["reason"])
        st.state = "done"
        self._leave(st, a)

    def _leave(self, st: Station, a) -> None:
        """다음으로 보낸다. 앞이 막혀 있으면 간격 제어가 알아서 세우므로 NG 분기만 따로 본다."""
        if st.name == "ST30" and a.ng_reason:
            if self.ng_agv is not None or self.ng_swap is not None or len(self.ng) >= NG_CAP:
                st.state = "blocked"                     # 포켓이 비어야 뺄 수 있다
                return
            self.ng_agv = a
            a.merging, a.phase = False, "NG"
            self._release(st)
            a.at = "NG"
            a.do(("turn", -math.pi / 2), ("drive", -NG_POCKET[1]), ("call", lambda: self._ng_unload(a)))
            return
        self._release(st)

    # -------------------------------------------------------------------------------- 불량 포켓
    def _ng_unload(self, a) -> None:
        p, t = self.f.p, self.f.now
        self.ng_ops = [Op("clamp", t, p.clamp, data={"open": True}), Op("ng_unload", t + p.clamp, p.pick_place, "handler")]

    def _ng_pocket(self, dt: float) -> None:
        f, a = self.f, self.ng_agv
        if self.ng_swap is not None and f.now >= self.ng_swap:
            self.ng_cleared += len(self.ng)
            self.ng, self.ng_swap = [], None
            f.bus.emit(f.now, "NG_RACK_CLEARED", line=self.k)
        if a is None:
            return
        if self.ng_ops:
            op = self.ng_ops[1]
            k = (f.now - op.t0) / op.dur
            if k >= 0 and a.clamped:
                a.clamped = False
            if k >= 0.28 and "unit" not in op.data:
                op.data.update(unit=a.unit, parts=set(a.parts), reason=a.ng_reason)
                a.unit, a.parts = None, set()
            if k >= 0.84 and not op.fired:
                op.fired = True
                u = op.data["unit"]
                self.dropped.add(u.vehicle)
                if u in self.trim_queue:
                    self.trim_queue.remove(u)
                self.ng.insert(0, {"unit": u, "parts": op.data["parts"], "reason": op.data["reason"]})
                self.ng_total += 1
                f.bus.emit(f.now, "NG_STACKED", line=self.k, vehicle=u.vehicle, reason=op.data["reason"])
            if k >= 1.0:
                self.ng_ops = []
                if len(self.ng) >= NG_CAP:               # 가득 차면 작업자가 비운다 (90초)
                    self.ng_swap = f.now + 90.0
                a.announced, a.ng_reason = False, None
                a.want_merge = True
            return
        if a.want_merge:              # 복귀 통로에 틈이 나면 합류
            r, gap = self.agv_ring, f.p.agv_gap
            clear = all(r.ahead(b.s, self.merge_s) > gap + 1.6 and r.ahead(self.merge_s, b.s) > gap
                        for b in self.agvs if b is not a)
            if clear:
                a.want_merge, a.merging = False, True
                a.do(("drive", NG_POCKET[1] - Y_RET), ("turn", math.pi), ("call", lambda: self._merged(a)))
            return
        a.run_script(dt)

    def _merged(self, a) -> None:
        a.s, a.at, a.phase, a.merging, a.next_st = self.merge_s, None, "RETURN", False, "ST00"
        a.x, a.y = self.agv_ring.xy(a.s)
        self.ng_agv = None

    # -------------------------------------------------------------------------------- 공급 AMR
    def rack_x(self, rk: Rack) -> float:
        return ST_X[rk.st] + (RACK_DX_ST00 if rk.st == "ST00" else RACK_DX)[rk.slot]

    def _amr_room(self, a) -> float:
        return max(0.0, min((self.amr_ring.ahead(a.s, b.s) - self.f.p.amr_gap for b in self.amrs if b is not a and not b.off),
                            default=99.0))

    def _next_job(self, a) -> Rack | None:
        """비어 있는 공정 랙 가운데 가장 급한 것. 반대쪽 랙으로 버틸 시간과 가는 거리를 함께 본다."""
        r = self.amr_ring
        todo = [rk for rk in self.racks.values() if rk.present and rk.empty and rk.claimed is None]
        todo = [rk for rk in todo if rk.kind != "trim" or self._trim_promised(rk)]
        return min(todo, key=lambda k: self._cover(k) * 32.0 + r.ahead(a.s, r.at(self.rack_x(k), self.oy + Y_SUP)) / self.f.p.amr_v,
                   default=None)

    def _trim_promised(self, rk: Rack) -> bool:
        """트림은 실을 차량이 정해져 있어야 가지러 간다. 나올 랙보다 많은 AMR이 가면, 뒤차가 외길을 막고 서서
        순서를 정해 줄 모듈 랙까지 못 지나간다(교착). 그래서 이미 가지러 간 AMR 수보다 나올 랙이 많을 때만 보낸다."""
        fresh = len(self.trim_queue) >= 3 or bool(self.trim_queue and self.racks["ST40", 1 - rk.slot].empty)
        b = self.bays.get("trim")
        if b is None:
            return fresh
        filled = (b.out is not None) + (b.back is not None and b.back.fill_t is not None)
        return len(b.calls) < filled + fresh

    def _amr(self, a, dt: float) -> None:
        a.vmax = self._speed(a)
        if a.off:                                        # 정비 구역: 투입 중인 예비차만 움직인다
            a.run_script(dt)
            return
        if self._fault_step(a, dt) or a.run_script(dt):
            return
        if a.phase == "JOIN":
            return
        if a.fault is not None and a.job is None:        # 수동 운전으로 하던 일을 마쳤다 → 정비 구역으로
            self._evacuate(a, dt)
            return
        if a.job is None:
            rk = self._next_job(a)
            if rk is not None:
                rk.claimed, a.job, a.phase = a.id, rk, "TO_RACK"
                a.stop_s = self.amr_ring.at(self.rack_x(rk), self.oy + Y_SUP)
                if rk.kind in self.bays and rk.kind in SEQ_KINDS:
                    self.bays[rk.kind].calls.append(self.f.now)
            else:                                        # 할 일이 없으면 뒤차가 막힐 때만 앞으로 비켜 준다
                a.phase, a.stop_s = "IDLE", None
                if not self._pushed(a):
                    a.v = 0.0
                    return
        if a.follow(dt, self._amr_room(a)):
            self._arrived(a)

    def _speed(self, a) -> float:
        """속도 제한. 작업자가 통로에 나와 있으면 가까운 AMR은 서행하고, 진로에 있으면 멈춘다."""
        p, w = self.f.p, self.worker
        if a.fault is not None and a.fault.state == "manual":
            return p.manual_v
        if not w.out or math.dist((a.x, a.y), (w.x, w.y)) >= p.slow_r:
            return p.amr_v
        dx, dy, c, n = w.x - a.x, w.y - a.y, math.cos(a.yaw), math.sin(a.yaw)
        return 0.0 if abs(dx * c + dy * n) < 1.9 and abs(dy * c - dx * n) < 1.1 else p.slow_v      # 차체 바로 앞뒤에 있으면 선다

    def _arrived(self, a) -> None:
        """통로의 정해진 자리에 섰다: 랙을 들거나 놓는다."""
        rk, p = a.job, self.f.p
        dock, bay_in = Y_SUP - RACK_Y, BAY_Y - Y_MKT

        def visit(yaw, depth, act, then):                # 통로에서 직각으로 들어가 랙을 들거나 놓고 나온다
            a.do(("turn", yaw), ("drive", depth), ("wait", p.lift), ("call", act), ("drive", -depth),
                 ("turn", 0.0 if yaw < 0 else math.pi), ("call", then))
        if a.phase == "TO_RACK":                         # 빈 랙 밑으로 들어가 든다
            a.phase = "PICK_RACK"
            visit(-math.pi / 2, dock, lambda: self._lift(a), lambda: self._go_market(a))
        elif a.phase == "TO_BACK":                       # 반납 칸이 비어 있어야 빈 랙을 놓는다
            if self.bays[rk.kind].back is None:
                a.phase = "DROP_EMPTY"
                visit(math.pi / 2, bay_in, lambda: self._drop_empty(a), lambda: self._go_out(a))
        elif a.phase == "TO_OUT":                        # 채운 랙이 나와 있어야 든다
            if self.bays[rk.kind].out is not None:
                a.phase = "TAKE_FULL"
                visit(math.pi / 2, bay_in, lambda: self._take_full(a), lambda: self._go_station(a))
        elif a.phase == "TO_MARKET":                     # 예전 방식: 랙을 든 채 채워질 때까지 기다린다
            a.phase = "FILL"
            self._load(a.rack)
            self._announce(a)
            late = p.load_delay(self.f.rng) if p.load_delay else 0.0
            a.do(("wait", p.market_load + late), ("call", lambda: self._go_station(a)))
        elif a.phase == "TO_STATION":
            for u in self._jis_units(a.rack):
                self.f.bus.emit(self.f.now, "AMR_ARRIVED", robot=a.id, task=u.vehicle, external_id=u.external_id)
            a.phase = "PLACE_RACK"
            visit(-math.pi / 2, dock, lambda: self._lower(a), lambda: self._amr_free(a))

    def _pushed(self, a) -> bool:
        """뒤에서 일하러 가는 차가 (사이에 낀 쉬는 차들을 포함해) 나 때문에 막혀 있는가."""
        r, front = self.amr_ring, a.s
        for b in sorted((b for b in self.amrs if b is not a and not b.off), key=lambda b: r.ahead(b.s, a.s)):
            if r.ahead(b.s, front) > self.f.p.amr_gap + 0.6:
                return False
            if b.job is not None:
                return True
            front = b.s
        return False

    def _cover(self, rk: Rack) -> float:
        """이 랙 없이 같은 공정의 다른 랙으로 만들 수 있는 대수."""
        o = self.racks[rk.st, 1 - rk.slot]
        return (o.screws / sum(SCREWS.values()) if o.kind == "screw" else len(o.items)) if o.present else 0.0

    def _lift(self, a) -> None:
        """공정의 빈 랙을 든다. 공정 자리(a.job)는 새 랙이 올 때까지 비어 있다."""
        a.job.present = False
        a.rack = Rack(a.job.kind, a.job.st, a.job.slot)

    def _go_market(self, a) -> None:
        r, y, x = self.amr_ring, self.oy + Y_MKT, MARKET_X[a.job.kind]
        a.phase = "TO_BACK" if self.bays else "TO_MARKET"
        a.stop_s = r.at(x + BAY_DX[0] if self.bays else x, y)

    def _drop_empty(self, a) -> None:
        self.bays[a.job.kind].back, a.rack = a.rack, None

    def _go_out(self, a) -> None:
        a.phase = "TO_OUT"
        a.stop_s = self.amr_ring.at(MARKET_X[a.job.kind] + BAY_DX[1], self.oy + Y_MKT)

    def _take_full(self, a) -> None:
        bay = self.bays[a.job.kind]
        a.rack, bay.out = bay.out, None
        if bay.kind == "trim" and bay.calls:
            bay.calls.pop(0)
        self._announce(a)

    def _go_station(self, a) -> None:
        a.phase = "TO_STATION"
        a.stop_s = self.amr_ring.at(self.rack_x(a.job), self.oy + Y_SUP)

    def _lower(self, a) -> None:
        rk, new = a.job, a.rack
        rk.items, rk.screws = new.items, new.screws
        rk.present, rk.claimed, a.rack = True, None, None
        self.f.moves += 1
        for u in self._jis_units(rk):
            self.f.bus.emit(self.f.now, "HANDOVER_DONE", robot=a.id, task=u.vehicle, external_id=u.external_id, how="rack")
        self.f.bus.emit(self.f.now, "RACK_SUPPLIED", robot=a.id, line=self.k, station=rk.st, kind=rk.kind)

    def _amr_free(self, a) -> None:
        a.job, a.phase, a.stop_s = None, "IDLE", None

    @staticmethod
    def _jis_units(rk: Rack) -> list[Unit]:
        return [it["unit"] for it in rk.items] if rk.kind == "module" else []

    def _announce(self, a) -> None:
        """차량 순서대로 담은 모듈 랙이 AMR에 실렸다 → 차량마다 배차를 알린다."""
        for u in self._jis_units(a.rack):
            self.f.bus.emit(self.f.now, "DISPATCHED", robot=a.id, task=u.vehicle, external_id=u.external_id,
                            expected_travel_sec=round(self.f.p.market_load + 45.0, 1))

    def _load(self, rk: Rack) -> None:
        """랙에 담을 부품을 정한다. 모듈은 여기서 만들 차량과 순서가 정해진다."""
        f, n = self.f, RACK_CAP[rk.kind]
        rk.fill_t = f.now
        if rk.kind == "screw":
            rk.screws = n * SCREWS_PER_BIN
        elif rk.kind == "module":
            units = [f.next_unit(self.k) for _ in range(n)]
            rk.items = [{"car": u.car_type, "unit": u} for u in units]
            self.plan.extend(units)
            self.trim_queue.extend(units)
        elif rk.kind == "trim":
            units = [self.trim_queue.popleft() for _ in range(min(n, len(self.trim_queue)))]
            rk.items = [{"car": u.car_type, "unit": u} for u in units]
        else:
            rk.items = [{} for _ in range(n)]

    # -------------------------------------------------------------------------------- 공급 AMR 고장과 관제 조치
    def break_down(self, a, code: str) -> Fault | None:
        """AMR a를 고장 낸다. 이미 고장이거나 통로에 없으면, 또는 구동부 고장을 이미 겪은 라인이면 None."""
        if a.fault is not None or a.off or (code == "drive" and self.drive_down):
            return None
        self.drive_down |= code == "drive"
        f = self.f
        ft = a.fault = Fault(len(f.faults) + 1, a.id, self.k, code, f.now, a.phase, a.rack is not None, since=f.now)
        f.faults.append(ft)
        a.v = 0.0
        self._tell(ft, "AMR_DOWN", blocked=self.blocked_by(a), shortage=self.shortage())
        return ft

    def _tell(self, ft: Fault, event: str, **kw) -> None:
        self.f.bus.emit(self.f.now, event, robot=ft.robot, line=self.k, fault=ft.id, code=ft.code, level=ft.level,
                        state=ft.state, **kw)

    def _set(self, ft: Fault, state: str, event: str = "AMR_FAULT_STATE", **kw) -> None:
        ft.state, ft.since = state, self.f.now
        self._tell(ft, event, **kw)

    def act(self, a, action: str) -> str:
        """관제 명령: retry(원격 재시도) | dispatch(배차 제외 + 현장 출동). 받아들였으면 "", 아니면 이유."""
        ft, now = a.fault, self.f.now
        if ft is None:
            return "고장 난 상태가 아닙니다"
        if ft.state != "down":
            return "이미 조치가 진행 중입니다"
        if action not in ("retry", "dispatch"):
            return "모르는 명령입니다"
        if ft.first_action is None:
            ft.first_action = now - ft.t0
        if action == "retry":
            ft.tries += 1
            self._set(ft, "retry")
        else:
            self._call(a)
        return ""

    def _call(self, a) -> None:
        """작업자를 보낸다. 다른 차를 보던 중이면 이 차부터 보고 돌아간다 (이 차가 통로를 막고 있을 수 있다)."""
        self.worker.jobs.append(a)
        self._set(a.fault, "called")

    def _fault_step(self, a, dt: float) -> bool:
        """고장 처리를 한 스텝 진행한다. AMR이 서 있어야 하면 True."""
        ft, p, now = a.fault, self.f.p, self.f.now
        if ft is None:
            if p.amr_mtbf and self.f.rng.random() < dt / p.amr_mtbf:
                self.break_down(a, "drive" if self.f.rng.random() < p.hard_ratio and not self.drive_down else "path")
                return True
            return False
        if ft.state in ("down", "retry", "called"):
            a.v = 0.0
            ft.max_blocked = max(ft.max_blocked, self.blocked_by(a))
        gone = now - ft.since
        if ft.state == "down":
            if p.react is not None and gone >= p.react:
                self.act(a, "dispatch" if ft.tries else "retry")
            elif now - ft.t0 >= p.amr_mttr:              # 조치가 없으면 현장에서 뒤늦게 알아채고 고친다
                if ft.level == "FATAL":                  # 재시도로 풀리지 않으니 사람을 부른다
                    self._call(a)
                else:
                    self._recovered(a, "현장에서 발견해 복구")
            return True
        if ft.state == "retry":
            if gone >= p.retry_sec:
                if ft.level == "FATAL":
                    self._set(ft, "down", result="failed")
                else:
                    self._recovered(a, "원격 재시도")
            return True
        if ft.state == "called":
            w = self.worker
            near = w.job is a and w.cross is None and math.dist((w.x, w.y), (a.x, a.y)) < 2.6
            if gone >= p.call_sec and (near or gone >= p.call_sec + 40.0):      # 작업자가 곁에 와야 손댄다
                if ft.level != "FATAL":
                    self._set(ft, "onsite")
                    return True
                ft.stop_sec = now - ft.t0                # 브레이크를 풀고 사람이 몬다
                if a.phase == "TO_RACK":                 # 아직 시작하지 않은 일은 다른 AMR에 넘긴다
                    self._hand_over(a)
                self._set(ft, "manual")
            return True
        if ft.state == "onsite":
            if gone >= p.fix_sec:
                self._recovered(a, "현장에서 바로잡음")
            return True
        if ft.state == "manual" and self.worker.job is not a:       # 작업자가 다른 차를 보는 동안은 서 있는다
            a.v = 0.0
            return True
        return False

    def _hand_over(self, a) -> None:
        """가지러 가던 랙을 놓아 준다. 순서 부품이면 불러 둔 채우기는 다음에 맡는 AMR이 쓴다."""
        rk = a.job
        rk.claimed = None
        if rk.kind in self.bays and rk.kind in SEQ_KINDS and self.bays[rk.kind].calls:
            self.bays[rk.kind].calls.pop()
        a.job, a.phase, a.stop_s = None, "IDLE", None

    def _evacuate(self, a, dt: float) -> None:
        """동쪽 정비 구역으로 뺀다. 빠지고 나면 예비차가 들어온다."""
        if a.off:                                        # 방금 정비 구역에 들어갔다
            return
        x, yaw = SERVICE[OUT_BAY]
        a.phase, a.stop_s = "EVAC", self.amr_ring.at(x, self.oy + SERVICE_Y)
        if a.follow(dt, self._amr_room(a)):
            a.phase = "SERVICE"

            def parked():
                a.off, a.phase = True, "OUT"             # AS를 기다린다. 이 라인에는 돌아오지 않는다
                self.worker.jobs.remove(a)
                if self.spare is None:
                    self._recovered(a, "라인에서 뺌 (AS 대기)")
                else:
                    self._set(a.fault, "swap")
            a.do(("turn", yaw), ("drive", SERVICE_IN), ("call", parked))

    def _swap_in(self) -> None:
        """고장 난 차가 빠졌으면 통로에 틈이 날 때 예비차를 넣는다."""
        sp, bad = self.spare, next((a for a in self.amrs if a.fault is not None and a.fault.state == "swap"), None)
        if bad is None or sp.phase != "SPARE":
            return
        r, gap = self.amr_ring, self.f.p.amr_gap
        if all(r.ahead(b.s, sp.s) > gap + 1.8 and r.ahead(sp.s, b.s) > gap for b in self.amrs if b is not sp and not b.off):
            def joined():
                sp.phase = "IDLE"
                self._recovered(bad, "예비 AMR 투입 (고장 차는 AS 대기)")
            sp.off, sp.phase = False, "JOIN"
            sp.do(("drive", -SERVICE_IN), ("turn", r.yaw(sp.s)), ("call", joined))

    def _recovered(self, a, how: str) -> None:
        ft, now = a.fault, self.f.now
        ft.resolution = how
        if ft.stop_sec is None:
            ft.stop_sec = now - ft.t0
        a.fault = None
        if a in self.worker.jobs:
            self.worker.jobs.remove(a)
        self._set(ft, "done", "AMR_RECOVERED", how=how, stop_sec=round(ft.stop_sec, 1), total_sec=round(now - ft.t0, 1),
                  first_action=ft.first_action)

    def blocked_by(self, a) -> int:
        """a 때문에 뒤에서 막혀 있는 AMR 수."""
        r, front, n = self.amr_ring, a.s, 0
        if a.off:
            return 0
        for b in sorted((b for b in self.amrs if b is not a and not b.off), key=lambda b: r.ahead(b.s, a.s)):
            if r.ahead(b.s, front) > self.f.p.amr_gap + 0.6:
                break
            n, front = n + 1, b.s
        return n

    def shortage(self) -> dict:
        """지금 공정에 놓인 부품으로 가장 먼저 바닥나는 공정과 남은 시간(초). 가장 느린 공정(ST10)의 박자로 센다."""
        p = self.f.p
        beat = p.pick_place + SCREWS["ST10"] * p.screw + 4.7            # 4.7초: AGV가 다음 공정으로 넘어가는 시간
        left = {}
        for (s, _), rk in self.racks.items():
            n = 0 if not rk.present else rk.screws // sum(SCREWS.values()) if rk.kind == "screw" else len(rk.items)
            left[s, rk.kind] = left.get((s, rk.kind), 0) + n
        (st, kind), n = min(left.items(), key=lambda kv: kv[1])
        return {"st": st, "kind": kind, "units": n, "sec": round(n * beat)}

    # -------------------------------------------------------------------------------- 슈퍼마켓의 교환 칸
    def _bay(self, b: Bay) -> None:
        """반납 칸의 빈 랙을 채우고, 다 차면 출고 칸으로 밀어 놓는다."""
        now, p, rk = self.f.now, self.f.p, b.back
        if rk is None:
            return
        if rk.fill_t is None:
            if b.kind == "module":
                if not b.calls or now < b.calls[0]:
                    return
                b.calls.pop(0)
            elif b.kind == "trim" and len(self.trim_queue) < RACK_CAP["trim"]:
                waited = now - b.calls[0] if b.calls and b.out is None else 0.0
                # 덜 찬 랙은 AMR이 기다리고 있을 때만 보낸다. 기다리던 차량이 불량으로 다 빠졌으면 빈 랙이라도 보내 통로를 비운다
                if waited < 20.0 or (not self.trim_queue and waited < 90.0):
                    return
            self._load(rk)
            rk.fill_end = now + p.market_load + (p.load_delay(self.f.rng) if p.load_delay else 0.0)
        elif b.shift_t is not None:
            if now >= b.shift_t + BAY_SHIFT:
                b.out, b.back, b.shift_t = rk, None, None
        elif now >= rk.fill_end and b.out is None:
            b.shift_t = now

    # -------------------------------------------------------------------------------- 지게차
    def _goto(self, x: float, y: float, reverse: bool = False) -> list:
        """지금(또는 앞 동작이 끝난) 자리에서 (x, y)까지: 방향을 맞추고 직진."""
        px, py = self._fp
        d = math.dist((px, py), (x, y))
        yaw = math.atan2(y - py, x - px) + (math.pi if reverse else 0.0)
        self._fp = (x, y)
        return [("turn", yaw), ("drive", -d if reverse else d)] if d > 1e-6 else []

    def _forklift(self, dt: float) -> None:
        fk, oy = self.fork, self.oy
        if fk.run_script(dt):
            return
        full = next((i for i, pl in enumerate(self.pallets) if pl.present and len(pl.items) >= PALLET_CAP), None)
        # 랙을 채우는 로봇이 아직 손을 대고 있으면 기다린다
        if full is None or any(op.name == "unload" and op.data["pallet"] == full for op in self.st["ST50"].ops):
            fk.phase = "IDLE"
            return
        R = FORK_R
        slot = next((i for i, d in enumerate(self.stored) if not d), None)
        if slot is None:                                 # 창고 칸이 다 차면 가장 오래된 칸을 출하한다
            slot = min(range(len(self.stored)), key=lambda i: self.stored_t[i])
            self.shipped += len(self.stored[slot])
            self.stored[slot] = []
            self.f.bus.emit(self.f.now, "SHIPPED", line=self.k, slot=slot)
        px, py = PALLET_X, oy + PALLET_Y[full]
        fx, fy = FG_SLOTS[slot][0], oy + FG_SLOTS[slot][1]
        ex, ey = EMPTY_SLOT[0], oy + EMPTY_SLOT[1]
        mid = 41.0
        self._fp = (fk.x, fk.y)
        fk.phase = "TO_PALLET"
        seq = [*self._goto(mid, py), *self._goto(px + R, py), ("wait", 2.0), ("call", lambda: self._fork_take(full)),
               *self._goto(mid, py, reverse=True), *self._goto(mid, fy), *self._goto(fx - R, fy), ("wait", 2.0),
               ("call", lambda: self._fork_store(slot)), *self._goto(mid, fy, reverse=True), *self._goto(mid, ey),
               *self._goto(ex - R, ey), ("wait", 2.0), ("call", self._fork_empty), *self._goto(mid, ey, reverse=True),
               *self._goto(mid, py), *self._goto(px + R, py), ("wait", 2.0), ("call", lambda: self._fork_return(full)),
               *self._goto(mid, py, reverse=True), *self._goto(mid, oy + FORK_HOME[1])]
        fk.do(*seq)

    def _fork_take(self, i: int) -> None:
        pl = self.pallets[i]
        self.fork.load, self.fork.phase = ("full", pl.items), "TO_FG"
        pl.items, pl.present = [], False

    def _fork_store(self, slot: int) -> None:
        self.stored[slot], self.stored_t[slot] = self.fork.load[1], self.f.now
        self.fork.load, self.fork.phase = None, "TO_EMPTY"
        self.f.bus.emit(self.f.now, "PALLET_STORED", line=self.k, slot=slot)

    def _fork_empty(self) -> None:
        self.fork.load, self.fork.phase = ("empty", None), "RETURN_EMPTY"

    def _fork_return(self, i: int) -> None:
        self.pallets[i].present = True
        self.fork.load, self.fork.phase = None, "TO_HOME"

    @property
    def fg_count(self) -> int:
        return sum(len(d) for d in self.stored) + self.shipped


# ====================================================================================== 공장
class Factory:
    """라인 여러 개를 함께 돌린다. 웹 브리지는 unit_source / part_check / web_verdict를 끼워 넣는다."""

    def __init__(self, n_lines: int = 3, params: Params | None = None, seed: int = 0, bus: EventBus | None = None):
        self.p = params or Params()
        self.bus = bus or EventBus()
        self.now = 0.0
        self.moves = 0                        # 공정에 채워 넣은 랙 수
        self.mix = random.Random(11 + seed)
        self.rng = random.Random(1000 + seed)  # 작업 시간 변동·지연·고장
        self.own = 0
        self.faults: list[Fault] = []         # 공급 AMR 고장 이력
        self.fault: dict[str, str] = {}       # 자체 차량에 넣은 불량 데이터 {차량: 사유}
        self.unit_source = None               # 라인 → Unit | None (웹 주문)
        self.web_part_check = None            # Unit → None(기다림) | "ok" | "hold"
        self.web_verdict = None               # Unit → None(기다림) | "ok" | "ng" | "none"
        self.o = self                         # 웹 브리지가 쓰는 이름 (prod.o)
        self.lines = [Line(self, k) for k in range(1, n_lines + 1)]

    # ---------- 차량 ----------
    def own_unit(self, inject: bool = True) -> Unit:
        self.own += 1
        u = Unit(f"S{self.own:03d}", self.mix.choice("AB"))
        if inject and self.p.ng_every:
            self._inj = getattr(self, "_inj", 0) + 1
            if self._inj % self.p.ng_every == min(4, self.p.ng_every - 1):
                self.fault[u.vehicle] = ("체결 불량: 접촉면 파손", "체결 불량: 다른 재질")[(self._inj // self.p.ng_every) % 2]
        return u

    def next_unit(self, line: int) -> Unit:
        u = self.unit_source(line) if self.unit_source else None
        return u or self.own_unit()

    # ---------- 품번 확인·검사 판정 ----------
    def part_check(self, u: Unit) -> str | None:
        if u.external_id is None or self.web_part_check is None:
            return "ok"
        return self.web_part_check(u)

    def verdict(self, u: Unit) -> str | None:
        if u.external_id is None or self.web_verdict is None:
            return "ng" if u.vehicle in self.fault else "ok"
        return self.web_verdict(u)

    def ng_reason(self, u: Unit) -> str:
        return self.fault.get(u.vehicle, "체결 재검토 (웹 판정)")

    # ---------- 진행 ----------
    def tick(self, dt: float) -> None:
        self.now += dt
        for ln in self.lines:
            ln.tick(dt)

    def amr(self, robot: str):
        """이름으로 공급 AMR 찾기 → (라인, 차량)."""
        return next(((ln, a) for ln in self.lines for a in ln.amrs if a.id == robot), (None, None))

    def fault_now(self, line: int, code: str) -> Fault | None:
        """시연용: 라인에서 통로를 달리고 있는 AMR 하나를 고장 낸다 (뒤차가 있는 앞쪽 차부터)."""
        ln = self.lines[line - 1]
        ok = [a for a in ln.amrs if a.fault is None and not a.off]
        moving = [a for a in ok if not a.script and a.phase != "IDLE"] or ok
        if not moving:
            return None
        a = min(moving, key=lambda a: min((ln.amr_ring.ahead(b.s, a.s) for b in ok if b is not a), default=0.0))
        return ln.break_down(a, code)

    def web_line(self, default: int) -> int:
        """웹 주문을 가장 많이 다루고 있는 라인 (조립 중·대기 중·불량 적치대). 없으면 default."""
        def count(ln):
            units = [a.unit for a in ln.agvs if a.unit] + list(ln.plan) + [d["unit"] for d in ln.ng]
            return sum(u.external_id is not None for u in units)
        best = max(self.lines, key=lambda ln: (count(ln), ln.k == default))
        return best.k if count(best) else default

    @property
    def finished(self) -> int:
        return sum(ln.finished for ln in self.lines)

    def vehicles(self):
        for ln in self.lines:
            yield from ln.agvs
            yield from ln.amrs
            yield ln.fork

    def report(self) -> dict:
        T = max(self.now, 1e-9)
        return {"sim_sec": round(self.now), "finished": self.finished, "finished_per_h": round(self.finished / T * 3600, 1),
                "ng": sum(ln.ng_total for ln in self.lines), "rack_moves": self.moves,
                "lines": {f"L{ln.k}": {"finished": ln.finished, "ng": ln.ng_total,
                                       "wait%": {s: round(100 * ln.st[s].t_wait / T) for s in ST},
                                       "busy%": {s: round(100 * ln.st[s].t_busy / T) for s in ST}} for ln in self.lines}}
