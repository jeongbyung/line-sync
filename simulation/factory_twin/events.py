"""이벤트 버스와 KPI 기록.

오케스트레이터가 내는 이벤트(DISPATCHED, AMR_ARRIVED, HANDOVER_DONE, DEADLOCK, ALARM ...)를
구독자에게 뿌린다. KPI 기록기는 SQLite에 이벤트를 쌓고 지표를 계산한다.
상위 시스템(웹/MES) 연동도 같은 이벤트를 구독하는 방식으로 붙인다.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Callable

Event = dict
Subscriber = Callable[[Event], None]


@dataclass
class EventBus:
    subs: list[Subscriber] = field(default_factory=list)

    def subscribe(self, fn: Subscriber) -> None:
        self.subs.append(fn)

    def emit(self, t: float, type_: str, **kw) -> None:
        ev = {"t": round(t, 2), "type": type_, **kw}
        for s in self.subs:
            s(ev)


class EventLog:
    """이벤트를 SQLite(기본은 메모리)에 저장."""

    def __init__(self, path: str = ":memory:", run_id: str = "run"):
        self.db = sqlite3.connect(path)
        self.run_id = run_id
        self.db.execute("CREATE TABLE IF NOT EXISTS events (run TEXT, t REAL, type TEXT, robot TEXT, task TEXT, data TEXT)")
        self.counts: dict[str, int] = {}

    def __call__(self, ev: Event) -> None:
        self.counts[ev["type"]] = self.counts.get(ev["type"], 0) + 1
        rest = {k: v for k, v in ev.items() if k not in ("t", "type", "robot", "task")}
        self.db.execute("INSERT INTO events VALUES (?,?,?,?,?,?)",
                        (self.run_id, ev["t"], ev["type"], ev.get("robot"), ev.get("task"), json.dumps(rest)))

    def commit(self) -> None:
        self.db.commit()
