"""경로 그래프: 노드(정지 가능 지점)와 간선(주행 차선). 실제 AGV/OHT처럼 정해진 경로 위로만 다닌다."""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Node:
    id: str
    x: float
    y: float
    kind: str


@dataclass
class Layout:
    name: str
    nodes: dict[str, Node]
    adj: dict[str, dict[str, float]]          # node -> {neighbor: length_m}
    zones: dict[str, frozenset[str]] = field(default_factory=dict)
    stations: dict[str, dict] = field(default_factory=dict)
    raw: dict = field(default_factory=dict)        # 원본 JSON (factory 메타데이터 등)

    # ---- 로딩 ----
    @classmethod
    def load(cls, path: str | Path) -> "Layout":
        d = json.loads(Path(path).read_text())
        nodes = {k: Node(k, v["pos"][0], v["pos"][1], v.get("kind", "lane")) for k, v in d["nodes"].items()}
        adj: dict[str, dict[str, float]] = {k: {} for k in nodes}
        for a, b in d["edges"]:                       # 양방향
            dist = math.dist((nodes[a].x, nodes[a].y), (nodes[b].x, nodes[b].y))
            adj[a][b] = dist
            adj[b][a] = dist
        for a, b in d.get("oneway", []):              # 일방통행 a -> b
            adj[a][b] = math.dist((nodes[a].x, nodes[a].y), (nodes[b].x, nodes[b].y))
        zones = {k: frozenset(v) for k, v in d.get("zones", {}).items()}
        return cls(d["name"], nodes, adj, zones, d.get("stations", {}), d)

    # ---- 질의 ----
    def nodes_of_kind(self, kind: str) -> list[str]:
        return [n for n, v in self.nodes.items() if v.kind == kind]

    def zone_of(self, node: str) -> str | None:
        for z, members in self.zones.items():
            if node in members:
                return z
        return None

    def path_length(self, path: list[str]) -> float:
        return sum(self.adj[a][b] for a, b in zip(path, path[1:]))

    def shortest_path(self, start: str, goal: str, blocked: set[str] | frozenset[str] = frozenset()) -> list[str] | None:
        """다익스트라. blocked 노드는 지나가지 않는다(출발·도착 노드는 예외)."""
        if start == goal:
            return [start]
        dist = {start: 0.0}
        prev: dict[str, str] = {}
        pq = [(0.0, start)]
        while pq:
            d, u = heapq.heappop(pq)
            if u == goal:
                break
            if d > dist.get(u, math.inf):
                continue
            for v, w in self.adj[u].items():
                if v in blocked and v != goal:
                    continue
                nd = d + w
                if nd < dist.get(v, math.inf):
                    dist[v], prev[v] = nd, u
                    heapq.heappush(pq, (nd, v))
        if goal not in dist:
            return None
        path = [goal]
        while path[-1] != start:
            path.append(prev[path[-1]])
        return path[::-1]
