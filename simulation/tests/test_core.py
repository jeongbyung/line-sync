import random

import pytest

from factory_twin.dispatcher import Dispatcher, Task, TaskState
from factory_twin.events import EventBus
from factory_twin.fleet import FakeAMR
from factory_twin.graph import Layout, Node
from factory_twin.interlock import HS, Handshake, Station, Timeouts
from factory_twin.orchestrator import Config, Orchestrator, Phase
from factory_twin.scenario import DEFAULT_LAYOUT, Scenario, run
from factory_twin.traffic import TrafficManager


@pytest.fixture
def cell():
    return Layout.load(DEFAULT_LAYOUT)


def line_layout(zones=None):
    """A - B - C - D 일직선 + B, C에 옆 노드(SB, SC). 마주 오는 상황을 만들기 위한 레이아웃."""
    pos = {"A": (0, 0), "B": (1, 0), "C": (2, 0), "D": (3, 0), "SB": (1, 1), "SC": (2, 1)}
    nodes = {k: Node(k, x, y, "lane") for k, (x, y) in pos.items()}
    edges = [("A", "B"), ("B", "C"), ("C", "D"), ("B", "SB"), ("C", "SC")]
    adj = {k: {} for k in nodes}
    for a, b in edges:
        adj[a][b] = adj[b][a] = 1.0
    return Layout("line", nodes, adj, {k: frozenset(v) for k, v in (zones or {}).items()}, {})


# ---------------- graph ----------------
def test_shortest_path_and_blocked(cell):
    p = cell.shortest_path("PARK1", "S1")
    assert p[0] == "PARK1" and p[-1] == "S1"
    q = cell.shortest_path("J1", "J2", blocked={"C1"})
    assert "C1" not in q and q[-1] == "J2"          # 통로를 막으면 북쪽 우회
    assert cell.shortest_path("W2", "PARK1", blocked={"J1"}) is None


# ---------------- traffic ----------------
def test_node_reservation_blocks_second_robot(cell):
    tm = TrafficManager(cell, use_zones=False)
    assert tm.request("R1", "J1")
    assert not tm.request("R2", "J1")
    assert tm.waits_for["R2"] == "R1"
    tm.release("R1", "J1")
    assert tm.request("R2", "J1")


def test_zone_is_exclusive_until_last_node_released(cell):
    tm = TrafficManager(cell, use_zones=True)
    assert tm.request("R1", "C1")
    assert not tm.request("R2", "C2")               # 같은 통로 구역
    assert tm.request("R1", "C2")
    tm.release("R1", "C1")
    assert not tm.request("R2", "C1")               # R1이 아직 C2에 있음
    tm.release("R1", "C2")
    assert tm.request("R2", "C1")


def test_deadlock_cycle_detected(cell):
    tm = TrafficManager(cell, use_zones=False)
    tm.occupy_initial("R1", "C1")
    tm.occupy_initial("R2", "C2")
    assert not tm.request("R1", "C2")
    assert not tm.request("R2", "C1")
    assert set(tm.find_deadlock()) == {"R1", "R2"}


# ---------------- interlock ----------------
def run_hs(hs, until, dt=0.1):
    t = hs.started
    while t < until and hs.state != HS.DONE:
        t += dt
        hs.step(t)
    return t


def test_handshake_normal_signal_order():
    st = Station("S1", "S1", transfer_sec=5)
    hs = Handshake(st, "AMR1", 0.0)
    t = run_hs(hs, 20)
    assert hs.state == HS.DONE and 4.9 < t < 5.3
    order = [s for _, s, v in hs.log if v == "on"]
    assert order == ["AMR.VALID", "STN.U_REQ", "AMR.TR_REQ", "STN.READY", "AMR.BUSY", "AMR.COMPT"]


def test_handshake_ta1_timeout_then_reset():
    st = Station("S1", "S1", transfer_sec=2, recovery_sec=10, blocked_until=15)   # 설비 정지
    hs = Handshake(st, "AMR1", 0.0, Timeouts(ta1_ureq=3))
    run_hs(hs, 5)
    assert hs.state == HS.ALARM and "TA1" in hs.alarm_reason
    t = run_hs(hs, 60)                              # 복구 후 재시도 → 완료
    assert hs.state == HS.DONE and st.alarms >= 1 and t > 15


