"""3라인 지그 AGV 도어 조립 공장 (물리 엔진 없이 도는 관제·생산 모델).

라인마다 물류 경로가 셋으로 나뉘어 서로 만나지 않는다.
  - 지그 AGV 8대: 도어를 지그에 고정한 채 ST00 → ST50을 한 방향으로 돌고, 빈 몸으로 복귀 통로를 돌아온다.
  - 공급 AMR 2대: 빈 랙을 들어 자재 슈퍼마켓에서 채운 뒤 같은 자리에 돌려놓는다(공정마다 랙 2개).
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
    verdict_wait: float = 20.0      # 웹 판정을 기다리는 최대 시간(시뮬 초). 넘으면 '판정 없음'으로 통과시키고 기록한다
    ng_every: int = 9               # 자체 차량 n대마다 한 대에 불량 데이터를 넣는다 (0이면 안 넣음)
    # 아래는 KPI 실험용 변동 (기본은 끔: 시연은 늘 같게 돈다)
    op_spread: float = 0.0          # 공정 작업 시간의 표준편차 비율
    load_delay: object = None       # 랙 채울 때 더할 지연(초)을 뽑는 함수 (난수 생성기) -> float
    amr_mtbf: float = 0.0           # 공급 AMR 평균 고장 간격(초). 0이면 고장 없음
    amr_mttr: float = 300.0         # 고장 한 번에 서 있는 시간(초)
    n_agv: int = 8
    n_amr: int = 2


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
        """남은 거리 left에서 멈출 수 있는 속도로 가감속한다."""
        a = self.accel
        target = min(self.vmax, math.sqrt(max(0.0, 2 * a * left)))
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

    @property
    def level(self) -> int:
        return math.ceil(self.screws / SCREWS_PER_BIN) if self.kind == "screw" else len(self.items)

    @property
    def empty(self) -> bool:
        return self.level == 0


@dataclass
class Op:
    """공정에서 일어나는 동작 하나. 화면(로봇팔)은 이 시간표를 그대로 따라 움직인다."""
    name: str                       # clamp | pick | screw | connector | inspect | unload | ng_unload
    t0: float
    dur: float
    arm: str = ""                   # handler | driver | ""
    data: dict = field(default_factory=dict)
    fired: bool = False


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
        for a in self.amrs:
            a.rack, a.job, a.phase, a.down_until = None, None, "IDLE", 0.0
        self.fork.load, self.fork.phase = None, "IDLE"        # load: ("full", 도어목록) | ("empty", None)
        self.fork.x, self.fork.y, self.fork.yaw = FORK_HOME[0], oy + FORK_HOME[1], math.pi
        self._warm_start()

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
        for i, a in enumerate(self.amrs):
            a.place(self.amr_ring, self.amr_ring.at(26.0 - min(13.0, 24.0 / max(1, len(self.amrs) - 1)) * i - self.k, self.oy + Y_MKT))
        a, rk = self.amrs[-1], self.racks["ST10", 1]
        a.rack = a.job = rk
        rk.present, rk.claimed = False, a.id
        self._go_market(a)

    # -------------------------------------------------------------------------------- 한 스텝
    def tick(self, dt: float) -> None:
        for a in self.agvs + self.amrs + [self.fork]:
            a.moving = False
        for s in reversed(ST):
            self._station(self.st[s], dt)
        self._ng_pocket(dt)
        for a in self.agvs:
            self._agv(a, dt)
        for a in self.amrs:
            self._amr(a, dt)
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
        for i in (st.use, 1 - st.use):
            rk = self.racks[st.name, i]
            if rk.kind == "trim" and rk.present:        # 검사에서 빠진 차량의 트림은 건너뛴다
                while rk.items and rk.items[0]["unit"].vehicle in self.dropped:
                    rk.items.pop(0)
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
        if verdict == "none":
            f.bus.emit(f.now, "VERDICT_TIMEOUT", line=self.k, vehicle=u.vehicle)
        if verdict == "ng":
            a.ng_reason = reason or f.ng_reason(u)
        self.last = {"vehicle": u.vehicle, "result": "NG" if verdict == "ng" else "OK" if verdict == "ok" else "판정 없음",
                     "reason": a.ng_reason if verdict == "ng" else "", "t": f.now}
        f.bus.emit(f.now, "INSPECT_NG" if verdict == "ng" else "INSPECT_OK", line=self.k, vehicle=u.vehicle,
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
        return max(0.0, min((self.amr_ring.ahead(a.s, b.s) - self.f.p.amr_gap for b in self.amrs if b is not a), default=99.0))

    def _amr(self, a, dt: float) -> None:
        f = self.f
        if f.p.amr_mtbf:                                 # 고장: 그 자리에 서 있고, 뒤차도 막힌다
            if f.now < a.down_until:
                a.v = 0.0
                return
            if f.rng.random() < dt / f.p.amr_mtbf:
                a.down_until = f.now + f.p.amr_mttr
                f.bus.emit(f.now, "AMR_DOWN", robot=a.id, line=self.k)
                return
        if a.run_script(dt):
            return
        r = self.amr_ring
        if a.job is None:
            todo = [rk for rk in self.racks.values() if rk.present and rk.empty and rk.claimed is None]
            # 트림은 채울 차량이 정해져 있어야 가지러 간다
            todo = [rk for rk in todo if rk.kind != "trim" or len(self.trim_queue) >= 3
                    or (self.trim_queue and self.racks["ST40", 1 - rk.slot].empty)]
            if todo:
                # 반대쪽 랙으로 버틸 수 있는 시간과 가는 거리를 함께 본다 (급한 것 먼저, 비슷하면 가까운 것)
                rk = min(todo, key=lambda k: self._cover(k) * 32.0
                         + r.ahead(a.s, r.at(self.rack_x(k), self.oy + Y_SUP)) / a.vmax)
                rk.claimed, a.job, a.phase = a.id, rk, "TO_RACK"
                a.stop_s = r.at(self.rack_x(rk), self.oy + Y_SUP)
            else:                                        # 할 일이 없으면 뒤차가 막힐 때만 앞으로 비켜 준다
                a.phase, a.stop_s = "IDLE", None
                if not self._pushed(a):
                    a.v = 0.0
                    return
        if not a.follow(dt, self._amr_room(a)):
            return
        rk, p = a.job, self.f.p
        depth = Y_SUP - RACK_Y
        if a.phase == "TO_RACK":                         # 빈 랙 밑으로 들어가 든다
            a.phase = "PICK_RACK"
            a.do(("turn", -math.pi / 2), ("drive", depth), ("wait", p.lift), ("call", lambda: self._lift(a)),
                 ("drive", -depth), ("turn", 0.0), ("call", lambda: self._go_market(a)))
        elif a.phase == "TO_MARKET":
            a.phase = "FILL"
            a.fill_t = self.f.now
            self._fill_rack(rk, a)
            late = p.load_delay(self.f.rng) if p.load_delay else 0.0
            a.do(("wait", p.market_load + late), ("call", lambda: self._go_station(a)))
        elif a.phase == "TO_STATION":
            for u in self._jis_units(rk):
                self.f.bus.emit(self.f.now, "AMR_ARRIVED", robot=a.id, task=u.vehicle, external_id=u.external_id)
            a.phase = "PLACE_RACK"
            a.do(("turn", -math.pi / 2), ("drive", depth), ("wait", p.lift), ("call", lambda: self._lower(a)),
                 ("drive", -depth), ("turn", 0.0), ("call", lambda: self._amr_free(a)))

    def _pushed(self, a) -> bool:
        """뒤에서 일하러 가는 차가 (사이에 낀 쉬는 차들을 포함해) 나 때문에 막혀 있는가."""
        r, front = self.amr_ring, a.s
        for b in sorted((b for b in self.amrs if b is not a), key=lambda b: r.ahead(b.s, a.s)):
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
        a.job.present, a.rack = False, a.job

    def _go_market(self, a) -> None:
        a.phase = "TO_MARKET"
        a.stop_s = self.amr_ring.at(MARKET_X[a.job.kind], self.oy + Y_MKT)

    def _go_station(self, a) -> None:
        a.phase = "TO_STATION"
        a.stop_s = self.amr_ring.at(self.rack_x(a.job), self.oy + Y_SUP)

    def _lower(self, a) -> None:
        rk = a.job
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

    def _fill_rack(self, rk: Rack, a) -> None:
        f, n = self.f, RACK_CAP[rk.kind]
        if rk.kind == "screw":
            rk.screws = n * SCREWS_PER_BIN
        elif rk.kind == "module":                        # 여기서 만들 차량과 순서가 정해진다
            units = [f.next_unit(self.k) for _ in range(n)]
            rk.items = [{"car": u.car_type, "unit": u} for u in units]
            self.plan.extend(units)
            self.trim_queue.extend(units)
            for u in units:
                f.bus.emit(f.now, "DISPATCHED", robot=a.id, task=u.vehicle, external_id=u.external_id,
                           expected_travel_sec=round(f.p.market_load + 45.0, 1))
        elif rk.kind == "trim":
            units = [self.trim_queue.popleft() for _ in range(min(n, len(self.trim_queue)))]
            rk.items = [{"car": u.car_type, "unit": u} for u in units]
        else:
            rk.items = [{} for _ in range(n)]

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
