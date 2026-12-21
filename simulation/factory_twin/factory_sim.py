"""공장 규모 시나리오 (가짜 AMR): 레이아웃 생성 → 생산 흐름 → 관제 → KPI."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

from .dispatcher import TaskState
from .events import EventBus, EventLog
from .fleet import FakeAMR
from .graph import Layout
from .interlock import Station
from .orchestrator import Config, Orchestrator
from .production import ParallelParams, ParallelProduction, Production, ProductionParams
from .supply import TaktParams, TaktProduction

FACTORY_LAYOUT = Path(__file__).resolve().parent.parent / "layouts" / "factory5.json"


@dataclass
class FactoryScenario:
    n_amr: int = 20
    duration_sec: float = 3600.0
    seed: int = 0
    dt: float = 0.1
    layout_path: Path = FACTORY_LAYOUT
    cfg: Config = field(default_factory=lambda: Config(speed=1.0))
    params: ProductionParams = field(default_factory=ProductionParams)
    mode: str = "parallel"          # parallel: 병렬 셀 + JIS / serial: 직렬 라인 (비교용) / takt: 2차 실험 (supply.py)
    parallel: ParallelParams = field(default_factory=ParallelParams)
    takt: TaktParams = field(default_factory=TaktParams)


def start_nodes(layout: Layout, n: int) -> list[str]:
    spots = layout.nodes_of_kind("park") + layout.nodes_of_kind("charger")
    if n > len(spots):
        raise ValueError(f"start spots {len(spots)} < AMR {n}")
    return spots[:n]


def build_factory(sc: FactoryScenario, robot_factory=None):
    layout = Layout.load(sc.layout_path)
    rng = random.Random(sc.seed)
    starts = start_nodes(layout, sc.n_amr)
    if robot_factory is None:
        robots = [FakeAMR(f"AMR{i + 1:02d}", layout, n, speed=sc.cfg.speed) for i, n in enumerate(starts)]
    else:
        robots = robot_factory(layout, starts)
    stations = [Station(sid, sid, transfer_sec=v.get("transfer_sec", 12.0), rng=random.Random(sc.seed + 7))
                for sid, v in layout.stations.items()]
    bus = EventBus()
    log = EventLog(":memory:", run_id=f"factory-n{sc.n_amr}-s{sc.seed}")
    bus.subscribe(log)
    orch = Orchestrator(layout, robots, stations, sc.cfg, bus)
    if sc.mode == "takt":
        prod = TaktProduction(orch, rng, sc.takt)
    elif sc.mode == "parallel":
        prod = ParallelProduction(orch, rng, sc.parallel)
    else:
        prod = Production(orch, rng, sc.params)
    return orch, prod, log


def run_factory(sc: FactoryScenario) -> dict:
    orch, prod, log = build_factory(sc)
    for _ in range(int(sc.duration_sec / sc.dt)):
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    return factory_kpis(orch, prod, log, sc)


def factory_kpis(orch, prod, log, sc) -> dict:
    T = orch.now
    done = [t for t in orch.tasks if t.state == TaskState.DONE]
    by_kind = {}
    for t in done:
        by_kind[t.kind] = by_kind.get(t.kind, 0) + 1
    lead = [t.times["done"] - t.created for t in done]
    urgent = [t for t in done if t.priority >= 2]
    r = prod.report()
    return {
        "amr": sc.n_amr,
        "finished_per_h": r["finished_per_h"],
        "moves_per_h": round(len(done) / T * 3600, 1),
        "avg_lead_s": round(sum(lead) / len(lead), 1) if lead else None,
        "on_time_pct": round(100 * sum(t.times["done"] <= t.due for t in done) / len(done), 1) if done else None,
        "urgent_on_time_pct": round(100 * sum(t.times["done"] <= t.due for t in urgent) / len(urgent), 1) if urgent else None,
        "amr_util_pct": round(100 * sum(a.busy_time for a in orch.agents.values()) / (T * len(orch.agents)), 1),
        "backlog": sum(t.state == TaskState.PENDING for t in orch.tasks),
        "deadlocks": orch.deadlocks,
        "charges": sum(a.charges for a in orch.agents.values()),
        "by_kind": by_kind,
        "cells": r["cells"],
    }
