"""지게차와 AMR이 서로 양보하다 영원히 멈추지 않는지 (Isaac 20분 실행에서 실제로 났던 상황)."""
from pathlib import Path

from factory_twin.forklift import FORKLIFT_ID, Forklift
from factory_twin.graph import Layout
from factory_twin.traffic import TrafficManager

ROOT = Path(__file__).resolve().parents[1]
NODE = "R63_3"


def make():
    layout = Layout.load(ROOT / "layouts" / "factory5.json")
    traffic = TrafficManager(layout)
    return traffic, Forklift(layout, traffic, [(63.0, 14.0), (63.0, -3.0)], dwell=1.0)


def run(fork, t0, sec, dt=0.1):
    ys = []
    for i in range(int(sec / dt)):
        fork.update(t0 + i * dt, dt)
        ys.append(fork.y)
    return ys


def test_backs_off_when_blocked_amr_is_waiting_for_forklift():
    traffic, fork = make()
    traffic.occupy_initial("AMR04", NODE)
    ys = run(fork, 0, 40)
    assert fork.backoffs == 1
    assert min(ys) > 5.0                          # AMR이 잡은 칸 둘레로는 들어가지 않는다
    assert abs(ys[-1] - (min(ys) + 4.0)) < 0.2    # 막힌 자리에서 4m 물러나 기다린다
    assert not fork.held

    traffic.release("AMR04", NODE)                # AMR이 빠져나가면 다시 간다
    assert min(run(fork, 40, 20)) < 0.0
    assert traffic.node_owner.get(NODE) in (None, FORKLIFT_ID)


def test_short_yield_does_not_back_off():
    traffic, fork = make()
    traffic.occupy_initial("AMR04", NODE)
    run(fork, 0, 8)                               # 약 6.8초 뒤 막혀 1초쯤 기다린 상태
    assert fork.yielding
    traffic.release("AMR04", NODE)
    run(fork, 8, 10)
    assert fork.backoffs == 0
