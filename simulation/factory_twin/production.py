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
        elif t.kind == "hold":
            self.held_out += 1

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
            "held": sum(c.held for c in self.cells),
            "cells": {f"C{c.k}": {"busy%": round(100 * c.t_busy / T), "starved%": round(100 * c.t_starved / T),
                                  "blocked%": round(100 * c.t_blocked / T), "made": c.produced, "held": c.held}
                      for c in self.cells},
        }


# ======================================================================================================
# 병렬 셀 + JIS(Just-In-Sequence) 순서 공급
# ======================================================================================================
@dataclass
class ParallelCell:
    k: int
    in_dock: str
    out_dock: str
    door: int = 0                 # 들어와 있는 빈 도어 내판
    module: int = 0               # 도어 모듈
    screws: int = 0               # 나사 부품 상자
    seq_idx: int = 0              # JIS: 다음에 요청할 순서 (0 도어 → 1 모듈 → 2 나사)
    busy_until: float = -1.0
    out_waiting: int = 0
    t_busy: float = 0.0
    t_starved: float = 0.0
    t_blocked: float = 0.0
    produced: int = 0
    held: int = 0                 # 품번 불일치(HOLD)로 체결하지 않고 내보낸 대수
    want: str | None = None       # 외부(웹)에서 받아야 할 다음 부품 종류
    ext_ready: list = field(default_factory=list)   # 셀에 도착한 외부 작업 번호 (모듈 → 작업지시 추적)
    ext_current: str | None = None                  # 지금 조립 중인 제품의 외부 작업 번호
    arrived: list = field(default_factory=list)     # 셀 입구에 도착한 부품 종류 순서 (JIS 검증용)


JIS_SEQUENCE = ("blank", "module", "screws")
SOURCE_WH = {"blank": "A", "module": "B", "screws": "C"}      # 빈 도어는 창고 A, 모듈은 B, 나사 상자는 C


@dataclass
class ParallelParams:
    cycle_sec: float = 35.0
    out_cap: int = 2
    ahead_items: int = 3          # 가공 중에 미리 받아 둘 다음 제품 부품 수 (한 대분)
    jis: bool = True              # True: 셀마다 도어→모듈→나사 순서로 요청
    jis_gate: str = "delivered"   # 다음 요청 시점: delivered(앞 운반이 셀에 도착) | loaded(앞 운반이 AMR에 실림)
                                  # | eta(앞 운반의 남은 시간이 다음 부품의 예상 운반 시간 이하)
    due_supply: float = 300.0
    due_finished: float = 240.0


