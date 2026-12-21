"""IsaacAMR: fleet.Robot 인터페이스를 Isaac Sim iw_hub(차동 구동)로 구현한다.

오케스트레이터는 goto(옆 노드) / arrived() / finish_hop()만 쓴다.
실제 바퀴 속도는 매 물리 스텝 control()이 계산한다.
  - 목표 방향과 차이가 크면 제자리 회전
  - 아니면 직진하면서 방향 보정, 목표 근처에서 감속
"""
from __future__ import annotations

import math

import numpy as np

from ..graph import Layout

WHEEL_RADIUS = 0.0795   # 실측 (feasibility/08_calib_iwhub.py)
TRACK_WIDTH = 0.6245


def yaw_of(q) -> float:
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class IsaacAMR:
    def __init__(self, rid: str, layout: Layout, node: str, art, v_max: float = 0.8, w_max: float = 1.2,
                 arrive_tol: float = 0.10):
        from isaacsim.core.utils.types import ArticulationAction  # noqa: F401  (Isaac 환경 확인용)

        self.id, self.layout, self.node, self.art = rid, layout, node, art
        self.v_max, self.w_max, self.tol = v_max, w_max, arrive_tol
        self.target: str | None = None
        self.broken = False
        names = list(art.dof_names)
        self._wl, self._wr = names.index("left_wheel_joint"), names.index("right_wheel_joint")
        self._pose = (0.0, 0.0, 0.0)
        self.travel_m = 0.0

    # ---------- fleet.Robot ----------
    def goto(self, node: str) -> None:
        assert node in self.layout.adj[self.node], f"{self.node}->{node} is not an edge"
        self.target = node

    def moving(self) -> bool:
        return self.target is not None

    def arrived(self) -> bool:
        if self.target is None:
            return False
        t = self.layout.nodes[self.target]
        x, y, _ = self._pose
        return math.hypot(t.x - x, t.y - y) < self.tol

    def finish_hop(self) -> str:
        prev, self.node, self.target = self.node, self.target, None
        return prev

    def step(self, dt: float) -> None:      # 실제 이동은 control()이 물리 스텝마다 처리
        pass

    def position(self) -> tuple[float, float]:
        return self._pose[0], self._pose[1]

    def heading(self) -> float:
        return self._pose[2]

    # ---------- 물리 스텝마다 ----------
    def sense(self) -> None:
        p, q = self.art.get_world_pose()
        old = self._pose
        self._pose = (float(p[0]), float(p[1]), yaw_of(q))
        self.travel_m += math.hypot(self._pose[0] - old[0], self._pose[1] - old[1]) if old != (0.0, 0.0, 0.0) else 0.0

    def control(self) -> None:
        from isaacsim.core.utils.types import ArticulationAction

        v = w = 0.0
        if self.target is not None and not self.broken:
            t = self.layout.nodes[self.target]
            x, y, th = self._pose
            dx, dy = t.x - x, t.y - y
            dist = math.hypot(dx, dy)
            err = wrap(math.atan2(dy, dx) - th)
            if dist < self.tol:
                v = w = 0.0
            elif abs(err) > 0.35:                       # 제자리 회전
                w = float(np.clip(2.0 * err, -self.w_max, self.w_max))
            else:                                        # 직진 + 방향 보정, 목표 근처 감속
                v = min(self.v_max, max(0.15, 0.9 * dist))
                w = float(np.clip(2.5 * err, -self.w_max, self.w_max))
        vel = np.zeros(self.art.num_dof)
        vel[self._wl] = (v - w * TRACK_WIDTH / 2) / WHEEL_RADIUS
        vel[self._wr] = (v + w * TRACK_WIDTH / 2) / WHEEL_RADIUS
        self.art.apply_action(ArticulationAction(joint_velocities=vel))
