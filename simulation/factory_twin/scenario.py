"""시나리오 실행: 작업 요청을 포아송 과정으로 만들고, 오케스트레이터를 돌린 뒤 KPI를 계산한다."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

from .dispatcher import Task, TaskState
from .events import EventBus, EventLog
from .fleet import FakeAMR
from .graph import Layout
from .interlock import Station
from .orchestrator import Config, Orchestrator

DEFAULT_LAYOUT = Path(__file__).resolve().parent.parent / "layouts" / "cell.json"


@dataclass
class Scenario:
    n_amr: int = 2
    duration_sec: float = 3600.0
    tasks_per_hour: float = 60.0
    due_slack_sec: float = 240.0
    seed: int = 0
    dt: float = 0.1
    pick_fail_prob: float = 0.0
    faults: list[tuple[float, int, float]] = field(default_factory=list)  # (시각, AMR 번호, 고장 시간)
    cfg: Config = field(default_factory=Config)
    layout_path: Path = DEFAULT_LAYOUT
    db_path: str = ":memory:"


def build(sc: Scenario) -> tuple[Orchestrator, EventLog]:
    layout = Layout.load(sc.layout_path)
    rng = random.Random(sc.seed)
    parks = layout.nodes_of_kind("park")
    if sc.n_amr > len(parks):
        raise ValueError(f"park nodes {len(parks)} < AMR {sc.n_amr}")
    robots = [FakeAMR(f"AMR{i + 1}", layout, parks[i], speed=sc.cfg.speed) for i in range(sc.n_amr)]
    stations = [Station(sid, sid, transfer_sec=v.get("transfer_sec", 12.0), pick_fail_prob=sc.pick_fail_prob,
                        rng=random.Random(sc.seed + 1)) for sid, v in layout.stations.items()]
    bus = EventBus()
    log = EventLog(sc.db_path, run_id=f"n{sc.n_amr}-{sc.cfg.task_rule}-{sc.cfg.robot_rule}-s{sc.seed}")
    bus.subscribe(log)
    orch = Orchestrator(layout, robots, stations, sc.cfg, bus)
    orch._rng = rng
    return orch, log


def run(sc: Scenario) -> dict:
    orch, log = build(sc)
    rng = orch._rng
    pickups = orch.layout.nodes_of_kind("pickup")
    station = next(iter(orch.stations))
    next_arrival = rng.expovariate(sc.tasks_per_hour / 3600.0)
    faults = sorted(sc.faults)
    k = 0
    steps = int(sc.duration_sec / sc.dt)
    for _ in range(steps):
        while orch.now >= next_arrival:
            k += 1
            orch.submit(Task(f"T{k:04d}", rng.choice(pickups), station, created=orch.now,
                             due=orch.now + sc.due_slack_sec))
            next_arrival += rng.expovariate(sc.tasks_per_hour / 3600.0)
        while faults and orch.now >= faults[0][0]:
            _, idx, dur = faults.pop(0)
            orch.break_robot(f"AMR{idx}", dur)
        orch.tick(sc.dt)
    log.commit()
    return kpis(orch, log, sc)


def kpis(orch: Orchestrator, log: EventLog, sc: Scenario) -> dict:
    done = [t for t in orch.tasks if t.state == TaskState.DONE]
    T = orch.now
    lead = [t.times["done"] - t.created for t in done]
    stn = next(iter(orch.stations.values()))
    return {
        "layout": orch.layout.name,
        "amr": sc.n_amr,
        "rule": f"{sc.cfg.task_rule}/{sc.cfg.robot_rule}",
        "zones": sc.cfg.use_zones,
        "buffer": sc.cfg.station_buffer,
        "created": len(orch.tasks),
        "done": len(done),
        "throughput_per_h": round(len(done) / T * 3600, 1),
        "avg_lead_s": round(sum(lead) / len(lead), 1) if lead else None,
        "on_time_pct": round(100 * sum(t.times["done"] <= t.due for t in done) / len(done), 1) if done else None,
        "avg_wait_s": round(sum(t.wait_sec for t in done) / len(done), 1) if done else None,
        "amr_util_pct": round(100 * sum(a.busy_time for a in orch.agents.values()) / (T * len(orch.agents)), 1),
        "station_util_pct": round(100 * stn.busy_time / T, 1),
        "backlog": sum(t.state != TaskState.DONE for t in orch.tasks),
        "deadlocks": orch.deadlocks,
        "alarms": stn.alarms,
    }
