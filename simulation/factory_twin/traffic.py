"""교통 관제: 노드 예약 + 구역(zone) 예약 + 교착(deadlock) 감지.

규칙
1. 로봇은 다음 노드를 '예약'해야 그 간선으로 출발할 수 있다. 도착하면 이전 노드를 반납한다.
   이동 중에는 출발 노드와 도착 노드를 둘 다 잡고 있으므로 같은 간선에서 마주 오는 충돌이 없다.
2. 구역 예약(교착 '예방'): 단일 차선 통로처럼 묶인 노드들은 구역 단위로 한 대만 들어간다.
   OHT의 구간(segment) 블로킹과 같은 개념이다.
3. 교착 '감지': 예약에 실패한 로봇은 '누구를 기다리는지'(wait-for)를 남긴다.
   wait-for 그래프에 사이클이 생기면 교착이다. 해소는 오케스트레이터가 한다(우회/회피).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .graph import Layout


@dataclass
class TrafficManager:
    layout: Layout
    use_zones: bool = True
    node_owner: dict[str, str] = field(default_factory=dict)   # node -> robot
    zone_owner: dict[str, str] = field(default_factory=dict)   # zone -> robot
    waits_for: dict[str, str] = field(default_factory=dict)    # robot -> robot it is blocked by
    blocked_on: dict[str, str] = field(default_factory=dict)   # robot -> node it is blocked on

    # ---------- 예약 ----------
    def occupy_initial(self, robot: str, node: str) -> None:
        holder = self.node_owner.get(node)
        if holder and holder != robot:
            raise ValueError(f"{node} already occupied by {holder}")
        self.node_owner[node] = robot
        self._claim_zone(robot, node)

    def request(self, robot: str, node: str) -> bool:
        """robot이 node로 들어가도 되는지 묻고, 되면 예약한다."""
        holder = self.node_owner.get(node)
        if holder and holder != robot:
            return self._block(robot, node, holder)
        zone = self.layout.zone_of(node) if self.use_zones else None
        if zone:
            zholder = self.zone_owner.get(zone)
            if zholder and zholder != robot:
                return self._block(robot, node, zholder)
        self.node_owner[node] = robot
        if zone:
            self.zone_owner[zone] = robot
        self.waits_for.pop(robot, None)
        self.blocked_on.pop(robot, None)
        return True

    def release(self, robot: str, node: str) -> None:
        if self.node_owner.get(node) == robot:
            del self.node_owner[node]
        zone = self.layout.zone_of(node) if self.use_zones else None
        if zone and self.zone_owner.get(zone) == robot:
            # 구역 안에 아직 잡고 있는 노드가 있으면 구역은 유지
            if not any(self.node_owner.get(n) == robot for n in self.layout.zones[zone]):
                del self.zone_owner[zone]

    def release_all(self, robot: str, keep: str | None = None) -> None:
        for n in [n for n, r in self.node_owner.items() if r == robot and n != keep]:
            self.release(robot, n)
        self.waits_for.pop(robot, None)
        self.blocked_on.pop(robot, None)

    def held_by(self, robot: str) -> set[str]:
        return {n for n, r in self.node_owner.items() if r == robot}

    def is_free(self, node: str, for_robot: str | None = None) -> bool:
        h = self.node_owner.get(node)
        if h and h != for_robot:
            return False
        zone = self.layout.zone_of(node) if self.use_zones else None
        if zone:
            zh = self.zone_owner.get(zone)
            if zh and zh != for_robot:
                return False
        return True

    # ---------- 교착 감지 ----------
    def find_deadlock(self) -> list[str] | None:
        """wait-for 그래프에서 사이클을 찾아 그 로봇들을 돌려준다. 없으면 None."""
        for start in self.waits_for:
            seen: list[str] = []
            cur = start
            while cur in self.waits_for and cur not in seen:
                seen.append(cur)
                cur = self.waits_for[cur]
            if cur in seen:
                return seen[seen.index(cur):]
        return None

    # ---------- 내부 ----------
    def _block(self, robot: str, node: str, holder: str) -> bool:
        self.waits_for[robot] = holder
        self.blocked_on[robot] = node
        return False

    def _claim_zone(self, robot: str, node: str) -> None:
        zone = self.layout.zone_of(node) if self.use_zones else None
        if zone:
            self.zone_owner[zone] = robot