def test_pick_failure_retry_then_alarm():
    st = Station("S1", "S1", transfer_sec=1, pick_fail_prob=1.0, recovery_sec=100, rng=random.Random(0))
    hs = Handshake(st, "AMR1", 0.0)
    run_hs(hs, 5)
    assert st.retries == 1 and hs.state == HS.ALARM and "pick failed" in hs.alarm_reason


# ---------------- dispatcher ----------------
def test_edd_and_nearest(cell):
    d = Dispatcher(cell, "edd", "nearest")
    t_late = Task("A", "W1", "S1", created=0, due=500)
    t_soon = Task("B", "W2", "S1", created=5, due=100)
    out = d.assign([t_late, t_soon], {"R1": "S1", "R2": "PARK3"})
    assert out[0][0].id == "B"                      # 납기 급한 것 먼저
    assert out[0][1] == "R2"                        # W2에 가까운 PARK3의 로봇
    fifo = Dispatcher(cell, "fifo", "nearest").assign([t_soon, t_late], {"R1": "PARK1"})
    assert fifo[0][0].id == "A"


# ---------------- orchestrator ----------------
def head_on(use_zones):
    lay = line_layout(zones={"MID": ["B", "C"]})
    r1, r2 = FakeAMR("R1", lay, "A"), FakeAMR("R2", lay, "D")
    bus, events = EventBus(), []
    bus.subscribe(events.append)
    o = Orchestrator(lay, [r1, r2], [], Config(use_zones=use_zones), bus)
    for rid, goal in (("R1", "D"), ("R2", "A")):
        a = o.agents[rid]
        a.phase = Phase.TO_PARK
        o._set_goal(a, goal)
    for _ in range(400):
        o.tick(0.1)
    return o, events


def test_head_on_without_zones_deadlocks_and_recovers():
    o, events = head_on(use_zones=False)
    assert o.deadlocks >= 1
    assert any(e["type"] == "DEADLOCK_RESOLVED" for e in events)
    assert o.agents["R1"].robot.node == "D" and o.agents["R2"].robot.node == "A"


def test_head_on_with_zone_still_completes():
    # 단일 차선 양 끝에서 마주 오면 구역 예약만으로는 부족하다(상대가 출구에 서 있음).
    # 그래도 교착 해소(옆 노드로 회피)로 둘 다 목적지에 도착해야 한다.
    o, _ = head_on(use_zones=True)
    assert o.agents["R1"].robot.node == "D" and o.agents["R2"].robot.node == "A"


def test_robot_fault_reassigns_task(cell):
    from factory_twin.scenario import build
    o, _ = build(Scenario(n_amr=2))
    o.submit(Task("T1", "W2", "S1", created=0, due=300))
    o.tick(0.1)
    first = o.tasks[0].robot
    o.break_robot(first, 120)
    for _ in range(3000):
        o.tick(0.1)
    t = o.tasks[0]
    assert t.state == TaskState.DONE and t.robot != first


@pytest.mark.parametrize("n", [1, 2, 3])
def test_long_run_is_safe_and_productive(n):
    # check_invariants()가 매 tick 충돌을 검사한다. 예외 없이 끝나야 한다.
    k = run(Scenario(n_amr=n, duration_sec=2 * 3600, tasks_per_hour=150, seed=n, pick_fail_prob=0.05))
    assert k["done"] > 50


@pytest.mark.parametrize("buffer", [True, False])
def test_no_livelock_at_station_exits(buffer):
    # 회귀: 스테이션 출구 두 곳을 짐 실은 AMR이 막고 있을 때 교착 해소가 경로만 번갈아 바꾸던 라이브락
    k = run(Scenario(n_amr=3, duration_sec=2 * 3600, tasks_per_hour=150, seed=3, pick_fail_prob=0.05,
                     cfg=Config(station_buffer=buffer)))
    assert k["done"] > 100
    assert k["deadlocks"] < 500


