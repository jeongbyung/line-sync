"""2차 실험용 생산·공급 모델: 목표 택트로 도는 셀 + 공급 방식 4가지.

셀은 정해진 생산 순서(차종 옵션 = variant)대로 한 대씩 조립한다. 한 대에 필요한 것:
  - 빈 도어(창고 A)와 도어 모듈(창고 B): variant마다 다른 부품 → 순서 의존
  - 나사: 공용 부품. 상자 하나로 box_units대를 만들고, 두 상자(two-bin)로 돌린다.
조립 시간 = 택트. 부품이 없거나 완성품 출구가 차서 못 돌면 그 시간은 '라인 정지'다.

공급 방식(policy)
  kanban     : 라인 옆에 variant별 재고를 qty개씩 두고, 쓰면 같은 걸 보충 요청 (순서 무관, 공간을 씀)
  jis_seq    : 순서 공급, 보수적 — 종류별로 한 번에 한 건만 운반, 도착해야 다음 요청 (1차의 '도착 기준')
  jis_buffer : 순서 공급, 예측 호출 — 그 대수의 예상 착수 시각 − 지금 ≤ 예상 리드타임 + 여유 이면 요청,
               먼저 도착한 건 셀 입구 재정렬 버퍼에서 순서대로 내보낸다
  kitting    : 키팅장(창고 B 옆)에서 한 대분(도어+모듈)을 키트로 묶어(kit_sec) 한 번에 운반, 호출은 jis_buffer와 같음
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from .dispatcher import Task
from .orchestrator import Orchestrator

SRC = {"blank": "A", "module": "B", "kit": "B", "screws": "C"}
POLICIES = ("kanban", "jis_seq", "jis_buffer", "kitting")


@dataclass
class TaktParams:
    takt: float = 240.0
    policy: str = "jis_buffer"
    variants: int = 4
    kanban_qty: int = 2           # kanban: variant·부품마다 라인 옆에 두는 수
    seq_ahead: int = 2            # jis_seq: 종류별로 와 있거나 오는 중인 부품 수 상한
    safety_sec: float = 480.0     # jis_buffer·kitting: 호출 여유 (2차 실험 E2에서 정함)
    max_ahead: int = 8            # 호출 상한 (앞으로 몇 대분까지)
    kit_sec: float = 60.0         # 키트 한 세트 만드는 시간
    box_units: int = 20
    out_cap: int = 2


@dataclass
class TCell:
    k: int
    in_dock: str
    out_dock: str
    rng: random.Random
    variants: int = 4
    seq: list = field(default_factory=list)
    started: int = 0
    busy_until: float = -1.0
    out_waiting: int = 0
    stock: dict = field(default_factory=dict)       # kanban: (kind, variant) → 수
    arrived: dict = field(default_factory=dict)     # 순서 공급: kind → 도착했고 아직 안 쓴 대수 번호
    next_req: dict = field(default_factory=dict)    # 순서 공급: kind → 다음에 요청할 대수 번호
    last_arr: dict = field(default_factory=dict)
    next_pick: dict = field(default_factory=dict)   # 다음 요청의 픽업 도크 (호출 시점 계산용)
    screws: int = 0
    # 통계
    produced: int = 0
    t_busy: float = 0.0
    t_starved: float = 0.0
    t_blocked: float = 0.0
    max_slots: int = 0
    arrivals: int = 0
    out_of_order: int = 0

    def variant(self, u: int) -> int:
        while len(self.seq) <= u:
            self.seq.append(self.rng.randrange(self.variants))
        return self.seq[u]


class TaktProduction:
    def __init__(self, orch: Orchestrator, rng: random.Random, params: TaktParams | None = None):
        self.o, self.rng, self.p = orch, rng, params or TaktParams()
        if self.p.policy not in POLICIES:
            raise ValueError(self.p.policy)
        meta = orch.layout.raw["factory"]
        self.wh, self.fg_docks = meta["warehouses"], meta["fg"]
        self.kinds = ("kit",) if self.p.policy == "kitting" else ("blank", "module")
        self.cells = []
        for c in meta["cells"]:
            cell = TCell(c["id"], c["in"], c["out"], random.Random(rng.random()))
            cell.variants = self.p.variants
            cell.open = {k: 0 for k in self.kinds}   # 요청했지만 아직 셀에 안 온 수
            cell.screws = 2 * self.p.box_units
            if self.p.policy == "kanban":
                cell.stock = {(k, v): self.p.kanban_qty for k in self.kinds for v in range(self.p.variants)}
            else:
                cell.arrived = {k: set() for k in self.kinds}
                cell.next_req = {k: 0 for k in self.kinds}
                cell.last_arr = {k: -1 for k in self.kinds}
            self.cells.append(cell)
            cell.max_slots = self.slots(cell)
        self.meta: dict[str, tuple] = {}            # task id → (cell, kind, unit 또는 variant)
        self.kit_queue: list[tuple] = []            # (준비 끝나는 시각, cell, unit)
        self.kits_made = 0
        self._lead: dict = {}
        self.finished = 0
        self.n = 0
        orch.bus.subscribe(self._on_event)

    # ---------- 작업 만들기 ----------
    def _new(self, kind, pickup, dropoff, due, cell=None, key=None) -> Task:
        self.n += 1
        t = Task(f"{kind[:2].upper()}{self.n:05d}", pickup, dropoff, created=self.o.now, due=due, kind=kind)
        self.meta[t.id] = (cell, kind, key)
        self.o.submit(t)
        return t

    def _pick(self, kind: str) -> str:
        return self.rng.choice(self.wh[SRC[kind]])

    def _lead_sec(self, kind: str, pickup: str, dock: str) -> float:
        """이 픽업 도크에서 셀까지 최소 시간 (적재·키팅 포함). 빈 차가 픽업까지 가는 시간은 여유(safety)로 덮는다."""
        key = (pickup, dock)
        if key not in self._lead:
            self._lead[key] = self.o._eta(pickup, dock) + self.o.cfg.load_sec
        return self._lead[key] + (self.p.kit_sec if kind == "kit" else 0.0)

    def _est_start(self, c: TCell, u: int) -> float:
        now = self.o.now
        base = c.busy_until if 0 <= c.busy_until < float("inf") else now
        return max(now, base) + (u - c.started) * self.p.takt

    def _request(self, c: TCell, kind: str, u: int) -> None:
        due = self._est_start(c, u)
        pickup = c.next_pick.pop(kind, None) or self._pick(kind)
        c.open[kind] += 1
        if kind == "kit":
            self.kit_queue.append((self.o.now + self.p.kit_sec, c, u, due, pickup))
        else:
            self._new(kind, pickup, c.in_dock, due, c, u)

    # ---------- 이벤트 ----------
    def _on_event(self, e) -> None:
        m = self.meta.get(e.get("task"))
        if m is None:
            return
        c, kind, key = m
        if e["type"] == "LOADED" and kind == "finished":
            c.out_waiting -= 1
            return
        if e["type"] != "HANDOVER_DONE":
            return
        if kind == "finished":
            self.finished += 1
        elif kind == "screws":
            c.screws += self.p.box_units
        elif kind in self.kinds:
            c.arrivals += 1
            if self.p.policy == "kanban":
                c.stock[(kind, key)] += 1
            else:
                c.open[kind] -= 1
                if key < c.last_arr[kind]:
                    c.out_of_order += 1
                c.last_arr[kind] = max(c.last_arr[kind], key)
                c.arrived[kind].add(key)

    # ---------- 진행 ----------
    def _has_parts(self, c: TCell) -> bool:
        if c.screws <= 0:
            return False
        if self.p.policy == "kanban":
            v = c.variant(c.started)
            return all(c.stock[(k, v)] > 0 for k in self.kinds)
        return all(c.started in c.arrived[k] for k in self.kinds)

    def _consume(self, c: TCell) -> None:
        u = c.started
        if self.p.policy == "kanban":
            v = c.variant(u)
            for k in self.kinds:
                c.stock[(k, v)] -= 1
                self._new(k, self._pick(k), c.in_dock, self.o.now + self.p.kanban_qty
                          * self.p.variants * self.p.takt, c, v)
        else:
            for k in self.kinds:
                c.arrived[k].discard(u)
        c.screws -= 1
        if c.screws % self.p.box_units == 0:        # 상자 하나를 다 썼다 → 새 상자 요청, 빈 상자 회수
            self._new("screws", self.rng.choice(self.wh["C"]), c.in_dock, self.o.now + self.p.box_units * self.p.takt, c)
            self._new("return", c.in_dock, self.rng.choice(self.wh["C"]), self.o.now + 1800, c)
        c.started += 1

    def _call_off(self, c: TCell) -> None:
        if self.p.policy == "kanban":
            return
        for k in self.kinds:
            if self.p.policy == "jis_seq":
                if c.open[k] == 0 and len(c.arrived[k]) < self.p.seq_ahead and c.next_req[k] < c.started + self.p.seq_ahead:
                    self._request(c, k, c.next_req[k])
                    c.next_req[k] += 1
                continue
            while c.next_req[k] < c.started + self.p.max_ahead:
                pickup = c.next_pick.setdefault(k, self._pick(k))     # 다음 대수의 픽업 위치는 미리 정해져 있다
                if self._est_start(c, c.next_req[k]) - self.o.now > self._lead_sec(k, pickup, c.in_dock) + self.p.safety_sec:
                    break
                self._request(c, k, c.next_req[k])
                c.next_req[k] += 1

    def slots(self, c: TCell) -> int:
        """라인 옆에 놓여 있는 부품(키트) 수."""
        if self.p.policy == "kanban":
            return sum(c.stock.values())
        return sum(len(s) for s in c.arrived.values())

    def tick(self, dt: float) -> None:
        now = self.o.now
        while self.kit_queue and self.kit_queue[0][0] <= now:  # 다 만든 키트 → 운반 작업
            _, c, u, due, pickup = self.kit_queue.pop(0)
            self.kits_made += 1
            self._new("kit", pickup, c.in_dock, due, c, u)
        for c in self.cells:
            self._call_off(c)
            if c.busy_until >= 0:
                if now >= c.busy_until:
                    c.busy_until = -1
                    c.produced += 1
                    c.out_waiting += 1
                    self._new("finished", c.out_dock, self.rng.choice(self.fg_docks), now + self.p.takt, c)
                else:
                    c.t_busy += dt
                    c.max_slots = max(c.max_slots, self.slots(c))
                    continue
            if c.out_waiting >= self.p.out_cap:
                c.t_blocked += dt
            elif self._has_parts(c):
                self._consume(c)
                c.busy_until = now + self.p.takt
                c.t_busy += dt
            else:
                c.t_starved += dt
            c.max_slots = max(c.max_slots, self.slots(c))

    def reset_stats(self) -> None:
        """워밍업이 끝난 시점부터 다시 센다."""
        self.finished = 0
        for c in self.cells:
            c.produced = c.arrivals = c.out_of_order = 0
            c.t_busy = c.t_starved = c.t_blocked = 0.0
            c.max_slots = self.slots(c)
