"""생산 흐름 모델: 셀 N개가 직렬로 이어진 조립 라인.

  창고 ──부품 공급──▶ 셀1 ──반제품──▶ 셀2 ──▶ … ──▶ 셀N ──완성품──▶ 완성품 창고
                       └─빈 상자 회수─▶ 창고

- 셀 k는 '부품 1개' + (k>1이면) '앞 셀 반제품 1개'가 들어와야 가공(cycle_sec)을 시작한다.
- 가공이 끝난 제품은 셀 출구(OUT 도크)에 놓이고, 운반 작업이 생긴다. 출구에 쌓인 게 out_cap을
  넘으면 셀은 '막힘(blocked)' 상태로 멈춘다.
- 부품은 셀마다 '재고 + 오는 중' 이 stock_target보다 적으면 자동 요청한다 (일부는 긴급).
- 셀 상태 시간(가공/부품 대기/막힘)을 쌓아서 병목을 찾는다.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from .dispatcher import Task, TaskState
from .orchestrator import Orchestrator


@dataclass
class Cell:
    k: int
    in_dock: str
    out_dock: str
    wh: str
    parts: int = 0
    semi: int = 0
    busy_until: float = -1.0
    out_waiting: int = 0          # 출구에 놓여 운반을 기다리는 제품 수
    consumed_bins: int = 0
    t_busy: float = 0.0
    t_starved: float = 0.0
    t_blocked: float = 0.0
    produced: int = 0


@dataclass
class ProductionParams:
    cycle_sec: float = 45.0
    stock_target: int = 2
    out_cap: int = 2
    return_every: int = 3         # 부품 상자 3개 쓰면 빈 상자 회수 1건
    urgent_prob: float = 0.05
    due_supply: float = 300.0
    due_urgent: float = 150.0
    due_semi: float = 240.0
    blank_doors: bool = True      # 1번 셀도 도어 내판(빈 도어)을 창고에서 받아야 시작


class Production:
    def __init__(self, orch: Orchestrator, rng: random.Random, params: ProductionParams | None = None):
        self.o, self.rng, self.p = orch, rng, params or ProductionParams()
        meta = orch.layout.raw["factory"]
        self.cells = [Cell(c["id"], c["in"], c["out"], c["wh"]) for c in meta["cells"]]
        self.wh = meta["warehouses"]
        self.fg_docks = meta["fg"]
        self.finished = 0
        self.k = 0
        self.by_task: dict[str, Task] = {}
        orch.bus.subscribe(self._on_event)

    def warm_start(self, parts: int = 1, semi: int = 1) -> None:
        """교대 중간처럼 시작: 셀마다 부품과 (2번 셀부터) 앞 셀 반제품이 이미 들어와 있다."""
        for c in self.cells:
            c.parts += parts
            if c.k > 1 or self.p.blank_doors:
                c.semi += semi

    # ---------- 작업 생성 ----------
    def _new(self, kind, pickup, dropoff, due_in, priority=0) -> Task:
        self.k += 1
        t = Task(f"{kind[:2].upper()}{self.k:05d}", pickup, dropoff, created=self.o.now,
                 due=self.o.now + due_in, kind=kind, priority=priority)
        self.by_task[t.id] = t
        self.o.submit(t)
        return t

    def _incoming(self, cell: Cell, kind: str) -> int:
        return sum(1 for t in self.o.tasks if t.kind == kind and t.dropoff == cell.in_dock and t.state != TaskState.DONE)

    def _on_event(self, e) -> None:
        t = self.by_task.get(e.get("task"))
        if t is None:
            return
        if e["type"] == "LOADED" and t.kind in ("semi", "finished"):
            src = self._cell_by_out(t.pickup)
            if src:
                src.out_waiting -= 1          # 실어 가는 순간 출구가 빈다
            return
        if e["type"] != "HANDOVER_DONE":
            return
        if t.kind in ("supply",):
            self._cell_by_in(t.dropoff).parts += 1
        elif t.kind in ("semi", "blank"):           # 앞 셀 반제품 또는 (1번 셀) 창고의 빈 도어 내판
            self._cell_by_in(t.dropoff).semi += 1
        elif t.kind == "finished":
            self.finished += 1

    def _cell_by_in(self, n):
        return next(c for c in self.cells if c.in_dock == n)

    def _cell_by_out(self, n):
        return next((c for c in self.cells if c.out_dock == n), None)

    # ---------- 매 tick ----------
    def tick(self, dt: float) -> None:
        now = self.o.now
        n = len(self.cells)
        for c in self.cells:
            # 부품 보충
            while c.parts + self._incoming(c, "supply") < self.p.stock_target:
                urgent = self.rng.random() < self.p.urgent_prob
                self._new("supply", self.rng.choice(self.wh[c.wh]), c.in_dock,
                          self.p.due_urgent if urgent else self.p.due_supply, priority=2 if urgent else 0)
            # 1번 셀: 창고에서 빈 도어 내판 보충
            if c.k == 1 and self.p.blank_doors:
                while c.semi + self._incoming(c, "blank") < self.p.stock_target:
                    self._new("blank", self.rng.choice(self.wh[c.wh]), c.in_dock, self.p.due_supply)
            # 가공 진행
            if c.busy_until >= 0:
                if now >= c.busy_until:
                    c.busy_until = -1
                    c.produced += 1
                    c.out_waiting += 1
                    if c.k < n:
                        self._new("semi", c.out_dock, self.cells[c.k].in_dock, self.p.due_semi, priority=1)
                    else:
                        self._new("finished", c.out_dock, self.rng.choice(self.fg_docks), self.p.due_semi, priority=1)
                else:
                    c.t_busy += dt
                    continue
            # 시작 조건
            need_semi = c.k > 1 or self.p.blank_doors
            if c.out_waiting >= self.p.out_cap:
                c.t_blocked += dt
            elif c.parts >= 1 and (not need_semi or c.semi >= 1):
                c.parts -= 1
                if need_semi:
                    c.semi -= 1
                c.busy_until = now + self.p.cycle_sec
                c.consumed_bins += 1
                if c.consumed_bins % self.p.return_every == 0:
                    self._new("return", c.out_dock, self.rng.choice(self.wh[c.wh]), 600)
            else:
                c.t_starved += dt

    def report(self) -> dict:
        T = max(self.o.now, 1e-9)
        return {
            "finished": self.finished,
            "finished_per_h": round(self.finished / T * 3600, 1),
            "cells": {f"C{c.k}": {"busy%": round(100 * c.t_busy / T), "starved%": round(100 * c.t_starved / T),
                                  "blocked%": round(100 * c.t_blocked / T), "made": c.produced} for c in self.cells},
        }


# ======================================================================================================
# 병렬 셀 + JIS(Just-In-Sequence) 순서 공급
# ======================================================================================================
@dataclass
class Unit:
    """조립할 도어 한 짝 = 차량 한 대. 도어는 도장된 차체에서 떼어 온 것이라 조립이 끝나면 같은 차로 돌아간다."""
    vehicle: str
    car_type: str                     # A | B (모듈이 다르다)
    external_id: str | None = None    # 웹 공급 작업 번호 (ST-xx)
    priority: int = 0
    module_requested: bool = False


@dataclass
class ParallelCell:
    k: int
    in_dock: str
    out_dock: str
    door: int = 0                 # 들어와 있는 빈 도어 내판
    module: int = 0               # 도어 모듈
    screws: int = 0               # 선반에 남은 나사로 더 만들 수 있는 대수
    screws_coming: int = 0        # 오고 있는 나사 상자 수
    seq_idx: int = 0              # JIS: 다음에 요청할 순서 (0 도어 → 1 모듈)
    busy_until: float = -1.0
    out_waiting: int = 0
    t_busy: float = 0.0
    t_starved: float = 0.0
    t_blocked: float = 0.0
    produced: int = 0
    held: int = 0                 # 품번 불일치(HOLD)로 체결하지 않고 내보낸 대수
    plan: list = field(default_factory=list)        # 도어를 요청했고 아직 조립을 시작하지 않은 대수(Unit), 순서대로
    current: Unit | None = None                     # 지금 조립 중인 대수
    arrived: list = field(default_factory=list)     # 셀 입구에 도착한 부품 종류 순서 (JIS 검증용)


JIS_SEQUENCE = ("blank", "module")
SOURCE_WH = {"blank": "A", "module": "B", "screws": "C"}      # A 도어 탈거장, B 모듈 창고, C 소모품 창고
AREA_LABEL = {"A": "도어 탈거장", "B": "모듈 창고", "C": "소모품 창고", "fg": "도어 장착장"}
OPEN_BOX = (2, 17, 12, 7, 19)     # 웜 스타트: 셀마다 쓰던 나사 상자에 남은 대수


@dataclass
class ParallelParams:
    cycle_sec: float = 35.0
    out_cap: int = 2
    ahead_items: int = 2          # 가공 중에 미리 받아 둘 다음 제품 부품 수 (한 대분)
    box_units: int = 20           # 나사 상자 하나로 만드는 대수
    screws_per_unit: int = 20     # 도어 한 짝에 쓰는 나사 수 (Audi Q2 도어 트림 사례 18~20개)
    screw_boxes: int = 2          # 셀 선반에 두는 상자 수 (two-bin: 하나가 비면 새 상자를 부른다)
    jis: bool = True              # True: 셀마다 도어→모듈 순서로 요청
    jis_gate: str = "delivered"   # 다음 요청 시점: delivered(앞 운반이 셀에 도착) | loaded(앞 운반이 AMR에 실림)
                                  # | eta(앞 운반의 남은 시간이 다음 부품의 예상 운반 시간 이하)
    due_supply: float = 300.0
    due_finished: float = 240.0


class ParallelProduction:
    """셀마다 빈 도어 + 도어 모듈 + 나사로 도어 한 짝을 처음부터 끝까지 조립한다 (병렬 셀).

    - 도어: 도장이 끝난 차체에서 떼어 낸 것(도어 탈거장)이라 차량 번호가 붙어 있고, 조립이 끝나면
      도어 장착장으로 보내 같은 차에 다시 단다.
    - JIS: 셀마다 '도어 → 모듈' 순서로 요청하고, 앞 운반이 셀에 도착해야 다음을 요청한다. 차종(A/B)이
      섞여 있어서 순서가 바뀌면 다른 차종의 모듈을 달게 된다.
    - 나사: 순서와 상관없는 공용 소모품. 셀 선반에 두 상자를 두고 하나가 비면 새 상자를 부른다.
    - 가공 중에도 다음 제품 한 대분(ahead_items)까지는 미리 받아 둔다.
    - 만들 차량은 unit_source(웹 브리지)가 먼저 정하고, 줄 게 없으면 시뮬레이션이 스스로 만든다.
    - external_completion=True면 가공 완료를 시간이 아니라 complete(k) 호출(로봇이 실제로 체결을 끝냄)로 판단한다.
    """

    def __init__(self, orch: Orchestrator, rng: random.Random, params: ParallelParams | None = None):
        self.o, self.rng, self.p = orch, rng, params or ParallelParams()
        meta = orch.layout.raw["factory"]
        self.cells = [ParallelCell(c["id"], c["in"], c["out"]) for c in meta["cells"]]
        self.wh = meta["warehouses"]
        self.fg_docks = meta["fg"]
        self.finished = 0
        self.k = 0
        self.by_task: dict[str, Task] = {}
        self.external_completion = False
        self.orphan_completions = 0
        self.unit_source = None     # k → Unit | None: 웹이 셀 k에서 만들 차량을 정해 준다
        self.mix = random.Random(11)                # 시뮬레이션이 스스로 만드는 차량의 차종 순서
        self.own = 0
        self.mounted: list[str] = []                # 도어 장착장에 도착한 차량 번호
        self.hold_check = None      # 외부 작업 번호 → HOLD 여부 (웹 브리지가 넣어 줌)
        self.held_out = 0           # 보류 구역으로 나간 대수
        orch.bus.subscribe(self._on_event)

    # ---------- 만들 차량 ----------
    def _next_unit(self, k: int) -> Unit:
        unit = self.unit_source(k) if self.unit_source else None
        if unit is None:
            self.own += 1
            unit = Unit(f"S{self.own:03d}", self.mix.choice("AB"))       # S: 웹에 없는 시뮬레이션 차량
        return unit

    def warm_start(self, sets: int = 1) -> None:
        for i, c in enumerate(self.cells):
            for _ in range(sets):
                self.own += 1
                c.plan.append(Unit(f"S{self.own:03d}", self.mix.choice("AB"), module_requested=True))
            c.door += sets
            c.module += sets
            c.screws = OPEN_BOX[i % len(OPEN_BOX)] + self.p.box_units * (self.p.screw_boxes - 1)

    def module_docks(self, car_type: str) -> list[str]:
        """모듈 창고에서 차종별로 쌓아 둔 도크 (A는 앞쪽 둘, B는 뒤쪽 둘)."""
        docks = self.wh["B"]
        return docks[:-1] if car_type == "A" else docks[1:]

    def _request(self, c, kind: str) -> Task:
        """순서 공급 부품을 요청한다. 도어를 요청할 때 만들 차량이 정해지고, 모듈은 그 차량 것을 부른다."""
        if kind == "blank":
            unit = self._next_unit(c.k)
            c.plan.append(unit)
            t = self._new(kind, self.rng.choice(self.wh["A"]), c.in_dock, self.p.due_supply, unit.priority, unit)
        else:
            unit = next(u for u in c.plan if not u.module_requested)
            unit.module_requested = True
            t = self._new(kind, self.rng.choice(self.module_docks(unit.car_type)), c.in_dock, self.p.due_supply,
                          unit.priority, unit)
            t.external_id = unit.external_id
        return t

    def screw_state(self, c) -> dict:
        """웹 표시용 나사 잔량: 앞으로 몇 대 더 만들 수 있는지."""
        return {"units": c.screws, "count": c.screws * self.p.screws_per_unit,
                "boxes": -(-c.screws // self.p.box_units), "max_units": self.p.box_units * self.p.screw_boxes,
                "box_units": self.p.box_units, "coming": c.screws_coming}

    def _new(self, kind, pickup, dropoff, due_in, priority=0, unit: Unit | None = None) -> Task:
        self.k += 1
        t = Task(f"{kind[:2].upper()}{self.k:05d}", pickup, dropoff, created=self.o.now,
                 due=self.o.now + due_in, kind=kind, priority=priority,
                 vehicle=unit.vehicle if unit else None, car_type=unit.car_type if unit else None)
        self.by_task[t.id] = t
        self.o.submit(t)
        return t

    def _inbound(self, c) -> list[Task]:
        return [t for t in self.o.tasks if t.dropoff == c.in_dock and t.kind in JIS_SEQUENCE
                and t.state != TaskState.DONE]

    def _cell(self, dock, attr):
        return next((c for c in self.cells if getattr(c, attr) == dock), None)

    def _on_event(self, e) -> None:
        t = self.by_task.get(e.get("task"))
        if t is None:
            return
        if e["type"] == "LOADED" and t.kind in ("finished", "hold"):
            c = self._cell(t.pickup, "out_dock")
            if c:
                c.out_waiting -= 1
            return
        if e["type"] != "HANDOVER_DONE":
            return
        c = self._cell(t.dropoff, "in_dock")
        if t.kind in JIS_SEQUENCE:
            c.arrived.append(t.kind)
        if t.kind == "blank":
            c.door += 1
        elif t.kind == "module":
            c.module += 1
        elif t.kind == "screws":
            c.screws += self.p.box_units
            c.screws_coming -= 1
        elif t.kind == "finished":
            self.finished += 1
            self.mounted.append(t.vehicle)
        elif t.kind == "hold":
            self.held_out += 1

    def _lead_sec(self, kind: str, dock: str) -> float:
        """다음 부품을 지금 요청하면 도착까지 걸릴 최소 시간 (창고 도크 → 셀, 적재 포함)."""
        return min(self.o._eta(w, dock) for w in self.wh[SOURCE_WH[kind]]) + self.o.cfg.load_sec

    def _remaining_sec(self, t: Task) -> float:
        """운반 중인 작업이 셀에 도착하기까지 남은 시간 (배정 전이면 무한대)."""
        if t.state == TaskState.PENDING or t.robot is None:
            return float("inf")
        node = self.o.agents[t.robot].robot.node
        if t.state == TaskState.ASSIGNED:
            return self.o._eta(node, t.pickup) + self.o.cfg.load_sec + self.o._eta(t.pickup, t.dropoff)
        return self.o._eta(node, t.dropoff)

    def jis_errors(self) -> tuple[int, int]:
        """(순서가 어긋난 도착 수, 전체 도착 수). 기대 순서는 셀마다 도어 → 모듈 반복."""
        bad = total = 0
        for c in self.cells:
            for i, k in enumerate(c.arrived):
                total += 1
                bad += k != JIS_SEQUENCE[i % len(JIS_SEQUENCE)]
        return bad, total

    def is_held(self, k: int) -> bool:
        """셀 k에서 지금 조립하려는 대수가 웹에서 HOLD(품번 불일치)됐는가."""
        u = self.cells[k - 1].current
        return bool(u and u.external_id and self.hold_check and self.hold_check(u.external_id))

    def hold(self, k: int) -> bool:
        """HOLD된 대수: 체결하지 않고 빈 도어를 출구로 내보내 보류 구역(도어 장착장 옆)으로 보낸다."""
        c = self.cells[k - 1]
        if c.busy_until < 0:
            self.orphan_completions += 1
            return False
        self._finish(c, held=True)
        return True

    def _finish(self, c, held: bool = False) -> None:
        now, unit = self.o.now, c.current
        c.busy_until, c.current = -1, None
        c.out_waiting += 1
        if held:
            c.held += 1
            self.o.bus.emit(now, "CELL_HOLD", cell=c.k, external_id=unit.external_id, vehicle=unit.vehicle)
            self._new("hold", c.out_dock, self.rng.choice(self.fg_docks), self.p.due_finished, 1, unit)
            return
        c.produced += 1
        self.o.bus.emit(now, "CELL_DONE", cell=c.k, external_id=unit.external_id, vehicle=unit.vehicle)
        self._new("finished", c.out_dock, self.rng.choice(self.fg_docks), self.p.due_finished, 1, unit)
        c.screws -= 1                                      # 체결한 대수만 나사를 쓴다 (HOLD는 안 씀)
        if c.screws % self.p.box_units == 0:               # 상자 하나를 비웠다 → 빈 상자 회수 (새 상자는 tick에서 부른다)
            self._new("return", c.in_dock, self.rng.choice(self.wh["C"]), 1800)

    def _replenish_screws(self, c) -> None:
        boxes = -(-c.screws // self.p.box_units)
        while boxes + c.screws_coming < self.p.screw_boxes:
            c.screws_coming += 1
            # 남은 나사로 버티는 동안 오면 된다. 하나도 없으면 바로 급하다
            self._new("screws", self.rng.choice(self.wh["C"]), c.in_dock, 60 + c.screws * 60)

    def complete(self, k: int) -> bool:
        """(연출 연동) 로봇이 실제로 작업을 끝냈다 → 생산 완료 처리."""
        c = self.cells[k - 1]
        if c.busy_until < 0:
            self.orphan_completions += 1
            return False
        c.busy_until = self.o.now
        return True

    def tick(self, dt: float) -> None:
        now = self.o.now
        for c in self.cells:
            self._replenish_screws(c)
            # JIS 공급 요청
            have = c.door + c.module
            inbound = self._inbound(c)
            if self.p.jis:
                if self.p.jis_gate == "loaded":     # 앞 운반이 아직 안 실렸으면 대기
                    blocking = [t for t in inbound if t.state in (TaskState.PENDING, TaskState.ASSIGNED)]
                elif self.p.jis_gate == "eta":      # 앞 운반이 곧 도착하면 다음 부품을 미리 요청
                    nxt = JIS_SEQUENCE[c.seq_idx]
                    lead = self._lead_sec(nxt, c.in_dock)
                    blocking = [t for t in inbound if self._remaining_sec(t) > lead]
                else:
                    blocking = inbound
                if not blocking and have + len(inbound) < self.p.ahead_items:
                    self._request(c, JIS_SEQUENCE[c.seq_idx])
                    c.seq_idx = (c.seq_idx + 1) % len(JIS_SEQUENCE)
            else:                                   # 비교용: 도어와 모듈을 한꺼번에 요청
                for kind, n in (("blank", c.door), ("module", c.module)):
                    if n + sum(t.kind == kind for t in inbound) < 1:
                        self._request(c, kind)
            # 가공
            if c.busy_until >= 0:
                if now >= c.busy_until:
                    self._finish(c, held=self.is_held(c.k))
                else:
                    c.t_busy += dt
                    continue
            if c.out_waiting >= self.p.out_cap and not self.external_completion:
                c.t_blocked += dt
            elif c.door >= 1 and c.module >= 1 and c.screws >= 1:
                c.door -= 1
                c.module -= 1
                c.busy_until = float("inf") if self.external_completion else now + self.p.cycle_sec
                c.current = c.plan.pop(0)
                self.o.bus.emit(now, "CELL_START", cell=c.k, external_id=c.current.external_id, vehicle=c.current.vehicle)
            else:
                c.t_starved += dt

    def report(self) -> dict:
        T = max(self.o.now, 1e-9)
        return {
            "finished": self.finished,
            "finished_per_h": round(self.finished / T * 3600, 1),
            "held": sum(c.held for c in self.cells),
            "cells": {f"C{c.k}": {"busy%": round(100 * c.t_busy / T), "starved%": round(100 * c.t_starved / T),
                                  "blocked%": round(100 * c.t_blocked / T), "made": c.produced, "held": c.held,
                                  "screws": c.screws} for c in self.cells},
        }
