"""로봇 인터페이스와 가짜 AMR.

오케스트레이터는 로봇에게 '인접 노드 하나로 가라'(goto)만 명령하고, 도착(arrived)만 확인한다.
Isaac Sim AMR도 같은 메서드만 구현하면 관제 로직을 그대로 쓴다.
"""
from __future__ import annotations

import math
from typing import Protocol

from .graph import Layout


class Robot(Protocol):
    id: str
    node: str                 # 마지막으로 도착한 노드

    def goto(self, node: str) -> None: ...
    def moving(self) -> bool: ...
    def arrived(self) -> bool: ...
    def step(self, dt: float) -> None: ...
    def position(self) -> tuple[float, float]: ...


class FakeAMR:
    """간선 위를 일정 속도로 움직이는 운동학 모델 (물리 없음)."""

    def __init__(self, rid: str, layout: Layout, node: str, speed: float = 1.0):
        self.id, self.layout, self.node, self.speed = rid, layout, node, speed
        n = layout.nodes[node]
        self.x, self.y = n.x, n.y
        self.target: str | None = None
        self.broken = False

    def goto(self, node: str) -> None:
        assert node in self.layout.adj[self.node], f"{self.node}->{node} is not an edge"
        self.target = node

    def moving(self) -> bool:
        return self.target is not None

    def arrived(self) -> bool:
        if self.target is None:
            return False
        t = self.layout.nodes[self.target]
        return math.dist((self.x, self.y), (t.x, t.y)) < 1e-6

    def finish_hop(self) -> str:
        prev, self.node, self.target = self.node, self.target, None
        return prev

    def step(self, dt: float) -> None:
        if self.target is None or self.broken:
            return
        t = self.layout.nodes[self.target]
        dx, dy = t.x - self.x, t.y - self.y
        d = math.hypot(dx, dy)
        move = self.speed * dt
        if d <= move:
            self.x, self.y = t.x, t.y
        else:
            self.x += dx / d * move
            self.y += dy / d * move

    def position(self) -> tuple[float, float]:
        return self.x, self.y
