"""작업 배정: 어떤 작업을(task 선택 규칙) 어떤 AMR에(robot 선택 규칙) 줄지.

task 규칙
- fifo : 먼저 들어온 요청부터
- edd  : 납기(due)가 가장 급한 요청부터 (Earliest Due Date)
robot 규칙
- nearest : 픽업 지점까지 경로 거리가 가장 짧은 빈 AMR
- first   : 아무 빈 AMR (기준선)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .graph import Layout


class TaskState(str, Enum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    LOADED = "LOADED"
    AT_STATION = "AT_STATION"
    DONE = "DONE"


@dataclass
class Task:
    id: str
    pickup: str
    dropoff: str
    created: float
    due: float
    state: TaskState = TaskState.PENDING
    robot: str | None = None
    times: dict[str, float] = field(default_factory=dict)
    wait_sec: float = 0.0      # 교통 대기로 잃은 시간
    external_id: str | None = None   # 상위 시스템(MES/웹)의 작업 번호
    kind: str = "supply"             # supply | semi | return | finished
    priority: int = 0                # 1 = 긴급
    vehicle: str | None = None       # 이 부품이 들어갈 차량 번호 (도어는 뗀 차로 돌아가야 한다)
    car_type: str | None = None      # 차종 A | B


@dataclass
class Dispatcher:
    layout: Layout
    task_rule: str = "edd"
    robot_rule: str = "nearest"

    def assign(self, pending: list[Task], idle: dict[str, str]) -> list[tuple[Task, str]]:
        """idle: {robot_id: 현재 노드}. 반환: [(task, robot_id)]"""
        if self.task_rule == "edd":
            order = sorted(pending, key=lambda t: (-t.priority, t.due, t.created))
        else:
            order = sorted(pending, key=lambda t: (-t.priority, t.created))
        free = dict(idle)
        out = []
        for t in order:
            if not free:
                break
            if self.robot_rule == "nearest":
                def dist(r):
                    p = self.layout.shortest_path(free[r], t.pickup)
                    return self.layout.path_length(p) if p else float("inf")
                r = min(free, key=lambda r: (dist(r), r))
            else:
                r = sorted(free)[0]
            out.append((t, r))
            del free[r]
        return out
