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
