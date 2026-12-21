"""중앙 오케스트레이터: 배정 → 경로 계획 → 교통 예약 → 이동 → 인터록 → 복귀를 매 tick 진행한다.

각 AMR은 Agent 하나로 관리된다.
  IDLE → TO_PICKUP → LOADING → TO_DROPOFF → DOCKED(인터록) → TO_PARK → IDLE
교착이 감지되면 사이클 안의 로봇 하나를 골라 우회 경로로 바꾸거나 옆 노드로 비켜서게 한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .dispatcher import Dispatcher, Task, TaskState
from .events import EventBus
from .fleet import FakeAMR
from .graph import Layout
from .interlock import HS, Handshake, Station, Timeouts
from .traffic import TrafficManager


class Phase(str, Enum):
    IDLE = "IDLE"
    TO_PICKUP = "TO_PICKUP"
    LOADING = "LOADING"
    TO_DROPOFF = "TO_DROPOFF"
    DOCKED = "DOCKED"          # 스테이션 인터록 진행
    UNLOADING = "UNLOADING"    # 일반 도크(창고·완성품)에 내려놓는 중
    TO_PARK = "TO_PARK"
    TO_CHARGE = "TO_CHARGE"
    CHARGING = "CHARGING"




@dataclass
class Agent:
    robot: FakeAMR
    phase: Phase = Phase.IDLE
    task: Task | None = None
    goal: str | None = None
    route: list[str] = field(default_factory=list)   # 남은 노드 (현재 노드 제외)
    until: float = 0.0
    handshake: Handshake | None = None
    busy_time: float = 0.0
    wait_time: float = 0.0
    broken_until: float = 0.0
    evade_hold: float = 0.0      # 비켜선 뒤 기다릴 시간 (진동 방지)
    hold_until: float = 0.0
    battery: float = 100.0       # %
    charges: int = 0

    @property
    def id(self) -> str:
        return self.robot.id


@dataclass
class Config:
    load_sec: float = 5.0
    unload_sec: float = 5.0
    max_inbound: int = 3            # 한 도착 도크로 동시에 향할 수 있는 로봇 수
    battery_low: float = 30.0       # 이 아래로 떨어지면 작업을 받지 않고 충전하러 간다
    battery_full: float = 90.0
    drain_move: float = 0.06        # %/s (주행 중)
    drain_idle: float = 0.005       # %/s
    charge_rate: float = 0.5        # %/s
    speed: float = 1.0
    timeouts: Timeouts = field(default_factory=Timeouts)
    use_zones: bool = True
    station_buffer: bool = True   # 스테이션이 차 있으면 버퍼/픽업에서 대기 (접근 제어)
    task_rule: str = "edd"
    robot_rule: str = "nearest"
    load_delay: object = None     # 적재 때 더할 지연(초)을 뽑는 함수 () -> float (실측 변동 반영용)


class Orchestrator:
    def __init__(self, layout: Layout, robots: list[FakeAMR], stations: list[Station],
                 cfg: Config | None = None, bus: EventBus | None = None):
        self.layout, self.cfg = layout, cfg or Config()
        self.bus = bus or EventBus()
        self.traffic = TrafficManager(layout, use_zones=self.cfg.use_zones)
        self.dispatcher = Dispatcher(layout, self.cfg.task_rule, self.cfg.robot_rule)
        self.agents = {r.id: Agent(r) for r in robots}
        self.stations = {s.node: s for s in stations}
        self.tasks: list[Task] = []
        self.now = 0.0
        self.deadlocks = 0
        self._blocked_since: dict[str, float] = {}
        self.battery_on = bool(layout.nodes_of_kind("charger"))   # 충전소가 없는 레이아웃은 배터리 모델 끔
        for a in self.agents.values():
            self.traffic.occupy_initial(a.id, a.robot.node)

    # ================= 외부 API =================
    def submit(self, task: Task) -> None:
        self.tasks.append(task)
        self.bus.emit(self.now, "TASK_CREATED", task=task.id, pickup=task.pickup, due=task.due)

    def break_robot(self, rid: str, duration: float) -> None:
        """고장 주입: 해당 AMR이 duration 동안 멈춘다. 싣기 전 작업이면 다른 AMR에 다시 배정."""
        a = self.agents[rid]
        a.broken_until = self.now + duration
        a.robot.broken = True
        self.bus.emit(self.now, "ROBOT_FAULT", robot=rid, duration=duration)
        if a.task and a.task.state == TaskState.ASSIGNED:
            t = a.task
            t.state, t.robot = TaskState.PENDING, None
            a.task = None
            self.bus.emit(self.now, "TASK_REASSIGN", task=t.id, robot=rid)
            if a.phase in (Phase.TO_PICKUP, Phase.LOADING):   # 싣는 중 고장도 아직 안 실린 것
                a.phase = Phase.IDLE
                a.goal, a.route = None, []    # 목표가 남아 있으면 그 도크가 계속 '점유 중'으로 보인다

    def tick(self, dt: float) -> None:
        self.now += dt
        self._recover_faults()
        self._dispatch()
        for a in self.agents.values():
            self._step_agent(a, dt)
        self._resolve_blocking()
        self.check_invariants()

    # ================= 배정 =================
    def _dispatch(self) -> None:
        # 배터리가 낮은 대기 로봇은 충전하러 보낸다
        for a in self.agents.values():
            if a.phase in (Phase.IDLE, Phase.TO_PARK) and a.battery < self.cfg.battery_low and not a.robot.broken:
                self._send_to_charger(a)
        # 다른 로봇이 쓰고 있는 도크에서 집는 작업은 잠시 미룬다
        # - 같은 픽업 도크에는 한 대만 (한 라운드 안에서도)
        # - 이미 max_inbound대가 향하는 도착 도크로 가는 작업은 미룬다 (도크 앞 과밀 방지)
        inbound: dict[str, int] = {}
        for x in self.agents.values():
            if x.task and x.task.state in (TaskState.ASSIGNED, TaskState.LOADED):
                inbound[x.task.dropoff] = inbound.get(x.task.dropoff, 0) + 1
        pending, seen = [], set()
        for t in sorted((t for t in self.tasks if t.state == TaskState.PENDING), key=lambda t: (-t.priority, t.due)):
            if t.pickup in seen or self._claimed(t.pickup, None) or inbound.get(t.dropoff, 0) >= self.cfg.max_inbound:
                continue
            seen.add(t.pickup)
            pending.append(t)
        if not pending:
            return
        idle = {a.id: self._standing_node(a) for a in self.agents.values()
                if a.phase in (Phase.IDLE, Phase.TO_PARK) and not a.robot.broken
                and a.battery >= self.cfg.battery_low}
        for task, rid in self.dispatcher.assign(pending, idle):
            a = self.agents[rid]
            task.state, task.robot = TaskState.ASSIGNED, rid
            task.times["assigned"] = self.now
            a.task, a.phase = task, Phase.TO_PICKUP
            self._set_goal(a, task.pickup)
            eta = self._eta(a.robot.node, task.pickup) + self.cfg.load_sec + self._eta(task.pickup, task.dropoff)
            self.bus.emit(self.now, "DISPATCHED", robot=rid, task=task.id, external_id=task.external_id,
                          expected_travel_sec=round(eta, 1))

    def _eta(self, a: str, b: str) -> float:
        p = self.layout.shortest_path(a, b)
        return self.layout.path_length(p) / self.cfg.speed if p else float("inf")

    # ================= 에이전트 한 대 진행 =================
    def _step_agent(self, a: Agent, dt: float) -> None:
        r = a.robot
        if a.task is not None:
            a.busy_time += dt   # 작업을 들고 있는 시간 = 가동 시간
        if r.broken:
            return
        if not self.battery_on:
            pass
        elif a.phase == Phase.CHARGING:
            a.battery = min(100.0, a.battery + self.cfg.charge_rate * dt)
        else:
            a.battery = max(0.0, a.battery - (self.cfg.drain_move if r.moving() else self.cfg.drain_idle) * dt)

        # 1) 이동 중이면 진행, 도착하면 이전 노드 반납
        if r.moving():
            r.step(dt)
            self._lookahead(a)
            if r.arrived():
                prev = r.finish_hop()
                self.traffic.release(a.id, prev)
                if a.route and a.route[0] == r.node:
                    a.route.pop(0)
            return

        # 2) 목적지까지 남은 경로가 있으면 다음 노드 예약 시도
        if a.goal and r.node != a.goal:
            if not a.route and a.evade_hold > 0:      # 방금 비켜선 자리에 도착
                a.hold_until, a.evade_hold = self.now + a.evade_hold, 0.0
            if self.now < a.hold_until:
                a.wait_time += dt
                return
            if not a.route:
                self._replan(a)
            if a.route:
                nxt = a.route[0]
                if self.traffic.request(a.id, nxt):
                    r.goto(nxt)
                    r.step(dt)
                else:
                    a.wait_time += dt
                    if a.task:
                        a.task.wait_sec += dt
                    self._maybe_circulate(a, nxt)
            return

        # 3) 목적지에 도착한 상태: 단계별 처리
        self._on_goal(a)

    def _on_goal(self, a: Agent) -> None:
        t = a.task
        if a.phase == Phase.TO_PICKUP:
            extra = self.cfg.load_delay() if self.cfg.load_delay else 0.0
            a.phase, a.until = Phase.LOADING, self.now + self.cfg.load_sec + extra
            self.bus.emit(self.now, "PICKUP_ARRIVED", robot=a.id, task=t.id)
        elif a.phase == Phase.LOADING:
            if self.now >= a.until:
                t.state = TaskState.LOADED
                t.times["loaded"] = self.now
                self.bus.emit(self.now, "LOADED", robot=a.id, task=t.id, kind=t.kind, pickup=t.pickup)
                a.phase = Phase.TO_DROPOFF
                self._approach_station(a)
        elif a.phase == Phase.TO_DROPOFF and a.robot.node != t.dropoff:
            self._approach_station(a)          # 버퍼나 픽업에서 대기 중 → 스테이션이 비었는지 다시 확인
        elif a.phase == Phase.TO_DROPOFF:
            t.state = TaskState.AT_STATION
            t.times["at_station"] = self.now
            self.bus.emit(self.now, "AMR_ARRIVED", robot=a.id, task=t.id, external_id=t.external_id)
            if t.dropoff in self.stations:            # 로봇팔 스테이션 → 인터록 핸드셰이크
                a.phase = Phase.DOCKED
                a.handshake = Handshake(self.stations[t.dropoff], a.id, self.now, self.cfg.timeouts)
            else:                                     # 일반 도크 → 정해진 시간 동안 내려놓기
                a.phase, a.until = Phase.UNLOADING, self.now + self.cfg.unload_sec
        elif a.phase == Phase.UNLOADING:
            if self.now >= a.until:
                self._complete(a, "unload")
        elif a.phase == Phase.DOCKED:
            hs = a.handshake
            before = hs.state
            state = hs.step(self.now)
            if state == HS.ALARM and before != HS.ALARM:
                self.bus.emit(self.now, "ALARM", robot=a.id, task=t.id, reason=hs.alarm_reason)
            if state == HS.DONE:
                self._complete(a, "handshake")
        elif a.phase == Phase.TO_PARK:
            a.phase, a.goal = Phase.IDLE, None
        elif a.phase == Phase.TO_CHARGE:
            a.phase = Phase.CHARGING
            self.bus.emit(self.now, "CHARGE_START", robot=a.id, battery=round(a.battery, 1))
        elif a.phase == Phase.CHARGING:
            if a.battery >= self.cfg.battery_full:
                a.charges += 1
                self.bus.emit(self.now, "CHARGE_END", robot=a.id, battery=round(a.battery, 1))
                a.phase = Phase.IDLE
                self._send_to_park(a)

    def _complete(self, a: Agent, how: str) -> None:
        t = a.task
        t.state = TaskState.DONE
        t.times["done"] = self.now
        self.bus.emit(self.now, "HANDOVER_DONE", robot=a.id, task=t.id, external_id=t.external_id, how=how,
                      kind=t.kind, dropoff=t.dropoff, lead_sec=round(self.now - t.created, 1),
                      on_time=self.now <= t.due, wait_sec=round(t.wait_sec, 1))
        a.task, a.handshake = None, None
        if a.battery < self.cfg.battery_low:
            self._send_to_charger(a)
        else:
            self._send_to_park(a)

    def _send_to_charger(self, a: Agent) -> None:
        chargers = [n for n in self.layout.nodes_of_kind("charger") if not self._claimed(n, a)]
        if not chargers:
            if a.phase != Phase.TO_PARK and a.phase != Phase.IDLE:
                self._send_to_park(a)
            return
        best = min(chargers, key=lambda n: self._eta(self._standing_node(a), n))
        a.phase = Phase.TO_CHARGE
        self._set_goal(a, best)
        self.bus.emit(self.now, "TO_CHARGE", robot=a.id, battery=round(a.battery, 1), charger=best)

    # ================= 스테이션 접근 제어 =================
    def _claimed(self, node: str, a: Agent | None) -> bool:
        """다른 로봇이 node로 가는 중이거나 node에서 작업 중이면 True.
        작업을 마치고 떠나는 로봇은 점유로 치지 않는다(다음 로봇이 미리 출발할 수 있게)."""
        for x in self.agents.values():
            if x is a:
                continue
            if x.goal == node or x.robot.target == node:
                return True
            if x.robot.node == node and x.phase in (Phase.DOCKED, Phase.LOADING, Phase.IDLE,
                                                    Phase.UNLOADING, Phase.CHARGING):
                return True
        return False

    def _approach_station(self, a: Agent) -> None:
        st = a.task.dropoff
        if not self.cfg.station_buffer or not self._claimed(st, a):
            if a.goal != st:
                self._set_goal(a, st)
            return
        buf = self.layout.stations.get(st, {}).get("buffer_node")
        if buf and (a.robot.node == buf or not self._claimed(buf, a)):
            if a.goal != buf:
                self._set_goal(a, buf)
                self.bus.emit(self.now, "QUEUED_AT_BUFFER", robot=a.id, task=a.task.id)
            return
        if buf:                             # 버퍼가 있는 스테이션인데 버퍼도 차 있음 → 지금 자리에서 대기
            if a.goal != a.robot.node:
                self._set_goal(a, a.robot.node)
            return
        # 버퍼가 없는 도크: 픽업 도크를 막고 서 있지 말고 일단 출발한다.
        # 도착했을 때 막혀 있으면 _maybe_circulate가 한 바퀴 돌려 다시 오게 한다.
        if a.goal != st:
            self._set_goal(a, st)

    def _lookahead(self, a: Agent) -> None:
        """이어 달리기: 목표 칸에 가까워지면 그다음 칸을 미리 예약한다 (preview를 지원하는 로봇만)."""
        r = a.robot
        if not hasattr(r, "preview") or r.next_target is not None or r.broken:
            return
        if len(a.route) < 2 or a.route[0] != r.target or r.target == a.goal:
            return
        if r.dist_to_target() > 1.6:
            return
        nxt = a.route[1]
        if self.traffic.request(a.id, nxt):
            r.preview(nxt)
        else:
            self.traffic.waits_for.pop(a.id, None)   # 미리 잡기 실패는 '대기'가 아니다 (아직 이동 중)
            self.traffic.blocked_on.pop(a.id, None)

    def _maybe_circulate(self, a: Agent, blocked_next: str) -> None:
        """본선 위에서 막힌 도크로 못 들어가면 서 있지 말고 다른 출구로 돌아서 다시 온다."""
        here = a.robot.node
        if self.layout.nodes[here].kind not in ("lane", "junction"):
            return
        if blocked_next != a.goal or self.layout.nodes[blocked_next].kind in ("lane", "junction"):
            return
        holder = self.traffic.node_owner.get(blocked_next)
        if holder is None:
            return
        h = self.agents.get(holder)
        if h and h.phase == Phase.IDLE and not h.robot.moving() and h.robot.node == blocked_next:
            self._send_to_park(h)          # 할 일 없이 도크를 막고 있는 로봇은 비킨다
        best = None
        for nb in self.layout.adj[here]:
            if nb == blocked_next or not self.traffic.is_free(nb, a.id):
                continue
            p = self.layout.shortest_path(nb, a.goal)
            if p:
                cost = self.layout.adj[here][nb] + self.layout.path_length(p)
                if best is None or cost < best[0]:
                    best = (cost, [nb] + p[1:])
        if best:
            a.route = best[1]
            self.traffic.waits_for.pop(a.id, None)
            self.bus.emit(self.now, "CIRCULATE", robot=a.id, dock=blocked_next, detour_m=round(best[0], 1))

    # ================= 경로 =================
    def _set_goal(self, a: Agent, goal: str) -> None:
        a.goal = goal
        a.route = []
        self._replan(a)

    def _replan(self, a: Agent, avoid: set[str] | None = None) -> bool:
        avoid = set(avoid or ())
        avoid |= {self.agents[b].robot.node for b in self.agents if self.agents[b].robot.broken and b != a.id}
        start = self._standing_node(a)   # 이동 중이면 도착할 노드에서부터 계획
        p = self.layout.shortest_path(start, a.goal, blocked=avoid)
        if p is None:
            return False
        a.route = p[1:]
        return True

    def _send_to_park(self, a: Agent) -> None:
        taken = {x.goal for x in self.agents.values() if x is not a} | \
                {x.robot.node for x in self.agents.values() if x is not a}
        parks = [n for n in self.layout.nodes_of_kind("park") if n not in taken]
        if not parks:
            parks = [n for n in self.layout.nodes_of_kind("buffer") if n not in taken]
        if not parks:     # 주차 칸보다 로봇이 많을 때: 도크 위에 서 있지 말고 빈 충전기로 (그 자리에서 충전)
            chargers = [n for n in self.layout.nodes_of_kind("charger") if n not in taken]
            if chargers:
                best = min(chargers, key=lambda n: self._eta(a.robot.node, n))
                a.phase = Phase.TO_CHARGE
                self._set_goal(a, best)
                return
            a.phase, a.goal = Phase.IDLE, None
            return
        best = min(parks, key=lambda n: self._eta(a.robot.node, n))
        a.phase = Phase.TO_PARK
        self._set_goal(a, best)

    def _standing_node(self, a: Agent) -> str:
        """경로를 새로 짤 출발점: 미리 잡은 다음 칸 > 가는 중인 칸 > 지금 칸."""
        return getattr(a.robot, "next_target", None) or a.robot.target or a.robot.node

    # ================= 막힘·교착 해소 =================
    def _resolve_blocking(self) -> None:
        # (1) 서 있는 로봇에게 막힌 경우: 대기 중인 IDLE 로봇은 비켜 주고, 고장 로봇은 돌아간다
        for rid, holder in list(self.traffic.waits_for.items()):
            if holder not in self.agents:
                # 관제 밖 장애물(지게차 등)이 잡은 칸: 아직 그 칸에 들어가지 않은 로봇은 돌아간다
                me = self.agents[rid]
                node = self.traffic.blocked_on.get(rid)
                if node and node != me.goal and self.now - self._blocked_since.setdefault(rid, self.now) > 2.0:
                    old = list(me.route)
                    if self._replan(me, avoid={node}) and me.route != old:
                        self.traffic.waits_for.pop(rid, None)
                        self._blocked_since.pop(rid, None)
                        self.bus.emit(self.now, "REROUTE_OBSTACLE", robot=rid, obstacle=holder, node=node)
                    else:
                        me.route = old
                continue
            self._blocked_since.pop(rid, None)
            h = self.agents[holder]
            if holder in self.traffic.waits_for:
                continue  # 상대도 기다리는 중 → (2)에서 사이클로 처리
            if h.phase == Phase.IDLE and not h.robot.moving():
                if self.layout.nodes[h.robot.node].kind != "park":
                    self._send_to_park(h)
            elif h.robot.broken:
                me = self.agents[rid]
                self._replan(me, avoid={h.robot.node})

        # (2) 사이클 = 교착
        cycle = self.traffic.find_deadlock()
        if not cycle:
            self._last_cycle = None
            return
        key = frozenset(cycle)
        if key != getattr(self, "_last_cycle", None):   # 같은 교착을 매 tick 다시 세지 않는다
            self.deadlocks += 1
            self.bus.emit(self.now, "DEADLOCK", robots=cycle)
            self._last_cycle = key
        # 짐이 없는 로봇부터 양보시킨다
        order = sorted(cycle, key=lambda r: (self.agents[r].phase in (Phase.TO_DROPOFF,), r))
        occupied = {n for x in self.agents for n in self.traffic.held_by(x)}
        for rid in order:
            a = self.agents[rid]
            old = list(a.route)
            # 우회는 '지금 바로 첫 칸이 비어 있을 때'만 해소로 인정 (번갈아 바꾸기만 하는 라이브락 방지)
            if self._replan(a, avoid=occupied - self.traffic.held_by(rid)) and a.route != old \
                    and a.route and self.traffic.is_free(a.route[0], rid):
                self.traffic.waits_for.pop(rid, None)
                self.bus.emit(self.now, "DEADLOCK_RESOLVED", robot=rid, how="reroute", route=a.route)
                return
            a.route = old
        # 비켜설 후보: 사이클 안의 로봇 + 그들을 기다리는 로봇 (예: 출구를 막고 선 다른 로봇)
        waiting_on_cycle = sorted(r for r, h in self.traffic.waits_for.items() if h in cycle and r not in cycle)
        evaders = order + waiting_on_cycle
        involved = set(evaders)
        for rid in evaders:
            a = self.agents[rid]
            others_routes = {n for o in involved if o != rid for n in self.agents[o].route}
            path = self._siding(rid, others_routes)
            if path:
                a.route = path              # 비켜선 뒤 잠시 기다렸다가 원래 목표로 다시 계획
                a.evade_hold = 3.0
                self.traffic.waits_for.pop(rid, None)
                self.bus.emit(self.now, "DEADLOCK_RESOLVED", robot=rid, how="evade", to=path[-1], hops=len(path))
                return
        self.bus.emit(self.now, "DEADLOCK_UNRESOLVED", robots=cycle)

    def _siding(self, rid: str, others_routes: set, max_hops: int = 5) -> list[str] | None:
        """비켜설 곳: 다른 로봇 경로 밖의 가장 가까운 빈 노드까지 가는 길 (버퍼·주차 우선).

        단일 차로에서 마주 보면 바로 옆 칸은 모두 상대 경로라서, 여러 칸 후진해 옆길로 빠져야 풀린다.
        지나가는 칸은 상대 경로여도 되지만(먼저 비켜 나가므로) 비어 있어야 한다."""
        start = self.agents[rid].robot.node
        prio = {"buffer": 0, "park": 1}
        frontier, seen, found = [[start]], {start}, []
        for _ in range(max_hops):
            nxt = []
            for path in frontier:
                for nb in self.layout.adj[path[-1]]:
                    if nb in seen or not self.traffic.is_free(nb, rid):
                        continue
                    seen.add(nb)
                    p = path + [nb]
                    if nb not in others_routes:
                        found.append(p)
                    else:
                        nxt.append(p)
            if found:
                best = min(found, key=lambda p: (prio.get(self.layout.nodes[p[-1]].kind, 2), p[-1]))
                return best[1:]
            frontier = nxt
        return None

    def _recover_faults(self) -> None:
        for a in self.agents.values():
            if a.robot.broken and self.now >= a.broken_until:
                a.robot.broken = False
                self.bus.emit(self.now, "ROBOT_RECOVERED", robot=a.id)
                if a.phase == Phase.IDLE and a.task is None and self.layout.nodes[a.robot.node].kind != "park":
                    self._send_to_park(a)      # 도크 위에서 고장 났다 복구되면 비킨다 (안 비키면 그 도크 작업이 영영 밀린다)

    # ================= 안전 확인 =================
    def check_invariants(self) -> None:
        """한 노드에 두 로봇 금지, 같은 간선에서 마주 보고 이동 금지."""
        seen: dict[str, str] = {}
        for a in self.agents.values():
            held = {a.robot.node, a.robot.target, getattr(a.robot, "next_target", None)} - {None}
            for n in held:
                if n in seen and seen[n] != a.id:
                    raise AssertionError(f"t={self.now:.1f} collision at {n}: {seen[n]} & {a.id}")
                seen[n] = a.id
