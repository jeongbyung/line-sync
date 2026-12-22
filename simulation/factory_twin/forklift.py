"""지게차: 관제 명령을 받지 않는 유인 차량 (위치만 추적됨).

- 정해진 경유점을 왕복한다. 끝에서 잠시 멈춘다(적재/하역).
- 위치 추적(UWB/RTLS 가정): 지게차 근처의 AMR 도로 칸을 'FORKLIFT' 이름으로 점유한다.
  그 칸을 기다리는 AMR은 관제가 우회시키고, 이미 근처에 온 AMR은 안전 스캐너로 감속·정지한다.
- 지게차도 AMR이 이미 잡은 칸으로는 들어가지 않고 기다린다(양보).
- 그런데 그 AMR이 스캐너로 지게차를 보고 멈춰 있으면 서로 기다리며 영원히 멈춘다.
  그래서 patience초 넘게 막히면 운전자처럼 온 길로 back_m만큼 물러나 길을 터 주고, 칸이 비면 다시 간다.
"""
from __future__ import annotations

import math

from .graph import Layout
from .traffic import TrafficManager

FORKLIFT_ID = "FORKLIFT"


class Forklift:
    def __init__(self, layout: Layout, traffic: TrafficManager, waypoints: list[tuple[float, float]],
                 speed: float = 1.3, dwell: float = 8.0, reserve_r: float = 2.2, body_r: float = 1.6,
                 patience: float = 4.0, back_m: float = 4.0):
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
        self.patience, self.back_m = patience, back_m
        self.blocked_sec = 0.0            # 이어서 양보한 시간
        self.back_left = 0.0              # 더 물러날 거리
        self.blocked_by: set[str] = set() # 물러나게 만든 칸 (비면 다시 간다)
        self.backoffs = 0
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
        if self.back_left > 0:                 # 물러나는 중 (후진이라 방향은 그대로)
            self._back(dt)
            return
        if self.blocked_by:                    # 물러난 자리에서 길이 빌 때까지 대기
            if any(not self.traffic.is_free(n, FORKLIFT_ID) for n in self.blocked_by):
                return
            self.blocked_by = set()
        tx, ty = self.wp[self.i]
        d = math.hypot(tx - self.x, ty - self.y)
        if d < 0.05:                       # 경유점 도착
            if self.i in (0, len(self.wp) - 1):
                self.wait_until = now + self.dwell
                self.dir = -self.dir
            self.i += self.dir
            return
        yaw = math.atan2(ty - self.y, tx - self.x)
        blocked = self._move(tx, ty, dt)
        self.yielding = bool(blocked)
        if not blocked:
            self.blocked_sec = 0.0
            self.yaw = yaw
            return
        self.blocked_sec += dt
        if self.blocked_sec >= self.patience:
            self.blocked_sec, self.back_left, self.blocked_by = 0.0, self.back_m, blocked
            self.backoffs += 1

    def _back(self, dt: float) -> None:
        bx, by = self.wp[self.i - self.dir]    # 지나온 경유점 쪽으로
        d = math.hypot(bx - self.x, by - self.y)
        if d < 0.05 or self._move(bx, by, dt, self.back_left):   # 끝이거나 뒤도 막혔으면 거기서 멈춘다
            self.back_left = 0.0
            return
        self.back_left = max(0.0, self.back_left - self.speed * dt)

    def _move(self, tx, ty, dt, limit=float("inf")) -> set[str]:
        """(tx, ty) 쪽으로 한 걸음. 필요한 칸을 AMR이 잡고 있으면 움직이지 않고 막힌 칸을 돌려준다."""
        dx, dy = tx - self.x, ty - self.y
        d = math.hypot(dx, dy)
        step = min(d, limit, self.speed * dt)
        nx, ny = self.x + dx / d * step, self.y + dy / d * step
        need = self._near(nx, ny, self.reserve_r) - self.held
        blocked = {n for n in need if not self.traffic.is_free(n, FORKLIFT_ID)}
        if blocked:
            return blocked
        for n in need:
            self.traffic.request(FORKLIFT_ID, n)
            self.traffic.waits_for.pop(FORKLIFT_ID, None)
            self.held.add(n)
        self.x, self.y = nx, ny
        return set()

    def obstacle(self) -> tuple[float, float, float]:
        return self.x, self.y, self.body_r