class ParallelProduction:
    """셀마다 빈 도어 + 도어 모듈 + 나사 상자로 도어 한 대를 처음부터 끝까지 조립한다.

    - JIS: 셀마다 '도어 → 모듈 → 나사' 순서로 요청하고, 앞 운반이 셀에 도착해야 다음을 요청한다.
      그래서 셀 입구에는 항상 이 순서로 들어온다 (요청을 한꺼번에 내면 창고 거리에 따라 뒤섞인다).
    - 가공 중에도 다음 제품 한 대분(ahead_items)까지는 미리 받아 둔다.
    - external_completion=True면 가공 완료를 시간이 아니라 complete(k) 호출(로봇이 실제로 체결을 끝냄)로 판단한다.
    - 완성 도어는 완성품 창고로, 다 쓴 나사 상자는 창고 C로 회수.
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
        self.external: dict[int, set[str]] = {}     # 셀 번호 → 웹이 공급을 지시하는 부품 종류
        self.hold_check = None      # 외부 작업 번호 → HOLD 여부 (웹 브리지가 넣어 줌)
        self.held_out = 0           # 보류 구역으로 나간 대수
        orch.bus.subscribe(self._on_event)

    # ---------- 외부(웹/MES) 연동 ----------
    def set_external(self, k: int, kinds) -> None:
        """셀 k의 해당 부품은 직접 요청하지 않고 inject()로 받는다 (JIS 순서는 그대로 지킨다)."""
        self.external[k] = set(kinds)

    def wants(self, k: int) -> str | None:
        return self.cells[k - 1].want

    def inject(self, k: int, kind: str, pickup: str, external_id: str, priority: int = 0) -> Task:
        c = self.cells[k - 1]
        if c.want != kind:
            raise ValueError(f"C{k}는 지금 {c.want}를 기다린다 ({kind} 아님)")
        t = self._new(kind, pickup, c.in_dock, self.p.due_supply, priority)
        t.external_id = external_id
        c.want = None
        c.seq_idx = (c.seq_idx + 1) % len(JIS_SEQUENCE)
        return t

    def warm_start(self, sets: int = 1) -> None:
        for c in self.cells:
            c.door += sets
            c.module += sets
            c.screws += sets

    def _new(self, kind, pickup, dropoff, due_in, priority=0) -> Task:
        self.k += 1
        t = Task(f"{kind[:2].upper()}{self.k:05d}", pickup, dropoff, created=self.o.now,
                 due=self.o.now + due_in, kind=kind, priority=priority)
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
            if t.external_id:
                c.ext_ready.append(t.external_id)
        elif t.kind == "screws":
            c.screws += 1
        elif t.kind == "finished":
            self.finished += 1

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
        """(순서가 어긋난 도착 수, 전체 도착 수). 기대 순서는 셀마다 도어 → 모듈 → 나사 반복."""
        bad = total = 0
        for c in self.cells:
            for i, k in enumerate(c.arrived):
                total += 1
                bad += k != JIS_SEQUENCE[i % len(JIS_SEQUENCE)]
        return bad, total

    def is_held(self, k: int) -> bool:
        """셀 k에서 지금 조립하려는 대수가 웹에서 HOLD(품번 불일치)됐는가."""
        c = self.cells[k - 1]
        return bool(c.ext_current and self.hold_check and self.hold_check(c.ext_current))

    def hold(self, k: int) -> bool:
        """HOLD된 대수: 체결하지 않고 빈 도어를 출구로 내보내 보류 구역(완성품 창고 옆)으로 보낸다."""
        c = self.cells[k - 1]
        if c.busy_until < 0:
            self.orphan_completions += 1
            return False
        self._finish(c, held=True)
        return True

    def _finish(self, c, held: bool = False) -> None:
        now = self.o.now
        c.busy_until = -1
        c.out_waiting += 1
        if held:
            c.held += 1
            self.o.bus.emit(now, "CELL_HOLD", cell=c.k, external_id=c.ext_current)
            c.ext_current = None
            self._new("hold", c.out_dock, self.rng.choice(self.fg_docks), self.p.due_finished, priority=1)
            return
        c.produced += 1
        self.o.bus.emit(now, "CELL_DONE", cell=c.k, external_id=c.ext_current)
        c.ext_current = None
        self._new("finished", c.out_dock, self.rng.choice(self.fg_docks), self.p.due_finished, priority=1)
        self._new("return", c.out_dock, self.rng.choice(self.wh["C"]), 600)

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
            # JIS 공급 요청
            have = c.door + c.module + c.screws
            inbound = self._inbound(c)
            limit = self.p.ahead_items + (0 if c.busy_until >= 0 else 0)
            if self.p.jis:
                if self.p.jis_gate == "loaded":     # 앞 운반이 아직 안 실렸으면 대기
                    blocking = [t for t in inbound if t.state in (TaskState.PENDING, TaskState.ASSIGNED)]
                elif self.p.jis_gate == "eta":      # 앞 운반이 곧 도착하면 다음 부품을 미리 요청
                    nxt = JIS_SEQUENCE[c.seq_idx]
                    lead = self._lead_sec(nxt, c.in_dock)
                    blocking = [t for t in inbound if self._remaining_sec(t) > lead]
                else:
                    blocking = inbound
                if not blocking and have + len(inbound) < limit:
                    kind = JIS_SEQUENCE[c.seq_idx]
                    if kind in self.external.get(c.k, ()):
                        c.want = kind               # 웹이 보내 줄 때까지 순서를 멈춘다
                    else:
                        self._new(kind, self.rng.choice(self.wh[SOURCE_WH[kind]]), c.in_dock, self.p.due_supply)
                        c.seq_idx = (c.seq_idx + 1) % len(JIS_SEQUENCE)
            else:                                   # 비교용: 세 가지를 한꺼번에 요청
                for kind in JIS_SEQUENCE:
                    cnt = getattr(c, {"blank": "door"}.get(kind, kind)) + sum(t.kind == kind for t in inbound)
                    if cnt < 1:
                        self._new(kind, self.rng.choice(self.wh[SOURCE_WH[kind]]), c.in_dock, self.p.due_supply)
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
                c.screws -= 1
                c.busy_until = float("inf") if self.external_completion else now + self.p.cycle_sec
                c.ext_current = c.ext_ready.pop(0) if c.ext_ready else None
                self.o.bus.emit(now, "CELL_START", cell=c.k, external_id=c.ext_current)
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