def test_factory_20_amr_runs_safely():
    from factory_twin.factory_sim import FactoryScenario, run_factory
    k = run_factory(FactoryScenario(n_amr=20, duration_sec=3600, seed=0))
    assert k["finished_per_h"] >= 10          # 충돌 검사(check_invariants)는 매 tick 실행된다
    assert k["deadlocks"] <= 5


def test_fault_while_loading_reassigns_cleanly():
    """싣는 중(LOADING) 고장: 작업은 다른 AMR로, 고장 난 AMR은 IDLE (예전엔 task=None으로 LOADING 진행 → 예외)."""
    from factory_twin.factory_sim import FactoryScenario, build_factory
    orch, prod, _ = build_factory(FactoryScenario(n_amr=8, seed=0))
    broken = 0
    for _ in range(20000):
        for a in orch.agents.values():
            if a.phase == Phase.LOADING and a.task and a.task.state == TaskState.ASSIGNED and not a.robot.broken:
                orch.break_robot(a.id, 60)
                broken += 1
        prod.tick(0.1)
        orch.tick(0.1)
    assert broken > 0


def test_corridor_head_on_resolved_by_multi_hop_siding():
    """단일 차로 마주 보기(구간 예약 off): 바로 옆 칸이 모두 상대 경로여도 여러 칸 후진해 풀려야 한다.
    예전에는 비켜설 칸을 못 찾아 2시간 중 절반 이상 멈춰 처리량이 47건/h로 떨어졌다."""
    from pathlib import Path
    sc = Scenario(n_amr=3, seed=3, duration_sec=7200, tasks_per_hour=100,
                  layout_path=Path(__file__).resolve().parent.parent / "layouts" / "cell.json",
                  cfg=Config(use_zones=False, station_buffer=True))
    k = run(sc)
    assert k["throughput_per_h"] > 85 and k["backlog"] < 10


def test_idle_robot_never_parks_on_dock_when_parks_are_full():
    """주차 칸(17)보다 AMR(20)이 많아도 할 일 없는 로봇이 도크를 막아 시스템이 멈추면 안 된다 (2차 실험 seed 8)."""
    import random as _r
    from experiments.kpi2 import WARMUP, moroop_delays
    from factory_twin.factory_sim import FactoryScenario, build_factory
    from factory_twin.orchestrator import Config
    from factory_twin.supply import TaktParams
    rng, delays = _r.Random(508), moroop_delays()
    sc = FactoryScenario(n_amr=20, seed=8, duration_sec=WARMUP + 3600, mode="takt",
                         cfg=Config(speed=1.0, load_delay=lambda: rng.choice(delays)),
                         takt=TaktParams(policy="jis_buffer", takt=300))
    orch, prod, _ = build_factory(sc)
    for _ in range(int(sc.duration_sec / sc.dt)):
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    assert sum(c.produced for c in prod.cells) >= 0.95 * 5 * sc.duration_sec / 300 - 10


def test_robot_recovered_on_dock_moves_off():
    """싣는 중 고장 → 복구된 로봇이 픽업 도크 위에 IDLE로 남으면 그 도크 작업이 영영 배정되지 않았다 (2차 실험)."""
    from factory_twin.factory_sim import FactoryScenario, build_factory
    from factory_twin.orchestrator import Config, Phase
    from factory_twin.supply import TaktParams
    sc = FactoryScenario(n_amr=16, seed=2, mode="takt", cfg=Config(speed=1.0), takt=TaktParams(policy="kitting", takt=240))
    orch, prod, _ = build_factory(sc)
    broke = None
    for _ in range(int(2400 / sc.dt)):
        if broke is None:
            a = next((a for a in orch.agents.values() if a.phase == Phase.LOADING and a.task.kind == "finished"), None)
            if a:
                broke, dock = a.id, a.robot.node
                orch.break_robot(a.id, 60)
        prod.tick(sc.dt)
        orch.tick(sc.dt)
    assert broke and orch.agents[broke].robot.node != dock
    stuck = [t for t in orch.tasks if t.pickup == dock and t.state.value == "PENDING" and orch.now - t.created > 600]
    assert not stuck
