"""지게차: 관제 명령을 받지 않는 유인 차량 (위치만 추적됨).

- 정해진 경유점을 왕복한다. 끝에서 잠시 멈춘다(적재/하역).
- 위치 추적(UWB/RTLS 가정): 지게차 근처의 AMR 도로 칸을 'FORKLIFT' 이름으로 점유한다.
  그 칸을 기다리는 AMR은 관제가 우회시키고, 이미 근처에 온 AMR은 안전 스캐너로 감속·정지한다.
- 지게차도 AMR이 이미 잡은 칸으로는 들어가지 않고 기다린다(양보).
"""
from __future__ import annotations

import math

from .graph import Layout
from .traffic import TrafficManager

FORKLIFT_ID = "FORKLIFT"


class Forklift:
    def __init__(self, layout: Layout, traffic: TrafficManager, waypoints: list[tuple[float, float]],
                 speed: float = 1.3, dwell: float = 8.0, reserve_r: float = 2.2, body_r: float = 1.6):
        self.layout, self.traffic = layout, traffic
        self.wp = waypoints
        self.i = 1
        self.dir = 1
        self.x, self.y = waypoints[0]
        self.yaw = 0.0
        self.speed, self.dwell, self.reserve_r, self.body_r = speed, dwell, reserve_r, body_r
        self.wait_until = 0.0
        self.held: set[str] = set()
        self.yielding = False
        self.road = [n for n, v in layout.nodes.items() if v.kind in ("lane", "junction")]

    def _near(self, x, y, r):
        return {n for n in self.road if math.hypot(self.layout.nodes[n].x - x, self.layout.nodes[n].y - y) < r}

    def update(self, now: float, dt: float) -> None:
        # 지금 위치 주변 칸 점유 갱신
        want = self._near(self.x, self.y, self.reserve_r)
        for n in list(self.held - want):
            self.traffic.release(FORKLIFT_ID, n)
            self.held.discard(n)
        if now < self.wait_until:
            return
        tx, ty = self.wp[self.i]
        dx, dy = tx - self.x, ty - self.y
        d = math.hypot(dx, dy)
        if d < 0.05:                       # 경유점 도착
            if self.i in (0, len(self.wp) - 1):
                self.wait_until = now + self.dwell
                self.dir = -self.dir
            self.i += self.dir
            return
        step = min(d, self.speed * dt)
        nx, ny = self.x + dx / d * step, self.y + dy / d * step
        # 다음 위치에서 필요한 칸을 잡을 수 있어야 움직인다 (AMR이 잡은 칸이면 양보)
        need = self._near(nx, ny, self.reserve_r) - self.held
        if any(not self.traffic.is_free(n, FORKLIFT_ID) for n in need):
            self.yielding = True
            return
        self.yielding = False
        for n in need:
            self.traffic.request(FORKLIFT_ID, n)
            self.traffic.waits_for.pop(FORKLIFT_ID, None)
            self.held.add(n)
        self.x, self.y = nx, ny
        self.yaw = math.atan2(dy, dx)

    def obstacle(self) -> tuple[float, float, float]:
        return self.x, self.y, self.body_r
