"""IsaacAMR: fleet.Robot 인터페이스를 Isaac Sim iw_hub(차동 구동)로 구현한다.

오케스트레이터는 goto(옆 노드) / arrived() / finish_hop()만 쓴다. 실제 바퀴 속도는 매 물리 스텝 control()이 계산한다.

부드러운 주행
  노드에 가까워지면 오케스트레이터가 다음 칸을 미리 예약해 preview()로 알려준다.
  다음 칸이 있으면 감속·정지 없이 두 칸 사이를 곡선으로 이어 달린다(목표점을 다음 칸 쪽으로 미리 당김).

안전 스캐너 (실제 AMR의 안전 레이저 스캐너 보호 필드를 흉내)
  진행 방향 앞쪽 직사각형: 감속 영역 slow_len, 정지 영역 stop_len, 폭 = 차폭 + 여유.
  장애물(다른 AMR, 지게차, 사람)이 들어오면 감속하거나 정지한다. 관제(노드 예약)와 별개로 동작하는 마지막 안전장치.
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
    def __init__(self, rid: str, layout: Layout, node: str, art, v_max: float = 1.0, w_max: float = 1.4,
                 arrive_tol: float = 0.12, pass_tol: float = 0.45,
                 stop_len: float = 1.2, slow_len: float = 2.6, half_width: float = 0.45, body_front: float = 0.75):
        self.id, self.layout, self.node, self.art = rid, layout, node, art
        # art가 관절(Articulation)이 없는 프림이면 운동학 모드: 차동구동 식으로 자세를 직접 적분해 놓는다
        self.kinematic = not hasattr(art, "dof_names")
        self.v_max, self.w_max, self.tol, self.pass_tol = v_max, w_max, arrive_tol, pass_tol
        self.stop_len, self.slow_len, self.half_w, self.front = stop_len, slow_len, half_width, body_front
        self.target: str | None = None
        self.next_target: str | None = None
        self.broken = False
        if not self.kinematic:
            names = list(art.dof_names)
            self._wl, self._wr = names.index("left_wheel_joint"), names.index("right_wheel_joint")
        self._pose = (0.0, 0.0, 0.0)
        self._v = 0.0
        self.travel_m = 0.0
        self.safety = "clear"          # clear | slow | stop
        self.stop_time = 0.0            # 연속 정지 시간 (스캐너)
        self.safety_stops = 0
        self.obstacles = lambda me: []  # 장애물 제공 함수: [(x, y, r), ...]

    # ---------- fleet.Robot ----------
    def goto(self, node: str) -> None:
        assert node in self.layout.adj[self.node], f"{self.node}->{node} is not an edge"
        self.target = node

    def preview(self, node: str) -> None:
        """다음 칸이 예약됐음을 미리 알림 → 멈추지 않고 이어 달린다."""
        self.next_target = node

    def dist_to_target(self) -> float:
        if self.target is None:
            return 0.0
        t = self.layout.nodes[self.target]
        return math.hypot(t.x - self._pose[0], t.y - self._pose[1])

    def moving(self) -> bool:
        return self.target is not None

    def arrived(self) -> bool:
        if self.target is None:
            return False
        d = self.dist_to_target()
        if not self.next_target:
            return d < self.tol
        if d < self.pass_tol:
            return True
        # 곡선으로 모서리를 돌다 노드를 지나쳤으면 통과로 본다 (다음 칸이 노드보다 더 가까움)
        t, n2 = self.layout.nodes[self.target], self.layout.nodes[self.next_target]
        x, y, _ = self._pose
        return d < 1.6 and math.hypot(n2.x - x, n2.y - y) < math.hypot(n2.x - t.x, n2.y - t.y)

    def finish_hop(self) -> str:
        prev, self.node = self.node, self.target
        self.target, self.next_target = self.next_target, None
        return prev

    def step(self, dt: float) -> None:      # 실제 이동은 control()이 물리 스텝마다 처리
        pass

    def position(self) -> tuple[float, float]:
        return self._pose[0], self._pose[1]

    def heading(self) -> float:
        return self._pose[2]

    # ---------- 물리 스텝마다 ----------
    def sense(self) -> None:
        if self.kinematic and self._pose != (0.0, 0.0, 0.0):
            return                                    # 운동학 모드: 자세는 control()이 직접 갱신
        p, q = self.art.get_world_pose()
        if not np.all(np.isfinite(p)) or not np.all(np.isfinite(q)) or float(np.dot(q, q)) < 1e-9:
            return                                    # 물리 값이 잠깐 비정상이면 직전 자세 유지
        old = self._pose
        self._pose = (float(p[0]), float(p[1]), yaw_of(q))
        if old != (0.0, 0.0, 0.0):
            self.travel_m += math.hypot(self._pose[0] - old[0], self._pose[1] - old[1])

    def _scan(self) -> str:
        x, y, th = self._pose
        c, s = math.cos(th), math.sin(th)
        state = "clear"
        for ox, oy, r in self.obstacles(self):
            dx, dy = ox - x, oy - y
            fx, fy = dx * c + dy * s, -dx * s + dy * c          # 로봇 좌표계 (앞=+x)
            if fx < 0 or abs(fy) > self.half_w + r:
                continue
            gap = fx - self.front - r
            if gap < self.stop_len:
                return "stop"
            if gap < self.slow_len:
                state = "slow"
        return state

    def control(self, dt: float) -> None:
        from isaacsim.core.utils.types import ArticulationAction

        v = w = 0.0
        prev_safety = self.safety
        if self.target is not None and not self.broken:
            t = self.layout.nodes[self.target]
            x, y, th = self._pose
            dist = math.hypot(t.x - x, t.y - y)
            ax, ay = t.x, t.y
            if self.next_target and dist < 1.4:               # 다음 칸 쪽으로 목표점을 당겨 곡선 주행
                n2 = self.layout.nodes[self.next_target]
                f = 0.65 * (1 - dist / 1.4)
                ax, ay = t.x + (n2.x - t.x) * f, t.y + (n2.y - t.y) * f
            err = wrap(math.atan2(ay - y, ax - x) - th)
            if abs(err) > 1.2:                                 # 크게 꺾일 때만 제자리 회전
                w = float(np.clip(2.2 * err, -self.w_max, self.w_max))
            else:
                v_cmd = self.v_max * max(0.15, math.cos(err)) ** 2
                if not self.next_target:                       # 마지막 칸이면 감속
                    v_cmd = min(v_cmd, max(0.12, 0.9 * dist))
                self.safety = self._scan()
                if self.safety == "stop":
                    v_cmd = 0.0
                elif self.safety == "slow":
                    v_cmd = min(v_cmd, 0.3)
                v = v_cmd
                w = float(np.clip(2.6 * err, -self.w_max, self.w_max))
        else:
            self.safety = "clear"
        # 가감속 제한 (가속 0.8 m/s², 감속 2.0 m/s²)
        dv = v - self._v
        self._v += float(np.clip(dv, -2.0 * dt, 0.8 * dt))
        if self.safety == "stop":
            self.stop_time += dt
            if prev_safety != "stop":
                self.safety_stops += 1
        else:
            self.stop_time = 0.0
        if self.kinematic:
            # 차동구동 운동학: 바퀴 접촉 물리 없이 (v, w)를 적분 → 흔들림 없음, 물리 비용 0
            x, y, th = self._pose
            th2 = th + w * dt
            x += self._v * math.cos((th + th2) / 2) * dt
            y += self._v * math.sin((th + th2) / 2) * dt
            self.travel_m += abs(self._v) * dt
            self._pose = (x, y, wrap(th2))
            self.art.set_world_pose(position=np.array([x, y, 0.0]),
                                    orientation=np.array([math.cos(th2 / 2), 0.0, 0.0, math.sin(th2 / 2)]))
            return
        vel = np.zeros(self.art.num_dof)
        vel[self._wl] = (self._v - w * TRACK_WIDTH / 2) / WHEEL_RADIUS
        vel[self._wr] = (self._v + w * TRACK_WIDTH / 2) / WHEEL_RADIUS
        self.art.apply_action(ArticulationAction(joint_velocities=vel))
